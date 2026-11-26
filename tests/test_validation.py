"""4a 测试：不调用模型、不上网，只测校验和停止规则。

用法（在项目根目录）：python tests\test_validation.py
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # Windows 终端也能印 ✓ ⚠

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
    ("不存在的工具", "get_weather", {"city": "KL"}, False),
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

agent.make_plan = lambda q, h="": None  # 跳过规划，只测执行阶段

print("\n=== 2. 停止规则 ===")

# 2a. 模型一直传错参数 → 第 3 次停止，不会无限循环
agent.call_model = fake_model([tool_call_reply("get_opr_history", {"year": "2025"})] * 20)
result, _ = agent.run_agent("测试")
assert "连续失败 3 次" in result, result
print("  ✓ 同一工具连续失败 3 次就停止")

# 2b. 模型第一次传错、看到错误后改正 → 正常执行（这里用会上网的 get_opr 以外的工具，改用假函数）
agent.TOOL_FUNCTIONS["get_opr_history"] = lambda year: [{"year": year, "new_opr_level": 2.75}]
agent.call_model = fake_model([
    tool_call_reply("get_opr_history", {"year": "2025"}),
    tool_call_reply("get_opr_history", {"year": 2025}),
    final_reply(GOOD_ANSWER),
])
result, _ = agent.run_agent("测试")
assert result.startswith("答案：OPR 是 2.75%"), result
print("  ✓ 模型看到错误后改正，可以继续完成")

print("\n=== 3. 最终答案格式（4b） ===")

# 3a. 第一次交普通文字 → 退回 → 第二次交合格 JSON → 显示整理好的文字
agent.call_model = fake_model([final_reply("OPR 是 2.75%"), final_reply(GOOD_ANSWER)])
result, _ = agent.run_agent("测试")
assert "📊 数据（来自工具）" in result and "💬 模型补充说明" in result, result
print("  ✓ 格式不合格会退回，改好后正常显示")

# 3b. 一直不合格 → 退回 2 次后放弃，显示原文
agent.call_model = fake_model([final_reply("OPR 是 2.75%")] * 3)
result, _ = agent.run_agent("测试")
assert result.startswith("⚠ 答案格式不合格"), result
print("  ✓ 一直不合格就停止，显示原文")

# 2c. 中转站坏掉 → 直接停止返回，不重试
agent.call_model = fake_model([RuntimeError("模型调用失败 502: Bad Gateway")])
result, _ = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
print("  ✓ 模型调用失败就停止")

# 2d. 规划阶段也坏掉 → 跳过规划，进入执行后停止
def broken_plan(q, h=""):
    raise RuntimeError("timeout")
agent.make_plan = broken_plan
agent.call_model = fake_model([RuntimeError("timeout")])
result, _ = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
print("  ✓ 规划失败不会崩溃")

print("\n=== 4. 短期记忆 ===")
from memory import ShortMemory  # noqa: E402

memory = ShortMemory()
memory.add("苹果 2024 营收多少？", json.loads(GOOD_ANSWER))

# 记录 planner 和模型各自收到了什么
seen = {}
def spy_plan(q, history_text=""):
    seen["history"] = history_text
    return None
def spy_model(messages, tools=None, response_format=None):
    seen["messages"] = list(messages)  # 存副本：agent 之后还会往同一个清单加东西
    return final_reply(GOOD_ANSWER)

agent.make_plan = spy_plan
agent.call_model = spy_model
text, answer = agent.run_agent("那利润呢？", memory)

assert "苹果 2024 营收多少？" in seen["history"], seen["history"]
print("  ✓ planner 看得到之前的对话")

roles = [m["role"] for m in seen["messages"]]
assert roles == ["system", "user", "assistant", "user"], roles
assert seen["messages"][1]["content"] == "苹果 2024 营收多少？"
assert seen["messages"][-1]["content"].startswith("那利润呢？")
print("  ✓ 模型收到的顺序：system → 上一轮问答 → 新问题")

assert isinstance(answer, dict) and text.startswith("答案：")
print("  ✓ 返回 (显示文字, 存记忆用的 JSON)")

# 出错时第二个是 None，main.py 就不会把错误记进去
agent.call_model = fake_model([RuntimeError("502")])
_, answer = agent.run_agent("测试", memory)
assert answer is None
print("  ✓ 出错时不存进记忆")

print("\n=== 5. 记忆只存精简版 + 完整版存 logs ===")
full = {
    "answer": "英伟达本月下跌",
    "data": [{"item": "NVDA 收盘", "value": "125.53", "date": "2026-11-20",
              "source": "Twelve Data", "url": "https://example.com/very/long/url"}],
    "explanation": ["没核实的推论"],
    "limitations": ["只跟当题有关的限制"],
}
m = ShortMemory()
m.add("英伟达怎么了？", full)
stored = json.loads(m.turns[0]["answer"])
assert set(stored) == {"answer", "data"}, stored
assert stored["data"][0] == {"item": "NVDA 收盘", "value": "125.53",
                             "date": "2026-11-20", "source": "Twelve Data"}, stored
print("  ✓ 记忆只留 answer + data，data 去掉 url")
assert "explanation" in full and full["data"][0]["url"]
print("  ✓ 原本的答案没有被改动（屏幕显示照旧）")

m.add("那利润呢？", "请问是哪一家公司？")
assert m.turns[1]["answer"] == "请问是哪一家公司？"
print("  ✓ 反问这类普通文字照原样存")

import tempfile  # noqa: E402
import time  # noqa: E402
from log import ConversationLog  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    log = ConversationLog(d)
    p1 = log.add("英伟达怎么了？", full, "显示文字")
    log.add("出错的一题", None, "⛔ 模型调用失败")
    lines = p1.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    rec = json.loads(lines[0])
    assert rec["answer"] == full and rec["display"] == "显示文字"
    print("  ✓ logs 存完整答案（含 explanation、url），出错的一题也记")
    log.new_file()
    time.sleep(1.1)  # 文件名精确到秒
    p2 = log.add("新话题", "好", "好")
    assert p2 != p1
    print("  ✓ new 之后写进新的文件")

print("\n全部通过 ✅")
