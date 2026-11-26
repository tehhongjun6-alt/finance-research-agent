"""记录一次 agent 运行里发生了什么：调用了哪些工具、每次模型调用用了多少 tokens。

给 eval 用。平常没有人调用 start()，记录功能是关着的，对 agent 完全没有影响。

用法：
    recorder.start()
    run_agent("问题")
    record = recorder.stop()   # {"tool_calls": [...], "model_calls": [...]}
"""
import json

_current = None  # None = 没在记录


def start():
    global _current
    _current = {"tool_calls": [], "model_calls": []}


def stop():
    global _current
    record, _current = _current, None
    return record or {"tool_calls": [], "model_calls": []}


def model_call(usage):
    """llm.call_model 每次成功调用后呼叫这里。"""
    if _current is not None:
        _current["model_calls"].append({
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
        })


def tool_call(name, arguments, error):
    """agent.run_tool 每次执行工具后呼叫这里。"""
    if _current is not None:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            args = arguments  # 模型给的参数不是合法 JSON，原样记下来
        _current["tool_calls"].append({"name": name, "args": args, "error": error})
