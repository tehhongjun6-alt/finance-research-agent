"""The agent core: plan first, then run tools in a while loop."""  # Agent 的核心：先规划，再执行工具 + while 循环。
import json
from datetime import date
from pathlib import Path

from answer import ANSWER_FORMAT_TEXT, AnswerLanguageError, check_answer, parse_answer, render_answer, repair_answer
from config import MAX_STEPS
from llm import call_model
from planner import CLARIFICATION_PREFIX, make_plan, print_plan
from tools import TOOLS, TOOL_FUNCTIONS
import recorder
from redact import redact
from tracing import observe, update_span
from validation import validate_args

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.md").read_text(encoding="utf-8")

# Max characters of one tool result given to the model (about 10k tokens). Normal results are far smaller
# 单个工具结果最多交给模型多少字（约 1 万 tokens）。正常的工具结果都远小于这个数
MAX_TOOL_RESULT_CHARS = 20000

# Stop after this many consecutive failures of the same tool, so the model doesn't burn money retrying bad arguments
# 同一个工具连续失败几次就停止，避免模型一直用错的参数重试、白白烧钱
MAX_TOOL_FAILURES = 3

# Max times a malformed final answer is sent back for a rewrite / 最终答案格式不合格时，最多退回重写几次
MAX_ANSWER_RETRIES = 2


ANSWER_LANGUAGE_RULE = {
    "zh": "无论用户用什么语言提问，reply、answer、explanation、limitations 都必须用中文，data 的 item 名称也用中文。",
    "en": "Regardless of the language of the question, write reply, answer, explanation, limitations, and data item names in English.",
}
ANSWER_REWRITE = {
    "zh": "你的最终答案格式不合格，请修正后重新输出完整的 JSON，不要加任何其他文字：",
    "en": "Your final answer has formatting errors. Fix them and return the complete JSON without any other text:",
}


AGENT_ERROR_TEXT = {
    "zh": {
        "model": "⛔ 模型调用失败，已停止（第 {step} 轮）：{detail}",
        "tool": "⛔ 工具 {name} 连续失败 {count} 次，已停止。\n最后一次错误：{detail}",
        "limit": "⛔ 超过 {limit} 轮上限，强制停止。",
        "format": "⚠ 答案格式不合格，以下是模型原文：",
    },
    "en": {
        "model": "⛔ The model call failed at step {step}.",
        "tool": "⛔ Stopped after tool {name} failed {count} times in a row.",
        "limit": "⛔ Stopped after reaching the limit of {limit} steps.",
        "format": "⚠ The answer format is invalid. Here is the original model output:",
    },
}


def build_system_prompt(lang="zh"):
    # Use replace, not format: any { } in the prompt would break format / 用 replace 而不是 format：prompt 里如果有 { } 会让 format 出错
    return (
        SYSTEM_PROMPT
        .replace("{today}", date.today().isoformat())
        .replace("{answer_format}", ANSWER_FORMAT_TEXT)
        .replace("{language_rule}", ANSWER_LANGUAGE_RULE[lang])
    )


def tool_message(tool_call, payload):
    # Exit safeguard: redact keys from anything sent to the model (result or error) / 出口保险：交给模型的任何内容（结果或错误），先遮掉 key
    content = redact(json.dumps(payload, ensure_ascii=False))

    # Output cap (last safeguard): tools should control their own size; if one forgets, truncate here. / 输出上限（最后一道保险）：工具自己应该控制大小，万一忘了，这里统一截断。
    # Tool results stay in the conversation and are resent every round, so large ones make every call slower and costlier.
    # 工具结果会留在对话里、每一轮重送，太大会让每次模型调用都变慢变贵。
    if len(content) > MAX_TOOL_RESULT_CHARS:
        name = tool_call["function"]["name"]
        print(f"  ✂ {name} 结果 {len(content):,} 字，超过上限，截断为 {MAX_TOOL_RESULT_CHARS:,} 字")
        content = json.dumps({
            "truncated": True,
            "original_chars": len(content),
            "note": (
                f"结果太长，只保留前 {MAX_TOOL_RESULT_CHARS} 字，后面的数据看不到。"
                "需要完整数据时，请缩小日期范围或减少数量后重查；不要猜测被截掉的部分。"
            ),
            "partial": content[:MAX_TOOL_RESULT_CHARS],
        }, ensure_ascii=False)

    return {
        "role": "tool",
        "tool_call_id": tool_call["id"],
        "content": content,
    }


