"""Record what happened in one agent run: which tools were called and how many tokens each model call used.
记录一次 agent 运行里发生了什么：调用了哪些工具、每次模型调用用了多少 tokens。

For eval. Normally nobody calls start(), so recording is off and has no effect on the agent. / 给 eval 用。平常没有人调用 start()，记录功能是关着的，对 agent 完全没有影响。

Usage: / 用法：
    recorder.start()
    run_agent("问题")
    record = recorder.stop()   # {"tool_calls": [...], "model_calls": [...]}
"""
import json

_current = None  # None = not recording / None = 没在记录


def start():
    global _current
    _current = {"tool_calls": [], "model_calls": []}


def stop():
    global _current
    record, _current = _current, None
    return record or {"tool_calls": [], "model_calls": []}


def model_call(usage):
    """Called by llm.call_model after every successful call."""  # llm.call_model 每次成功调用后呼叫这里。
    if _current is not None:
        _current["model_calls"].append({
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
        })


def tool_call(name, arguments, error):
    """Called by agent.run_tool after every tool run."""  # agent.run_tool 每次执行工具后呼叫这里。
    if _current is not None:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            args = arguments  # The model's arguments aren't valid JSON; record them as-is / 模型给的参数不是合法 JSON，原样记下来
        _current["tool_calls"].append({"name": name, "args": args, "error": error})
