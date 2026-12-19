"""Behaviour on errors: SEC rate limits, transient relay errors, non-standard relay replies. / 出错时的行为：SEC 限速、中转站暂时出错、中转站回传格式不标准。

All fake responses, no network, no cost. / 全部用假的回应，不上网、不花钱。
Usage (from the project root): python tests\\test_robustness.py / 用法（在项目根目录）：python tests\\test_robustness.py
"""
import json
import os
import sys
from pathlib import Path

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import requests  # noqa: E402

import agent  # noqa: E402
import config  # noqa: E402
import llm  # noqa: E402
from tools import sec, sec_reader  # noqa: E402

# Placeholder model settings so this offline test runs without a .env (all requests here are fake)
# 假的模型设置，让这个离线测试不用 .env 也能跑（这里的请求全部是假的）
config.BASE_URL = config.BASE_URL or "https://relay.test/v1"
config.API_KEY = config.API_KEY or "test-key"
config.MODEL = config.MODEL or "test-model"


class FakeResp:
    def __init__(self, status, body=None, text=""):
        self.status_code = status
        self._body = body
        self.text = text or json.dumps(body or {})
        self.encoding = "utf-8"

    def json(self):
        return self._body


def expect_error(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except Exception as e:
        return str(e)
    raise AssertionError("应该出错，结果没有")


# ========== A. An SEC rate limit must not be read as "no data" / SEC 限速不能当成"没有数据" ==========
print("A. SEC 出错时")
sec.SEC_USER_AGENT = "test test@example.com"
sec_reader.SEC_USER_AGENT = "test test@example.com"
sec.to_cik = lambda c: "0000320193"

for status in (403, 429, 503):
    sec.requests.get = lambda *a, s=status, **k: FakeResp(s)
    msg = expect_error(sec.get_company_financials, "AAPL", "revenue")
    assert "找不到" not in msg, msg
    assert str(status) in msg and "不代表没有数据" in msg, msg
print("  ✓ 403 / 429 / 503：财报工具回报 SEC 出错，不再说「找不到营收」")

sec.requests.get = lambda *a, **k: FakeResp(404)
msg = expect_error(sec.get_company_financials, "AAPL", "revenue")
assert "找不到「营收」" in msg, msg
print("  ✓ 404（真的没有这个科目）：照旧说找不到")

sec_reader.requests.get = lambda *a, **k: FakeResp(403)
msg = expect_error(sec_reader.fetch_text, "https://www.sec.gov/x.htm")
assert "限速" in msg, msg
print("  ✓ 读文件遇到 403：说明是限速")


# ========== B. Retry transient relay errors / 中转站暂时出错要重试 ==========
print("\nB. 中转站暂时出错时")
waits = []
llm.time.sleep = waits.append
OK = {"choices": [{"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


def fake_post(sequence):
    calls = iter(sequence)

    def post(*a, **k):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item
    return post


llm.requests.post = fake_post([FakeResp(502), FakeResp(200, OK)])
waits.clear()
assert llm.call_model([{"role": "user", "content": "x"}])["choices"][0]["message"]["content"] == "hi"
assert waits == [3]
print("  ✓ 502 一次：等 3 秒重试，成功")

llm.requests.post = fake_post([requests.Timeout(), FakeResp(429), FakeResp(200, OK)])
waits.clear()
llm.call_model([{"role": "user", "content": "x"}])
assert waits == [3, 10]
print("  ✓ 超时、再 429：重试两次，成功")

llm.requests.post = fake_post([FakeResp(503)] * 3)
waits.clear()
msg = expect_error(llm.call_model, [{"role": "user", "content": "x"}])
assert "503" in msg and waits == [3, 10]
print("  ✓ 一直 503：重试两次后放弃，回报错误")

llm.requests.post = fake_post([requests.ConnectionError("http://relay/secret-path")] * 3)
msg = expect_error(llm.call_model, [{"role": "user", "content": "x"}])
assert "连不上" in msg and "secret-path" not in msg, msg
print("  ✓ 一直连不上：错误信息不带网址")

llm.requests.post = fake_post([FakeResp(401, text="bad key")])
waits.clear()
expect_error(llm.call_model, [{"role": "user", "content": "x"}])
assert waits == []
print("  ✓ 401（key 错）：不重试，直接回报")

llm.requests.post = fake_post([FakeResp(200, {"error": "upstream busy"})])
msg = expect_error(llm.call_model, [{"role": "user", "content": "x"}])
assert "没有 choices" in msg, msg
print("  ✓ 回 200 但没有 choices：清楚说明，不是看不懂的 KeyError")


# ========== C. Run tool calls whenever present, regardless of finish_reason / 有工具调用就执行，不管 finish_reason ==========
print("\nC. 中转站带了工具调用却回 finish_reason=stop")
final = json.dumps({"answer": "OPR 是 2.75%", "data": [
    {"item": "OPR", "value": "2.75%", "date": "2025-07-09", "source": "BNM", "url": ""}],
    "explanation": [], "limitations": []}, ensure_ascii=False)
replies = iter([
    {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "get_opr", "arguments": "{}"}}]}}]},
    {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": final}}]},
])
ran = []
agent.call_model = lambda *a, **k: next(replies)
agent.make_plan = lambda *a, **k: None
agent.TOOL_FUNCTIONS["get_opr"] = lambda: ran.append("get_opr") or {"opr": 2.75}
text, answer, calls = agent.run_agent("马来西亚 OPR 是多少？")
assert ran == ["get_opr"], ran
assert isinstance(answer, dict) and "2.75" in answer["answer"]
assert calls == [{"name": "get_opr", "args": {}, "error": None}], calls
print("  ✓ 照样执行了工具，再交出合格的答案；也回传这一题的工具调用记录")

# ========== D. No .env: a clear message, not a KeyError / 没有 .env：清楚提示，不是 KeyError ==========
print("\nD. 没有设置模型（没有 .env）")
saved = config.API_KEY
config.API_KEY = ""
llm.requests.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应该送出请求"))
msg = expect_error(llm.call_model, [{"role": "user", "content": "x"}])
assert "RELAY_API_KEY" in msg and ".env.example" in msg, msg
config.API_KEY = saved
print("  ✓ 缺少 RELAY_API_KEY：说明要复制 .env.example，而且不送出请求")

print("\n全部通过 ✅")