@observe(as_type="tool", capture_input=False, capture_output=False)
def run_tool(tool_call):
    """Wrapper: run the tool, then record name, arguments, result and error in the trace."""  # 包一层：执行工具，再把名字、参数、结果、有没有出错记到 trace。
    message, error = _run_tool(tool_call)
    recorder.tool_call(tool_call["function"]["name"], tool_call["function"]["arguments"], error)
    update_span(
        name=tool_call["function"]["name"],
        input=tool_call["function"]["arguments"],
        output=message["content"],
        level="WARNING" if error else "DEFAULT",
        status_message=error,
    )
    return message, error


def _run_tool(tool_call):
    """Run one tool the model asked for. / 执行模型要求的一个工具。

    Returns (message to send back to the model, error message); error is None on success. / 返回 (要发回给模型的消息, 错误信息)；成功时错误信息是 None。
    Errors don't crash; they go back to the model so it can correct itself. / 出错不崩溃，把错误交给模型，让它修正。
    """
    name = tool_call["function"]["name"]

    # 1. Parse the arguments / 1. 解析参数
    try:
        args = json.loads(tool_call["function"]["arguments"] or "{}")
    except json.JSONDecodeError as e:
        error = f"参数不是合法的 JSON: {e}"
        print(f"  ✗ {name} {error}")
        return tool_message(tool_call, {"error": error}), error

    # Some models write unfilled optional arguments as null; treat them as not given / 有些模型会把没填的选填参数写成 null，当作没填
    if isinstance(args, dict):
        args = {k: v for k, v in args.items() if v is not None}

    # 2. Validate arguments (4a): if invalid, don't run; send the specific errors back to the model / 2. 参数校验（4a）：不合格就不执行，把具体错误退回给模型
    errors = validate_args(name, args)
    if errors:
        print(f"  ⚠ {name}({args}) 参数不合格: {errors}")
        payload = {"error": "参数校验失败，请修正后重新调用", "details": errors}
        return tool_message(tool_call, payload), "；".join(errors)

    # 3. Actually run it / 3. 真正执行
    try:
        result = TOOL_FUNCTIONS[name](**args)
    except Exception as e:
        error = redact(str(e))  # The error may contain a key from a URL; redact before printing / 错误信息可能带着网址里的 key，印出来之前先遮掉
        print(f"  ✗ {name}({args}) 出错: {error}")
        return tool_message(tool_call, {"error": error}), error

    print(f"  ✓ {name}({args})")
    return tool_message(tool_call, result), None


@observe(as_type="agent", name="run_agent")
def run_agent(question, memory=None, lang="zh"):
    """Answer one question. / 回答一个问题。

    memory: short-term memory (memory.ShortMemory), optional. / memory：短期记忆（memory.ShortMemory），可以不传。
    Returns (text for the user, answer to store in memory, tool calls); the second is None on error, meaning don't store it.
    返回 (给人看的文字, 要存进记忆的答案, 工具调用记录)；出错时第二个是 None，表示不用记。
    Tool calls: [{"name", "args", "error"}] for this question, so memory can judge later whether the turn is worth keeping.
    工具调用记录：这一题调用过的工具 [{"name", "args", "error"}]，让记忆之后判断这一轮值不值得留。
    """
    calls = []
    text, answer = _run_agent(question, memory, calls, lang)
    return text, answer, calls


