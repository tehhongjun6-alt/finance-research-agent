"""Agent 的核心：先规划，再执行工具 + while 循环。"""
import json
from datetime import date
from pathlib import Path

from answer import ANSWER_FORMAT_TEXT, check_answer, parse_answer, render_answer
from config import MAX_STEPS
from llm import call_model
from planner import make_plan, print_plan
from tools import TOOLS, TOOL_FUNCTIONS
import recorder
from redact import redact
from tracing import observe, update_span
from validation import validate_args

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.md").read_text(encoding="utf-8")

# 单个工具结果最多交给模型多少字（约 1 万 tokens）。正常的工具结果都远小于这个数
MAX_TOOL_RESULT_CHARS = 20000

# 同一个工具连续失败几次就停止，避免模型一直用错的参数重试、白白烧钱
MAX_TOOL_FAILURES = 3

# 最终答案格式不合格时，最多退回重写几次
MAX_ANSWER_RETRIES = 2


def build_system_prompt():
    # 用 replace 而不是 format：prompt 里如果有 { } 会让 format 出错
    return (
        SYSTEM_PROMPT
        .replace("{today}", date.today().isoformat())
        .replace("{answer_format}", ANSWER_FORMAT_TEXT)
    )


def tool_message(tool_call, payload):
    # 出口保险：交给模型的任何内容（结果或错误），先遮掉 key
    content = redact(json.dumps(payload, ensure_ascii=False))

    # 输出上限（最后一道保险）：工具自己应该控制大小，万一忘了，这里统一截断。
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
    """包一层：执行工具，再把名字、参数、结果、有没有出错记到 trace。"""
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
    """执行模型要求的一个工具。

    返回 (要发回给模型的消息, 错误信息)；成功时错误信息是 None。
    出错不崩溃，把错误交给模型，让它修正。
    """
    name = tool_call["function"]["name"]

    # 1. 解析参数
    try:
        args = json.loads(tool_call["function"]["arguments"] or "{}")
    except json.JSONDecodeError as e:
        error = f"参数不是合法的 JSON: {e}"
        print(f"  ✗ {name} {error}")
        return tool_message(tool_call, {"error": error}), error

    # 有些模型会把没填的选填参数写成 null，当作没填
    if isinstance(args, dict):
        args = {k: v for k, v in args.items() if v is not None}

    # 2. 参数校验（4a）：不合格就不执行，把具体错误退回给模型
    errors = validate_args(name, args)
    if errors:
        print(f"  ⚠ {name}({args}) 参数不合格: {errors}")
        payload = {"error": "参数校验失败，请修正后重新调用", "details": errors}
        return tool_message(tool_call, payload), "；".join(errors)

    # 3. 真正执行
    try:
        result = TOOL_FUNCTIONS[name](**args)
    except Exception as e:
        error = redact(str(e))  # 错误信息可能带着网址里的 key，印出来之前先遮掉
        print(f"  ✗ {name}({args}) 出错: {error}")
        return tool_message(tool_call, {"error": error}), error

    print(f"  ✓ {name}({args})")
    return tool_message(tool_call, result), None


@observe(as_type="agent", name="run_agent")
def run_agent(question, memory=None):
    """回答一个问题。

    memory：短期记忆（memory.ShortMemory），可以不传。
    返回 (给人看的文字, 要存进记忆的答案)；出错时第二个是 None，表示不用记。
    """
    # ---------- 阶段 1：规划 ----------
    print("\n[规划] 拆解问题...")
    try:
        plan = make_plan(question, memory.to_text() if memory else "")
    except Exception as e:
        # 规划失败不致命，跳过规划直接执行
        print(f"  ⚠ 规划调用失败，跳过规划: {redact(str(e))}")
        plan = None

    if plan:
        print_plan(plan)
        if plan.get("needs_clarification"):
            text = f"需要更多信息：{plan['clarification_question']}"
            return text, text  # 反问也要记，用户下一句可能就是在回答它

    user_content = question
    if plan:
        user_content += (
            "\n\n请按照下面的研究计划完成研究：\n"
            + json.dumps(plan, ensure_ascii=False, indent=2)
        )

    # ---------- 阶段 2：执行 ----------
    messages = [{"role": "system", "content": build_system_prompt()}]
    if memory:
        messages += memory.to_messages()  # 前几轮的问答，放在新问题前面
    messages.append({"role": "user", "content": user_content})

    failures = {}  # 工具名 → 连续失败次数
    answer_retries = 0  # 最终答案格式不合格、退回重写的次数

    step = 0
    while step < MAX_STEPS:
        step += 1
        print(f"\n[第 {step} 轮] 调用模型...")

        # 停止条件 1：模型或中转站坏掉（call_model 里已经重试过暂时的问题），停止
        try:
            data = call_model(messages, TOOLS)
        except Exception as e:
            return f"⛔ 模型调用失败，已停止（第 {step} 轮）：{redact(str(e))}", None

        choice = data["choices"][0]
        message = choice["message"]
        messages.append(message)

        # 看消息里有没有工具调用，不看 finish_reason：有些中转站带了工具调用却回 "stop"
        if not message.get("tool_calls"):
            # 4b：模型交出最终答案，先检查格式
            answer, errors = parse_answer(message["content"])
            if not errors:
                errors = check_answer(answer)

            if not errors:
                print(f"[第 {step} 轮] 模型认为已经够了，答案格式合格，结束")
                return render_answer(answer), answer

            # 格式不合格：退回给模型重写，最多 MAX_ANSWER_RETRIES 次
            answer_retries += 1
            print(f"[第 {step} 轮] ⚠ 答案格式不合格（第 {answer_retries} 次）: {errors}")
            if answer_retries > MAX_ANSWER_RETRIES:
                # 重写还是不行，就直接给原文，至少用户看得到内容
                raw = message["content"] or ""
                return "⚠ 答案格式不合格，以下是模型原文：\n\n" + raw, raw

            messages.append({
                "role": "user",
                "content": "你的最终答案格式不合格，请修正后重新输出完整的 JSON，不要加任何其他文字：\n"
                + "\n".join(f"- {e}" for e in errors),
            })
            continue

        print(f"[第 {step} 轮] 模型要调用 {len(message['tool_calls'])} 个工具：")
        for tool_call in message["tool_calls"]:
            result_message, error = run_tool(tool_call)
            messages.append(result_message)

            name = tool_call["function"]["name"]
            if error is None:
                failures[name] = 0  # 成功就重新计数
                continue

            # 停止条件 2：同一个工具连续失败太多次
            failures[name] = failures.get(name, 0) + 1
            if failures[name] >= MAX_TOOL_FAILURES:
                return (
                    f"⛔ 工具 {name} 连续失败 {failures[name]} 次，已停止。\n"
                    f"最后一次错误：{error}"
                ), None

    # 停止条件 3：总轮数上限
    return f"⛔ 超过 {MAX_STEPS} 轮上限，强制停止。", None
