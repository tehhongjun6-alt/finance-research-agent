"""4a 测试：不调用模型、不上网，只测校验和停止规则。

用法（在项目根目录）：python tests\test_validation.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import agent  # noqa: E402
from validation import validate_args  # noqa: E402


# ========== 1. validate_args ==========

CASES = [
    # (说明, 工具, 参数, 是否应该通过)
    ("正确参数", "get_fred_series", {"series_id": "DGS10", "limit": 5}, True),
    ("正确日期", "get_fred_series", {"series_id": "DGS10", "start_date": "2024-01-01"}, True),
    ("缺少必填", "get_fred_series", {"limit": 5}, False),
    ("类型错误：数字写成字符串", "get_opr_history", {"year": "2025"}, False),
    ("类型错误：布尔当数字", "get_opr_history", {"year": True}, False),
    ("超出范围", "get_fred_series", {"series_id": "DGS10", "limit": 500}, False),
    ("enum 不合法", "get_fred_series", {"series_id": "DGS10", "units": "percent"}, False),
    ("日期格式错", "get_fred_series", {"series_id": "DGS10", "start_date": "2024/01/01"}, False),
    ("日期不存在", "get_fred_series", {"series_id": "DGS10", "start_date": "2025-02-30"}, False),
    ("多出不存在的参数", "get_opr", {"country": "MY"}, False),
    ("数组里的 enum 错", "get_company_filings", {"cik": "320193", "form_types": ["10-K", "13F"]}, False),
    ("数组正确", "get_company_filings", {"cik": "320193", "form_types": ["10-K", "8-K"]}, True),
    ("不存在的工具", "get_stock_price", {"ticker": "AAPL"}, False),
]

print("=== 1. validate_args ===")
for label, tool, args, should_pass in CASES:
    errors = validate_args(tool, args)
    passed = not errors
    assert passed == should_pass, f"{label} 结果不对: {errors}"
    print(f"  ✓ {label}" + ("" if passed else f" → {errors[0]}"))


# ========== 2. 停止规则（用假模型） ==========

def fake_model(responses):
    """按顺序返回预先写好的回复；回复是 Exception 就抛出。"""
    it = iter(responses)

    def call(messages, tools=None, response_format=None):
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r
    return call


def tool_call_reply(name, args):
    return {"choices": [{"finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "x", "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)}}],
    }}]}


def final_reply(text):
    return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text}}]}


GOOD_ANSWER = json.dumps({
    "answer": "OPR 是 2.75%",
    "data": [{"item": "OPR", "value": "2.75%", "date": "2025", "source": "BNM", "url": ""}],
    "explanation": ["OPR 是马来西亚的基准利率"],
    "limitations": [],
}, ensure_ascii=False)

agent.make_plan = lambda q: None  # 跳过规划，只测执行阶段

print("\n=== 2. 停止规则 ===")

# 2a. 模型一直传错参数 → 第 3 次停止，不会无限循环
agent.call_model = fake_model([tool_call_reply("get_opr_history", {"year": "2025"})] * 20)
result = agent.run_agent("测试")
assert "连续失败 3 次" in result, result
print("  ✓ 同一工具连续失败 3 次就停止")

# 2b. 模型第一次传错、看到错误后改正 → 正常执行（这里用会上网的 get_opr 以外的工具，改用假函数）
agent.TOOL_FUNCTIONS["get_opr_history"] = lambda year: [{"year": year, "new_opr_level": 2.75}]
agent.call_model = fake_model([
    tool_call_reply("get_opr_history", {"year": "2025"}),
    tool_call_reply("get_opr_history", {"year": 2025}),
    final_reply(GOOD_ANSWER),
])
result = agent.run_agent("测试")
assert result.startswith("答案：OPR 是 2.75%"), result
print("  ✓ 模型看到错误后改正，可以继续完成")

print("\n=== 3. 最终答案格式（4b） ===")

# 3a. 第一次交普通文字 → 退回 → 第二次交合格 JSON → 显示整理好的文字
agent.call_model = fake_model([final_reply("OPR 是 2.75%"), final_reply(GOOD_ANSWER)])
result = agent.run_agent("测试")
assert "📊 数据（来自工具）" in result and "💬 模型补充说明" in result, result
print("  ✓ 格式不合格会退回，改好后正常显示")

# 3b. 一直不合格 → 退回 2 次后放弃，显示原文
agent.call_model = fake_model([final_reply("OPR 是 2.75%")] * 3)
result = agent.run_agent("测试")
assert result.startswith("⚠ 答案格式不合格"), result
print("  ✓ 一直不合格就停止，显示原文")

# 2c. 中转站坏掉 → 直接停止返回，不重试
agent.call_model = fake_model([RuntimeError("模型调用失败 502: Bad Gateway")])
result = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
print("  ✓ 模型调用失败就停止")

# 2d. 规划阶段也坏掉 → 跳过规划，进入执行后停止
def broken_plan(q):
    raise RuntimeError("timeout")
agent.make_plan = broken_plan
agent.call_model = fake_model([RuntimeError("timeout")])
result = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
print("  ✓ 规划失败不会崩溃")

print("\n全部通过 ✅")