def _run_agent(question, memory, calls, lang):
    """The body of run_agent; every tool call is appended to calls."""  # run_agent 的本体；每次工具调用都记进 calls
    # ---------- Phase 1: planning / 阶段 1：规划 ----------
    print("\n[规划] 拆解问题...")
    try:
        plan = make_plan(question, memory.to_text() if memory else "", lang=lang)
    except Exception as e:
        # A planning failure is not fatal; skip planning and execute directly / 规划失败不致命，跳过规划直接执行
        print(f"  ⚠ 规划调用失败，跳过规划: {redact(str(e))}")
        plan = None

    if plan:
        print_plan(plan)
        if plan.get("needs_clarification"):
            text = CLARIFICATION_PREFIX[lang] + plan["clarification_question"]
            return text, text  # Remember clarifications too; the user's next message may be the reply / 反问也要记，用户下一句可能就是在回答它

    user_content = question
    if plan:
        user_content += (
            "\n\n请按照下面的研究计划完成研究：\n"
            + json.dumps(plan, ensure_ascii=False, indent=2)
        )

    # ---------- Phase 2: execution / 阶段 2：执行 ----------
    messages = [{"role": "system", "content": build_system_prompt(lang)}]
    if memory:
        messages += memory.to_messages()  # Earlier turns go before the new question / 前几轮的问答，放在新问题前面
    messages.append({"role": "user", "content": user_content})

    error_text = AGENT_ERROR_TEXT[lang]
    failures = {}  # tool name -> consecutive failures / 工具名 → 连续失败次数
    answer_retries = 0  # How many times a malformed final answer was sent back / 最终答案格式不合格、退回重写的次数

    step = 0
    while step < MAX_STEPS:
        step += 1
        print(f"\n[第 {step} 轮] 调用模型...")

        # Stop rule 1: model or relay is broken (call_model already retried transient errors), stop / 停止条件 1：模型或中转站坏掉（call_model 里已经重试过暂时的问题），停止
        try:
            data = call_model(messages, TOOLS)
        except Exception as e:
            detail = redact(str(e))
            if lang == "en":
                print(f"  ⚠ Model call failed: {detail}")
            return error_text["model"].format(step=step, detail=detail), None

        choice = data["choices"][0]
        message = choice["message"]
        messages.append(message)

        # Check for tool calls in the message, not finish_reason: some relays send tool calls with "stop"
        # 看消息里有没有工具调用，不看 finish_reason：有些中转站带了工具调用却回 "stop"
        if not message.get("tool_calls"):
            # 4b: the model gave a final answer; check its format first / 4b：模型交出最终答案，先检查格式
            answer, errors = parse_answer(message["content"])
            original_reply = answer.get("reply") if answer is not None else None
            if not errors:
                # Fix small problems in code first; only real format errors go back for a rewrite
                # 先用程序修小问题；只有真正的格式错误才退回重写
                for note in repair_answer(answer):
                    print(f"[第 {step} 轮] 🔧 {note}")
                errors = check_answer(answer, lang=lang)

            if not errors:
                print(f"[第 {step} 轮] 模型认为已经够了，答案格式合格，结束")
                return render_answer(answer, lang=lang), answer

            # Malformed: send back for a rewrite, at most MAX_ANSWER_RETRIES times / 格式不合格：退回给模型重写，最多 MAX_ANSWER_RETRIES 次
            answer_retries += 1
            print(f"[第 {step} 轮] ⚠ 答案格式不合格（第 {answer_retries} 次）: {errors}")
            if answer_retries > MAX_ANSWER_RETRIES:
                if all(isinstance(error, AnswerLanguageError) for error in errors):
                    # Keep the original chat reply out of memory after a failed language check.
                    # 语言检查失败后只显示原始聊天回复，不存入记忆。
                    reply = original_reply if isinstance(original_reply, str) and original_reply.strip() else answer["reply"]
                    return reply, None
                # Still malformed after rewrites: return the raw text so the user at least sees the content / 重写还是不行，就直接给原文，至少用户看得到内容
                raw = message["content"] or ""
                return error_text["format"] + "\n\n" + raw, raw

            messages.append({
                "role": "user",
                "content": ANSWER_REWRITE[lang] + "\n" + ANSWER_LANGUAGE_RULE[lang] + "\n"
                + "\n".join(f"- {e}" for e in errors),
            })
            continue

        print(f"[第 {step} 轮] 模型要调用 {len(message['tool_calls'])} 个工具：")
        for tool_call in message["tool_calls"]:
            result_message, error = run_tool(tool_call)
            messages.append(result_message)
            try:
                call_args = json.loads(tool_call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                call_args = tool_call["function"]["arguments"]
            calls.append({"name": tool_call["function"]["name"], "args": call_args, "error": error})

            name = tool_call["function"]["name"]
            if error is None:
                failures[name] = 0  # Reset the count on success / 成功就重新计数
                continue

            # Stop rule 2: the same tool failed too many times in a row / 停止条件 2：同一个工具连续失败太多次
            failures[name] = failures.get(name, 0) + 1
            if failures[name] >= MAX_TOOL_FAILURES:
                return error_text["tool"].format(name=name, count=failures[name], detail=error), None

    # Stop rule 3: total round limit / 停止条件 3：总轮数上限
    return error_text["limit"].format(limit=MAX_STEPS), None
