"""4a tests: no model calls, no network; only validation and stop rules. / 4a 测试：不调用模型、不上网，只测校验和停止规则。

Usage (from the project root): python tests\test_validation.py / 用法（在项目根目录）：python tests\test_validation.py
"""
import contextlib
import io
import json
import os
import sys

# Offline test: turn Langfuse off so no traces are sent (.env does not override variables already set)
# 离线测试：关掉 Langfuse，不送任何 trace（.env 不会覆盖已经设好的环境变量）
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # So the Windows terminal can print ✓ ⚠ / Windows 终端也能印 ✓ ⚠

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import agent  # noqa: E402
from validation import validate_args  # noqa: E402


# ========== 1. validate_args ==========

CASES = [
    # (description, tool, arguments, should pass) / (说明, 工具, 参数, 是否应该通过)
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


# ========== 2. Stop rules (with a fake model) / 停止规则（用假模型） ==========

def fake_model(responses):
    """Return pre-written replies in order; raise if the reply is an Exception."""  # 按顺序返回预先写好的回复；回复是 Exception 就抛出。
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

agent.make_plan = lambda q, h="", lang="zh": None  # Skip planning; test only the execution phase / 跳过规划，只测执行阶段

print("\n=== 2. 停止规则 ===")

# 2a. Model keeps sending bad arguments -> stops on the 3rd, no infinite loop / 2a. 模型一直传错参数 → 第 3 次停止，不会无限循环
agent.call_model = fake_model([tool_call_reply("get_opr_history", {"year": "2025"})] * 20)
result, _, _ = agent.run_agent("测试")
assert "连续失败 3 次" in result, result
print("  ✓ 同一工具连续失败 3 次就停止")

# 2b. Model sends bad arguments once, fixes them after seeing the error -> runs normally (uses a fake function instead of the networked get_opr)
# 2b. 模型第一次传错、看到错误后改正 → 正常执行（这里用会上网的 get_opr 以外的工具，改用假函数）
agent.TOOL_FUNCTIONS["get_opr_history"] = lambda year: [{"year": year, "new_opr_level": 2.75}]
agent.call_model = fake_model([
    tool_call_reply("get_opr_history", {"year": "2025"}),
    tool_call_reply("get_opr_history", {"year": 2025}),
    final_reply(GOOD_ANSWER),
])
result, _, _ = agent.run_agent("测试")
assert result.startswith("答案：OPR 是 2.75%"), result
print("  ✓ 模型看到错误后改正，可以继续完成")

print("\n=== 3. 最终答案格式（4b） ===")

# 3a. Plain text first -> sent back -> valid JSON second -> rendered text shown / 3a. 第一次交普通文字 → 退回 → 第二次交合格 JSON → 显示整理好的文字
agent.call_model = fake_model([final_reply("OPR 是 2.75%"), final_reply(GOOD_ANSWER)])
result, _, _ = agent.run_agent("测试")
assert "📊 数据（来自工具）" in result and "💬 模型补充说明" in result, result
print("  ✓ 格式不合格会退回，改好后正常显示")

english_calls = []
english_answer = {"reply": "Let’s talk about interest rates.", "answer": "This is an overview of interest rates.",
                  "data": [], "explanation": [], "limitations": []}
english_replies = iter([final_reply("Not JSON"), final_reply(json.dumps(english_answer))])


def english_model(messages, tools=None):
    english_calls.append(list(messages))
    return next(english_replies)


agent.call_model = english_model
agent.run_agent("请解释利率", lang="en")
assert agent.ANSWER_LANGUAGE_RULE["en"] in english_calls[0][0]["content"]
assert "{language_rule}" not in english_calls[0][0]["content"]
assert "return the complete JSON" in english_calls[1][-1]["content"]
assert agent.ANSWER_LANGUAGE_RULE["en"] in english_calls[1][-1]["content"]

from answer import AnswerLanguageError, check_answer, matches_language  # noqa: E402

zh_answer = dict(english_answer, reply="我们来聊聊利率。", answer="这里解释利率的含义。")
assert check_answer(english_answer, lang="en") == []
assert check_answer(zh_answer) == []
errors = check_answer(dict(english_answer, reply=zh_answer["reply"]), lang="en")
assert len(errors) == 1 and isinstance(errors[0], AnswerLanguageError)
assert "reply must be in English" in errors[0] and "complete JSON" in errors[0]
errors = check_answer(dict(zh_answer, answer=english_answer["answer"]), lang="zh")
assert len(errors) == 1 and "answer 必须用中文" in errors[0] and "完整的 JSON" in errors[0]
numeric_reply = dict(english_answer, reply="2.75%", data=json.loads(GOOD_ANSWER)["data"])
assert check_answer(numeric_reply, lang="en") == []
assert matches_language("中" + "a" * 20, "en") and not matches_language("中" + "a" * 19, "en")
assert matches_language("中文汉字" + "a" * 6, "zh") and not matches_language("中文汉" + "a" * 7, "zh")
assert matches_language("ABCD 123。", "zh") and not matches_language("ABCDE", "zh")
assert matches_language("这是一个网址。https://example.com/a-very-long-url", "zh")
assert matches_language("Read this page: https://example.com/中文网址", "en")
print("  ✓ 按栏位检查中英文比例，边界、数字和网址按规则处理")

wrong_language = final_reply(json.dumps(zh_answer, ensure_ascii=False))
english_calls.clear()
english_replies = iter([wrong_language, final_reply(json.dumps(english_answer))])
agent.call_model = english_model
text, answer, tools = agent.run_agent("请解释利率", lang="en")
assert answer == english_answer and len(english_calls) == 2 and not tools
assert "Answer: " + english_answer["answer"] in text
assert "📊 Data (from tools)\n- None" in text
assert "reply must be in English" in english_calls[-1][-1]["content"]

original_reply = "是 2.75%。" + zh_answer["reply"]
repaired_wrong_language = dict(zh_answer, reply=original_reply)
english_calls.clear()
english_replies = iter([final_reply(json.dumps(repaired_wrong_language, ensure_ascii=False))]
                       * (agent.MAX_ANSWER_RETRIES + 1))
text, answer, tools = agent.run_agent("请解释利率", lang="en")
assert len(english_calls) == agent.MAX_ANSWER_RETRIES + 1
assert text == original_reply and answer is None and not tools
print("  ✓ 语言不符会重写；重写耗尽只显示原始 reply，失败答案不存入记忆")

import planner  # noqa: E402

planner_prompts = []


def clarification_model(messages, **kwargs):
    prompt = messages[0]["content"]
    planner_prompts.append(prompt)
    language = "en" if planner.CLARIFICATION_LANGUAGE_RULE["en"] in prompt else "zh"
    question = {"en": "Which interest rate do you mean?", "zh": "你指的是哪种利率？"}[language]
    return final_reply(json.dumps({
        "goal": "Clarify the rate",
        "needs_clarification": True,
        "clarification_question": question,
    }, ensure_ascii=False))


saved_planner, saved_model = agent.make_plan, planner.call_model
agent.make_plan, planner.call_model = planner.make_plan, clarification_model
try:
    for lang, question in (("en", "Which interest rate do you mean?"), ("zh", "你指的是哪种利率？")):
        text, answer, tools = agent.run_agent("利率是多少？", lang=lang)
        assert text == answer == planner.CLARIFICATION_PREFIX[lang] + question and not tools
        assert planner.CLARIFICATION_LANGUAGE_RULE[lang] in planner_prompts[-1]
        assert "{language_rule}" not in planner_prompts[-1]
finally:
    agent.make_plan, planner.call_model = saved_planner, saved_model

# 3b. Never valid -> gives up after 2 send-backs, shows the raw text / 3b. 一直不合格 → 退回 2 次后放弃，显示原文
agent.call_model = fake_model([final_reply("OPR 是 2.75%")] * 3)
result, _, _ = agent.run_agent("测试")
assert result.startswith("⚠ 答案格式不合格"), result
print("  ✓ 一直不合格就停止，显示原文")

# 2c. Relay broken -> stop and return directly, no retry / 2c. 中转站坏掉 → 直接停止返回，不重试
agent.call_model = fake_model([RuntimeError("模型调用失败 502: Bad Gateway")])
result, _, _ = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
agent.call_model = fake_model([RuntimeError("模型调用失败 502: Bad Gateway")])
text, answer, _ = agent.run_agent("测试", lang="en")
assert text == "⛔ The model call failed at step 1." and answer is None
print("  ✓ 模型调用失败就停止，中英文各用对应的提示")

# 2d. Planning phase broken too -> skip planning, stop during execution / 2d. 规划阶段也坏掉 → 跳过规划，进入执行后停止
def broken_plan(q, h="", lang="zh"):
    raise RuntimeError("timeout")
agent.make_plan = broken_plan
agent.call_model = fake_model([RuntimeError("timeout")])
result, _, _ = agent.run_agent("测试")
assert result.startswith("⛔ 模型调用失败"), result
print("  ✓ 规划失败不会崩溃")

print("\n=== 4. 短期记忆 ===")
from memory import ShortMemory  # noqa: E402

memory = ShortMemory()
memory.add("苹果 2024 营收多少？", json.loads(GOOD_ANSWER))

# Record what the planner and the model each received / 记录 planner 和模型各自收到了什么
seen = {}
def spy_plan(q, history_text="", lang="zh"):
    seen["history"] = history_text
    seen["lang"] = lang
    return None
def spy_model(messages, tools=None, response_format=None):
    seen["messages"] = list(messages)  # Store a copy: the agent keeps appending to the same list later / 存副本：agent 之后还会往同一个清单加东西
    return final_reply(GOOD_ANSWER)

agent.make_plan = spy_plan
agent.call_model = spy_model
text, answer, _ = agent.run_agent("那利润呢？", memory)

assert "苹果 2024 营收多少？" in seen["history"], seen["history"]
assert seen["lang"] == "zh" and "必须用中文" in seen["messages"][0]["content"]
print("  ✓ planner 看得到之前的对话")

roles = [m["role"] for m in seen["messages"]]
assert roles == ["system", "user", "assistant", "user"], roles
assert seen["messages"][1]["content"] == "苹果 2024 营收多少？"
assert seen["messages"][-1]["content"].startswith("那利润呢？")
print("  ✓ 模型收到的顺序：system → 上一轮问答 → 新问题")

assert isinstance(answer, dict) and text.startswith("答案：")
print("  ✓ 返回 (显示文字, 存记忆用的 JSON)")

# The second value is None on error, so main.py won't store the error / 出错时第二个是 None，main.py 就不会把错误记进去
agent.call_model = fake_model([RuntimeError("502")])
_, answer, _ = agent.run_agent("测试", memory)
assert answer is None
print("  ✓ 出错时不存进记忆")

many = ShortMemory()
for i in range(12):
    many.add(f"第 {i} 题", "短回答")
assert len(many) == 12 and many.turns[0]["question"] == "第 0 题"
print("  ✓ 不限轮数：12 轮短对话全部留着")
small = ShortMemory(max_chars=50)
for i in range(5):
    small.add(f"第 {i} 题", "回答" * 5)
assert small.total_chars() <= 50 and small.turns[-1]["question"] == "第 4 题" and small.turns[0]["question"] != "第 0 题"
print("  ✓ 只看字数：超过上限就从最旧的一轮开始丢")

tm = ShortMemory()
tm.add("OPR 多少？", "2.75%", tools=[{"name": "get_opr", "args": {}, "error": None, "extra": "x"}])
tm.add("你好", "你好！")
assert tm.turns[0]["tools"] == [{"name": "get_opr", "args": {}, "error": None}] and tm.turns[1]["tools"] == []
assert tm.total_chars() == len("OPR 多少？2.75%你好你好！")
assert [m["content"] for m in tm.to_messages()] == ["OPR 多少？", "2.75%", "你好", "你好！"] and "get_opr" not in tm.to_text()
print("  ✓ 每轮记下用过的工具；没给就是空列表；工具记录不送给模型、不算字数")

from memory import classify  # noqa: E402


def turn(answer, tools=()):
    cm = ShortMemory()
    cm.add("问题", answer, tools=[{"name": n, "args": {}, "error": None} for n in tools])
    return cm.turns[0]


plain = {"answer": "OPR 2.75%", "data": [{"item": "OPR", "value": "2.75%", "date": "2025-07-09", "source": "BNM"}]}
calc = {"answer": "跌 14%", "data": [{"item": "跌幅", "value": "-14.01%", "date": "2026-11-20", "source": "由收盘价计算"}]}
assert classify(turn("你好！")) == "A"
assert classify(turn("需要更多信息：哪个国家？")) == "A"
assert classify(turn({"answer": "升息会压估值", "data": []})) == "A"
assert classify(turn(plain, ["get_opr"])) == "A"
assert classify(turn(plain, ["get_opr", "get_opr_history"])) == "A"
print("  ✓ A（丢）：打招呼、反问、问概念、简单工具 2 次以内")
assert classify(turn(plain, ["get_opr", "get_opr_history", "get_fred_series"])) == "B"
assert classify(turn(plain, ["read_filing"])) == "B"
assert classify(turn(plain, ["search_fred_series"])) == "B"
assert classify(turn(calc, ["get_stock_price"])) == "B"
print("  ✓ B（留）：用了 read_filing / search_fred_series、调用 3 次以上、有'由 XX 计算'的数字")

zm = ShortMemory()
assert zm.pinned == "" and zm.summary == "" and zm.turns == []
zm.add("问", "答")
zm.pinned, zm.summary = "用户偏好：用令吉", "重点：苹果营收 3910.35 亿"
assert zm.total_chars() == len("问答") + len(zm.pinned) + len(zm.summary)
zm.clear()
assert zm.pinned == "" and zm.summary == "" and zm.turns == []
print("  ✓ 记忆分三区（固定区、重点区、最近对话）；字数三区一起算；clear 三区全清")

import memory as memory_mod  # noqa: E402

# Offline: compression must never call the real model / 离线测试：压缩绝对不能调用真的模型
memory_mod.call_model = lambda *a, **k: final_reply('{"preferences": [], "questions": {}}')
long_a = "简单回答" * 25  # 100 字
b_answer = {"answer": "FY2024 有 164,000 名员工", "data": [{"item": "员工", "value": "164,000", "date": "FY2024", "source": "SEC"}]}
cm = ShortMemory(trigger_chars=700, target_chars=350, summary_max_chars=1000)
cm.add("Q0 读年报员工", b_answer, tools=[{"name": "read_filing", "args": {}}])
for i in range(1, 6):
    cm.add(f"Q{i} 闲聊", long_a)
assert cm.summary == "" and len(cm) == 6
print("  ✓ 没超过触发字数：不压缩")
cm.add("Q6 闲聊", long_a)
assert [t["question"] for t in cm.turns] == ["Q4 闲聊", "Q5 闲聊", "Q6 闲聊"], [t["question"] for t in cm.turns]
assert cm.total_chars() - len(cm.summary) <= 350, cm.total_chars()
assert "Q0 读年报员工" in cm.summary and "闲聊" not in cm.summary, cm.summary
print("  ✓ 超过触发字数：旧对话移出；B（读年报）进重点区、A（闲聊）丢掉；最近 3 轮不动")

big = ShortMemory(trigger_chars=100, target_chars=50, summary_max_chars=1000)
for i in range(4):
    big.add(f"Q{i}", long_a)
assert [t["question"] for t in big.turns] == ["Q1", "Q2", "Q3"]
print("  ✓ 最近 3 轮就算超过目标字数也不压缩")

rewrites = []


def fake_rewrite(reply):
    def call(messages, tools=None, response_format=None):
        rewrites.append(messages[0]["content"])
        if isinstance(reply, Exception):
            raise reply
        return final_reply(reply)
    return call


memory_mod.call_model = fake_rewrite("不该被调用")
sm = ShortMemory(trigger_chars=10**6, summary_max_chars=100)
sm._merge_summary(["一 1.5%"]); sm._merge_summary(["二 2.75%"])
assert sm.summary == "一 1.5%\n\n二 2.75%" and rewrites == []
print("  ✓ 重点区没超过上限：直接接上去，不调用模型")

old = "问题：A\n结论：营收 3,910.35 亿（2024-09-28）" + "，说明" * 20
memory_mod.call_model = fake_rewrite("问题：A\n结论：营收 3,910.35 亿（2024-09-28）")
sm = ShortMemory(trigger_chars=10**6, summary_max_chars=60)
sm._merge_summary([old])
assert sm.summary == "问题：A\n结论：营收 3,910.35 亿（2024-09-28）" and len(rewrites) == 1 and "60 字" in rewrites[0]
print("  ✓ 超过上限：让模型整段重写，数字没变就采用")

for bad, why in [("问题：A\n结论：营收 4,000 亿", "改了数字"), ("太长" * 40, "还是太长"), (RuntimeError("502"), "模型出错")]:
    memory_mod.call_model = fake_rewrite(bad)
    sm = ShortMemory(trigger_chars=10**6, summary_max_chars=62)
    with contextlib.redirect_stdout(io.StringIO()):
        sm._merge_summary(["一" * 30]); sm._merge_summary(["二" * 30]); sm._merge_summary(["三" * 30])
    assert sm.summary == "二" * 30 + "\n\n" + "三" * 30, (why, sm.summary)
print("  ✓ 模型重写改了数字 / 还是太长 / 出错：不采用，改成丢掉最旧的一条")

from memory import review_turns  # noqa: E402

rt = [{"question": "以后金额都用令吉，苹果 FY2024 营收多少？", "answer": "3,910.35 亿美元"},
      {"question": "那利润呢？", "answer": "937.36 亿美元"}]
memory_mod.call_model = fake_rewrite(json.dumps({
    "preferences": ["以后金额都用令吉", "用户喜欢简短回答"],
    "questions": {"1": "苹果公司 FY2024 的净利润是多少？", "0": "不该改"}}, ensure_ascii=False))
prefs, qs = review_turns(rt, [1])
assert prefs == ["以后金额都用令吉"], prefs
assert qs == {1: "苹果公司 FY2024 的净利润是多少？"}, qs
print("  ✓ 偏好只收用户原文（模型自己编的'喜欢简短回答'不收）；只改 B 轮的问题")
memory_mod.call_model = fake_rewrite(json.dumps({"preferences": [], "questions": {"1": "苹果 2023 年利润 999 亿吗？"}}, ensure_ascii=False))
assert review_turns(rt, [1]) == ([], {})
memory_mod.call_model = fake_rewrite("不是 JSON")
with contextlib.redirect_stdout(io.StringIO()):
    assert review_turns(rt, [1]) == ([], {})
print("  ✓ 补完整的问题多出原本没有的数字：不采用；模型回的不是 JSON：当作没有")

pm = ShortMemory(trigger_chars=700, target_chars=350, summary_max_chars=10**4)
memory_mod.call_model = fake_rewrite(json.dumps({"preferences": ["以后金额都用令吉"], "questions": {"0": "苹果公司 FY2024 营收是多少？"}}, ensure_ascii=False))
pm.add("以后金额都用令吉，苹果营收多少？", {"answer": "3,910.35 亿美元", "data": [{"item": "营收", "value": "3,910.35 亿美元", "date": "FY2024", "source": "由 SEC 计算"}]})
for i in range(6):
    pm.add(f"Q{i} 闲聊", long_a)
assert pm.pinned == "以后金额都用令吉" and "问题：苹果公司 FY2024 营收是多少？" in pm.summary and "3,910.35 亿美元" in pm.summary, (pm.pinned, pm.summary)
print("  ✓ 压缩时：偏好进固定区（原文）、B 轮用完整问题进重点区、数字照抄")
memory_mod.call_model = lambda *a, **k: final_reply('{"preferences": [], "questions": {}}')

# ---------- 14: whole compression flow / 整条压缩流程 ----------
def b_turn(q, value):
    return {"answer": f"{q} 是 {value}", "data": [{"item": q, "value": value, "date": "2024", "source": "由 SEC 计算"}]}


memory_mod.call_model = fake_rewrite(json.dumps({"preferences": ["以后都用令吉"], "questions": {}}, ensure_ascii=False))
fm = ShortMemory(trigger_chars=600, target_chars=300, summary_max_chars=10**4)
fm.add("以后都用令吉，A 营收？", b_turn("A 营收", "100.5"))
for i in range(6):
    fm.add(f"闲聊{i}", long_a)
fm.add("以后都用令吉，B 营收？", b_turn("B 营收", "200.5"))
for i in range(6, 12):
    fm.add(f"闲聊{i}", long_a)
assert fm.pinned == "以后都用令吉", fm.pinned
assert "A 营收：100.5" in fm.summary and "B 营收：200.5" in fm.summary, fm.summary
assert fm.summary.index("A 营收") < fm.summary.index("B 营收")
print("  ✓ 压缩两次：偏好只记一次；两次的重点都留着，旧的在前")

msgs = fm.to_messages()
assert "100.5" in msgs[0]["content"] and "200.5" in msgs[0]["content"] and len(fm) == 3
print("  ✓ 压缩后模型看得到重点区的数字，最近 3 轮照原文")

rewrites.clear()
memory_mod.call_model = fake_rewrite("问题：重写后\n结论：100.5 和 200.5")
rm = ShortMemory(trigger_chars=600, target_chars=300, summary_max_chars=90)
rm.summary = memory_mod.summary_entry({"question": "A 营收？", "answer": json.dumps(b_turn("A 营收", "100.5"), ensure_ascii=False), "tools": []})
rm.add("B 营收？", b_turn("B 营收", "200.5"))
with contextlib.redirect_stdout(io.StringIO()):  # The fake reply is not JSON for the preference step; that warning is expected / 假回复在挑偏好那步不是 JSON，警告是预期的
    for i in range(6):
        rm.add(f"闲聊{i}", long_a)
assert rm.summary == "问题：重写后\n结论：100.5 和 200.5", rm.summary
print("  ✓ 压缩时重点区超过上限：交给模型重写（数字没变就采用）")

memory_mod.call_model = lambda *a, **k: final_reply('{"preferences": [], "questions": {}}')
am = ShortMemory(trigger_chars=600, target_chars=300)
for i in range(8):
    am.add(f"闲聊{i}", long_a)
assert am.summary == "" and am.pinned == "" and len(am) < 8, (am.summary, am.pinned, len(am))
print("  ✓ 全部是 A（闲聊）：重点区和固定区都不加东西")

hm = ShortMemory(max_chars=400, trigger_chars=300, target_chars=200)
for i in range(4):
    hm.add(f"长{i}", "很长" * 100)
assert len(hm) == 1 and hm.turns[0]["question"] == "长3"
print("  ✓ 最近 3 轮本身就超过硬上限：最后一道保险从最旧的丢，至少留最新一轮")

om = ShortMemory()
assert om.to_messages() == [] and om.to_text() == ""
om.add("OPR 多少？", "2.75%")
assert [m["role"] for m in om.to_messages()] == ["user", "assistant"]
print("  ✓ 固定区、重点区都空：输出跟原本一样")
om.pinned, om.summary = "用户想用令吉计价", "问题：苹果员工？\n结论：164,000"
msgs = om.to_messages()
assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
assert "固定区" in msgs[0]["content"] and "令吉" in msgs[0]["content"] and "164,000" in msgs[0]["content"]
assert msgs[0]["content"].index("固定区") < msgs[0]["content"].index("重点区")
assert msgs[2]["content"] == "OPR 多少？"
txt = om.to_text()
assert txt.index("令吉") < txt.index("164,000") < txt.index("第 1 轮 用户：OPR 多少？")
print("  ✓ 模型和 planner 都先看到固定区 → 重点区 → 最近几轮；用户/助手一问一答的顺序不乱")

from memory import summary_entry  # noqa: E402

em = ShortMemory()
em.add("苹果 FY2024 有多少员工？", {"reply": "大约 16.4 万人，比去年多一点。", "answer": "约 164,000 名全职员工",
       "data": [{"item": "全职员工", "value": "164,000", "date": "2024-09-28", "source": "SEC 10-K", "url": "https://x"}]},
       tools=[{"name": "get_company_filings", "args": {"cik": "AAPL", "form_types": ["10-K"], "limit": 5}, "error": None},
              {"name": "read_filing", "args": {"url": "https://sec.gov/a.htm", "section": "Human Capital"}, "error": None},
              {"name": "read_filing", "args": {"url": "https://sec.gov/a.htm", "section": "Human Capital"}, "error": None},
              {"name": "get_fred_series", "args": {"series_id": "BAD"}, "error": "404"}])
entry = summary_entry(em.turns[0])
assert entry == """问题：苹果 FY2024 有多少员工？
结论：约 164,000 名全职员工
数字：
- 全职员工：164,000（2024-09-28，SEC 10-K）
怎么查到的：get_company_filings(cik=AAPL, form_types=['10-K'])；read_filing(url=https://sec.gov/a.htm, section=Human Capital)
讨论重点：大约 16.4 万人，比去年多一点。""", entry
print("  ✓ 重点区的一条：问题、结论、数字（程序照抄 data）、怎么查到的（工具和关键参数，不重复、不含失败的）、讨论重点")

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

m2 = ShortMemory()
m2.add("为什么跌？", dict(full, reply="主要是 11/20 那天收在 125.53，市场情绪转弱。"))
stored = json.loads(m2.turns[0]["answer"])
assert list(stored) == ["reply", "answer", "data"] and stored["reply"].startswith("主要是"), stored
m2.add("然后呢？", dict(full, reply="英伟达本月下跌"))
assert "reply" not in json.loads(m2.turns[1]["answer"])
print("  ✓ 记忆也存 reply（连问为什么时说法一致）；reply 和 answer 一样时只存一次")

m.add("那利润呢？", "请问是哪一家公司？")
assert m.turns[1]["answer"] == "请问是哪一家公司？"
print("  ✓ 反问这类普通文字照原样存")

import tempfile  # noqa: E402
import time  # noqa: E402
from log import ConversationLog, conversation_record  # noqa: E402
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
    time.sleep(1.1)  # File name precise to the second / 文件名精确到秒
    p2 = log.add("新话题", "好", "好")
    assert p2 != p1
    print("  ✓ new 之后写进新的文件")

print("\n=== 6. 对话总结报告 ===")
import report  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    log = ConversationLog(Path(d) / "logs")
    log.add("英伟达怎么了？", full, "显示")
    log.add("出错的一题", None, "⛔")
    log.add("那利润呢？", "请问是哪一家公司？", "请问是哪一家公司？")
    second = dict(full, data=[full["data"][0],  # Duplicate data appears only once in the report / 重复的数据，报告里只出现一次
                              {"item": "NVDA 收盘", "value": "165.05", "date": "2026-11-23",
                               "source": "Twelve Data", "url": ""}])
    log.add("那 23 号呢？", second, "显示")

    # 6a. Model gives takeaways normally / 6a. 模型正常给重点
    report.call_model = lambda *a, **k: final_reply(json.dumps(
        {"title": "英伟达 11 月", "points": ["11/20 收 125.53"]}, ensure_ascii=False))
    out = report.make_report(log.path, Path(d) / "reports")
    md = out.read_text(encoding="utf-8")
    assert out.name.endswith("_总结.md")
    assert md.startswith("# 英伟达 11 月") and "- 11/20 收 125.53" in md
    print("  ✓ 模型写的重点放进报告")
    assert "共 3 题" in md and "出错的一题" not in md
    print("  ✓ 出错的那题不放进报告")
    assert md.count("| NVDA 收盘 | 125.53 |") == 1 and "| 165.05 |" in md
    print("  ✓ 数据表由程序整理，重复的只出现一次")
    assert md.count("https://example.com/very/long/url") == 1
    assert "只跟当题有关的限制" in md and "没核实的推论" not in md
    print("  ✓ 连结、限制都在；explanation 不进报告")

    # 6b. Model broken -> use each question's conclusion as takeaways; the report is still generated / 6b. 模型坏掉 → 用每题的结论当重点，报告照样生成
    def broken(*a, **k):
        raise RuntimeError("502")
    report.call_model = broken
    md = report.make_report(log.path, Path(d) / "reports").read_text(encoding="utf-8")
    assert "## 重点（各题结论）" in md and "- 英伟达本月下跌" in md
    print("  ✓ 模型失败时改用各题结论，报告照样生成")

    # 6c. Only failed questions -> nothing generated / 6c. 只有出错的题 → 不生成
    empty = ConversationLog(Path(d) / "logs2")
    empty.add("出错", None, "⛔")
    assert report.make_report(empty.path, Path(d) / "reports") is None
    print("  ✓ 没有成功的问答就不生成报告")

    # 6d. Greetings, thanks and agent clarifications -> don't count as questions / 6d. 打招呼、道谢、agent 反问 → 不算一题
    chat = ConversationLog(Path(d) / "logs3")
    chat.add("你好！", {"answer": "你好，我是金融研究助手", "data": [], "explanation": [], "limitations": []}, "显示")
    chat.add("那利润呢？", "需要更多信息：请问是哪一家公司？", "显示")
    chat.add("What was the profit?", "Need more information: Which company?", "Displayed")
    chat.add("苹果的", full, "显示")
    chat.add("谢谢~", "不客气", "显示")
    kept = [r["question"] for r in report.load_log(chat.path)]
    assert kept == ["苹果的"], kept
    print("  ✓ 打招呼、道谢、agent 反问都跳过，只留正题")
    assert not report.is_small_talk("你好，OPR 多少？")
    print("  ✓ 打招呼后面接着问问题的，照样算一题")
    only_hi = ConversationLog(Path(d) / "logs4")
    only_hi.add("hi", "你好", "你好")
    assert report.make_report(only_hi.path, Path(d) / "reports") is None
    print("  ✓ 只打了招呼就不生成报告")

print("\n=== 7. 网页简报 ===")
import slides  # noqa: E402

data7 = [{"item": "NVDA 收盘", "value": "125.53 美元", "date": "2026-11-20", "source": "Twelve Data", "url": ""}]
plan = slides.check_plan({
    "title": "英伟达", "points": ["重点"],
    "highlights": [{"label": "最低收盘", "value": "125.53"},       # in the data -> keep / 数据里有 → 留
                   {"label": "编的数字", "value": "999.99"}],     # not in the data -> drop / 数据里没有 → 拿掉
    "chart": {"ticker": "NVDA", "start_date": "2026-11-02", "end_date": "2026-11-25"},
    "events": [{"date": "2026-11-20", "label": "大跌"},           # appeared -> keep / 出现过 → 留
               {"date": "2026-01-01", "label": "编的事件"}],      # never appeared -> drop / 没出现过 → 拿掉
}, data7)
assert [h["value"] for h in plan["highlights"]] == ["125.53"], plan
print("  ✓ 数字卡：数据里找不到的数字会被拿掉")
assert [e["label"] for e in plan["events"]] == ["大跌"], plan
print("  ✓ 事件：没出现过的日期会被拿掉")
assert plan["chart"]["ticker"] == "NVDA"
bad = slides.check_plan({"title": "x", "points": ["y"],
                         "chart": {"ticker": "NVDA", "start_date": "2026/11/02", "end_date": "2026-11-25"}}, data7)
assert bad["chart"] is None
print("  ✓ 图表参数用 4a 的 validate_args 检查，日期格式错就不画")

fake_prices = {"ticker": "NVDA", "currency": "USD", "prices": [
    {"date": "2026-11-18", "close": 150.96}, {"date": "2026-11-19", "close": 145.98},
    {"date": "2026-11-20", "close": 125.53}, {"date": "2026-11-23", "close": 165.05}],
    "summary": {"start_date": "2026-11-18", "start_close": 150.96, "end_date": "2026-11-23",
                "end_close": 165.05, "change_pct": 9.33}}
svg = slides.chart_svg(fake_prices, [{"date": "2026-11-20", "label": "大跌"}])
assert "-14.0%" in svg and "+31.5%" in svg and "大跌" in svg
print("  ✓ 图表自动标出单日涨跌超过 10% 的日子")

with tempfile.TemporaryDirectory() as d:
    log = ConversationLog(Path(d) / "logs")
    log.add("<script>alert(1)</script>", dict(full, data=data7), "显示")
    slides.call_model = lambda *a, **k: final_reply(json.dumps({
        "title": "英伟达", "points": ["11/20 收 125.53"],
        "highlights": [{"label": "最低收盘", "value": "125.53"}],
        "chart": {"ticker": "NVDA", "start_date": "2026-11-18", "end_date": "2026-11-23"},
        "events": []}, ensure_ascii=False))
    slides.get_stock_price = lambda *a, **k: fake_prices  # No network / 不上网
    out = slides.make_slides(log.path, Path(d) / "reports")
    page = out.read_text(encoding="utf-8")
    assert out.name.endswith("_简报.html")
    assert 'data-to="125.53"' in page and "<polyline" in page
    print("  ✓ 生成 HTML：数字卡会跳动、有股价图")
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
    print("  ✓ 问题里的 HTML 会被转义，不会被当成代码执行")

    slides.call_model = broken
    page = slides.make_slides(log.path, Path(d) / "reports").read_text(encoding="utf-8")
    assert "英伟达本月下跌" in page and "<polyline" not in page
    print("  ✓ 模型失败时改用各题结论，不放图表，简报照样生成")

print("\n=== 8. #8：数据放 data，explanation 只放推论 ===")
from answer import check_answer  # noqa: E402

base = {"reply": "英伟达 11/20 跌了 -14.01%，收在 125.53 美元。", "answer": "英伟达 11/20 大跌", "limitations": [],
        "data": [{"item": "NVDA 收盘", "value": "125.53 美元", "date": "2026-11-20", "source": "Twelve Data", "url": ""},
                 {"item": "NVDA 单日跌幅", "value": "-14.01%", "date": "2026-11-20", "source": "由收盘价计算", "url": ""}]}

ok = dict(base, explanation=["11/20 收 125.53 美元、跌 -14.01%，可能和大盘同日下跌有关"])
assert check_answer(ok) == [], check_answer(ok)
print("  ✓ explanation 引用 data 里有的数字：合格")

ok2 = dict(base, explanation=["2026 年 11 月有 3 份 8-K，成交量放大可能代表消息冲击"])
assert check_answer(ok2) == [], check_answer(ok2)
print("  ✓ 年份、件数这种整数不检查")

ok3 = dict(base, explanation=["数字在附件 99.1 和 Item 2.02 里，需要读附件才能确认"])
assert check_answer(ok3) == [], check_answer(ok3)
print("  ✓ 附件 99.1、Item 2.02 这种编号不当成数据")

bad = dict(base, explanation=["11/12 开盘跳空低开 13.1%，盘中最低 148.80"])
errs = check_answer(bad)
assert len(errs) == 1 and "13.1%" in errs[0] and "148.80" in errs[0], errs
print("  ✓ explanation 出现 data 没有的数字 → 退回，并列出是哪几个数字")

long_v = dict(base, explanation=[], data=base["data"] + [{
    "item": "8-K Item 5.02", "value": "董事会接受黄仁勋辞去总裁、CEO 及董事职务，即时生效；任命 CFO 为临时 CEO，并任命新董事长",
    "date": "2026-11-11", "source": "SEC", "url": ""}])
errs = check_answer(long_v)
assert len(errs) == 1 and "data[2].value 太长" in errs[0], errs
print("  ✓ data.value 超过 40 字 → 退回")

from answer import repair_answer  # noqa: E402

rounded = dict(base, explanation=["收盘约 125.5 美元，跌幅 14.0%"])
assert check_answer(rounded) == [], check_answer(rounded)
zeros = dict(base, data=base["data"] + [{"item": "利率", "value": "5.5%", "date": "2024-03-01", "source": "FRED", "url": ""}],
             explanation=["利率 5.50% 维持高位"])
assert check_answer(zeros) == [], check_answer(zeros)
print("  ✓ 四舍五入（125.5 ≈ 125.53）、多一个 0（5.50% = 5.5%）、正负号（14.0% ≈ -14.01%）都算同一个数字")

fixable = dict(base, data=[dict(r) for r in base["data"]], explanation=["跌 -14.01% 和大盘同步", "盘中最低 148.80"])
del fixable["data"][0]["url"]
notes = repair_answer(fixable)
assert fixable["data"][0]["url"] == "" and fixable["explanation"] == ["跌 -14.01% 和大盘同步"], fixable
assert len(notes) == 2 and check_answer(fixable) == [], (notes, check_answer(fixable))
print("  ✓ repair_answer：补上空的 url、只删掉含 data 没有数字的那一句，修完就合格，不用重写")

print("\n=== 8b. 聊天版回答（reply） ===")
from answer import render_answer, unsupported_numbers, unsupported_reply_numbers  # noqa: E402

no_reply = {k: v for k, v in base.items() if k != "reply"}
no_reply["explanation"] = []
assert "缺少栏位 reply" in check_answer(no_reply)
notes = repair_answer(no_reply)
assert no_reply["reply"] == no_reply["answer"] and check_answer(no_reply) == [], (notes, check_answer(no_reply))
print("  ✓ 没有 reply：检查会抓到；repair 用 answer 代替，不用重写")

too_long = dict(base, explanation=[], reply="跌了 -14.01%。" + "这是很长的讨论。" * 30)
assert any("reply 太长" in e for e in check_answer(too_long)), check_answer(too_long)
print("  ✓ reply 超过 200 字 → 检查会抓到")

s1, s2, s3 = "跌了 -14.01%，收在 125.53 美元。", "主要是市场情绪转弱，" + "大家担心估值" * 12 + "。", "这一句很长" * 20 + "！"
trim = dict(base, explanation=[], reply=s1 + s2 + s3)
notes = repair_answer(trim)
assert trim["reply"] == s1 + s2 and len(trim["reply"]) <= 200 and check_answer(trim) == [], (len(trim["reply"]), notes)
print("  ✓ reply 太长：repair 从最后一句开始整句删，删到 200 字以内，不用重写")

one = dict(base, explanation=[], reply="跌了 -14.01%" + "，还有很多话" * 40 + "。")
repair_answer(one)
assert one["reply"].startswith("跌了") and any("reply 太长" in e for e in check_answer(one))
print("  ✓ 只有一句而且太长：不硬切句子，留给模型重写")

semi = dict(base, explanation=[], reply="跌了 -14.01%；" + "后面还有很长的分析" * 25 + "。")
repair_answer(semi)
assert semi["reply"] == "跌了 -14.01%。", semi["reply"]
print("  ✓ 删在分号后面：改成句号收尾，读起来不像没讲完")

opr = {"answer": "OPR 下调至 2.75%", "explanation": [], "limitations": [],
       "data": [{"item": "OPR", "value": "2.75%", "date": "2025-07-09", "source": "BNM", "url": ""},
                {"item": "调整前 OPR", "value": "3.00%", "date": "2025-05-08", "source": "BNM", "url": ""},
                {"item": "调整幅度", "value": "-0.25 个百分点", "date": "2025-07-09", "source": "由 BNM 计算", "url": ""},
                {"item": "苹果 FY2024 营收", "value": "3,910.35 亿美元", "date": "FY2024", "source": "SEC", "url": ""}]}
good = dict(opr, reply="7 月降了 25 个基点，从 3% 降到 2.75%。苹果营收大约 3910 亿美元。2023 年以来第一次动，开了 6 次会。")
assert check_answer(good) == [], check_answer(good)
print("  ✓ 25 个基点 = 0.25 个百分点、3% = 3.00%、3910 亿 ≈ 3,910.35 亿；年份和次数不检查")

mixed = dict(opr, reply="现在是 2.75%。之前是 3.25%！其实降息对房贷有利。")
errs = check_answer(mixed)
assert len(errs) == 1 and "3.25%" in errs[0], errs
notes = repair_answer(mixed)
assert mixed["reply"] == "现在是 2.75%。其实降息对房贷有利。" and check_answer(mixed) == [], (mixed["reply"], notes)
print("  ✓ reply 里 data 没有的数字：检查会抓到；repair 只删那一句")

all_bad = dict(opr, reply="之前是 3.25%，再之前 3.5%。")
repair_answer(all_bad)
assert all_bad["reply"] == all_bad["answer"] and check_answer(all_bad) == [], all_bad["reply"]
print("  ✓ reply 每句都不合格、删完是空的 → 用 answer 代替")

chat_only = {"reply": "你好！想查利率、汇率或财报都可以问我。", "answer": "打招呼", "data": [],
             "explanation": [], "limitations": []}
assert check_answer(chat_only) == [] and repair_answer(chat_only) == []
print("  ✓ 打招呼：data 是空的也合格")

english_detail = render_answer(dict(
    english_answer,
    data=[{"item": "Policy rate", "value": "2.75%", "date": "July", "source": "BNM", "url": ""}],
    explanation=["This is a policy rate."],
    limitations=["Only the latest release is shown."],
), lang="en")
assert "- Policy rate: 2.75% (July, BNM)" in english_detail
assert "💬 Model commentary" in english_detail and "⚠ Data limitations" in english_detail
shown = render_answer(dict(good))
assert shown.startswith("7 月降了 25 个基点") and "答案：OPR 下调至 2.75%" in shown, shown
same = render_answer(dict(opr, reply="OPR 下调至 2.75%"))
assert same.startswith("答案："), same
print("  ✓ detail 最上面先显示 reply；reply 和 answer 一样时不重复")

unit_data = {"answer": "微软营收", "explanation": [], "limitations": [],
             "data": [{"item": "微软 FY2024 营收按买入价换算", "value": "10,170.11 亿令吉", "date": "2026-12-18", "source": "由 BNM 计算", "url": ""},
                      {"item": "苹果营收", "value": "3,910.35 亿美元", "date": "FY2024", "source": "SEC", "url": ""}]}
for text, ok in [("约 1.02 万亿令吉。", True), ("约 1.02 兆令吉。", True), ("苹果营收 391.04 billion 美元。", True),
                 ("苹果营收 3910 亿美元。", True), ("约 1.5 万亿令吉。", False), ("苹果营收 450 亿美元。", False)]:
    r = dict(unit_data, reply=text)
    assert (unsupported_reply_numbers(r) == []) is ok, (text, unsupported_reply_numbers(r))
print("  ✓ 单位换算：1.02 万亿 = 1.02 兆 = 10,170.11 亿；391.04 billion ≈ 3,910.35 亿；1.5 万亿、450 亿 照样抓出来")
ex = dict(unit_data, reply="约 1.02 万亿令吉。", explanation=["折算后约 1.02 万亿令吉", "卖出价算是 10,231.39 亿令吉"])
assert list(unsupported_numbers(ex)) == [1], unsupported_numbers(ex)
print("  ✓ explanation 也一样：换算后一样的数字通过，data 里真的没有的照样删")

from main import short_text  # noqa: E402
assert short_text(shown, good) == good["reply"]
assert short_text("x", {"answer": "旧答案"}) == "旧答案"
assert short_text("需要更多信息：哪个国家？", "需要更多信息：哪个国家？") == "需要更多信息：哪个国家？"
print("  ✓ 屏幕只显示 reply；没有 reply 时显示 answer；反问照原样")

import builtins  # noqa: E402
import main as main_mod  # noqa: E402

mems = []


class KeepMemory(ShortMemory):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        mems.append(self)


with tempfile.TemporaryDirectory() as directory:
    paused_dir = Path(directory) / "paused"
    paused = ConversationLog(paused_dir, enabled=False)
    assert paused.add("问题", "答案", "显示") is None
    paused.new_file()
    assert paused.path is None and not paused_dir.exists()


def paused_log(*, enabled):
    assert enabled is False
    return ConversationLog(enabled=enabled)


typed = iter(["苹果营收多少？", "summary", "new", "exit"])
saved = (main_mod.ShortMemory, main_mod.ConversationLog, main_mod.ask, main_mod.require_model_config, builtins.input, sys.argv)
main_mod.ShortMemory, main_mod.ConversationLog = KeepMemory, paused_log
main_mod.require_model_config = lambda: None
builtins.input = lambda prompt="": next(typed)
sys.argv = ["main.py", "--verbose"]


def fake_ask(q, memory=None, verbose=False):
    memory.pinned, memory.summary = "以后都用令吉", "问题：苹果员工？"
    return "答", {"answer": "3,910.35 亿美元", "data": []}, []


main_mod.ask = fake_ask
with contextlib.redirect_stdout(io.StringIO()) as out:
    main_mod.main()
(main_mod.ShortMemory, main_mod.ConversationLog, main_mod.ask, main_mod.require_model_config, builtins.input, sys.argv) = saved
m = mems[0]
assert m.pinned == "" and m.summary == "" and m.turns == [], (m.pinned, m.summary, m.turns)
assert "包括重点和偏好" in out.getvalue()
assert "记录：已暂停" in out.getvalue()
assert "对话记录已暂停，无法从当前聊天生成总结或简报。" in out.getvalue()
print("  ✓ 输入 new：固定区、重点区、最近对话全部清空")

print("\n=== 9. 入口程序 ===")
import py_compile  # noqa: E402
for f in ["main.py", "report.py", "slides.py", "ppt.py"]:
    py_compile.compile(str(Path(__file__).resolve().parent.parent / "src" / f), doraise=True)
print("  ✓ main.py、report.py、slides.py、ppt.py 都能编译（没有语法错误）")

print("\n=== 10. PPT 版 ===")
import ppt  # noqa: E402
from lxml import etree  # noqa: E402
from pptx import Presentation  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    log = ConversationLog(Path(d) / "logs")
    log.add("英伟达怎么了？", dict(full, data=data7), "显示")
    # No model, no network: skeleton and prices are both fake / 不调用模型、不上网：骨架和股价都用假的
    ppt.make_plan = lambda records, data, lang="zh": ({
        "title": "英伟达", "points": ["11/20 收 125.53"],
        "highlights": [{"label": "最低收盘", "value": "125.53"}],
        "chart": {"ticker": "NVDA", "start_date": "2026-11-18", "end_date": "2026-11-23"},
        "events": [{"date": "2026-11-20", "label": "大跌"}]}, True)
    ppt.fetch_prices = lambda chart: fake_prices
    out = ppt.make_ppt(log.path, Path(d) / "reports")
    assert out.name.endswith("_简报.pptx")
    deck = Presentation(out)
    # cover, number cards, highlights, timeline, price chart, question 1, data, notes / 封面、数字卡、重点、时间轴、股价图、第 1 题、数据、备注
    assert len(deck.slides) == 8, len(deck.slides)
    print("  ✓ 生成 .pptx，页数正确（8 页）")

    texts = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
    assert "125.53" in texts and "英伟达怎么了？" in texts and "大跌" in texts
    print("  ✓ 标题、数字卡、问题、事件都在投影片里")

    charts = [sh for sl in deck.slides for sh in sl.shapes if sh.has_chart]
    assert len(charts) == 1
    assert list(charts[0].chart.plots[0].series[0].values) == [150.96, 145.98, 125.53, 165.05]
    print("  ✓ 股价图是 PPT 原生图表，数字和工具给的一样")

    assert all("p159:morph" in etree.tostring(sl._element, encoding="unicode") for sl in deck.slides)
    names = [sh.name for sh in deck.slides[1].shapes]
    assert "!!circle0" in names and "!!title" in names
    print("  ✓ 每页都有 Morph 切换；圆圈和标题用固定名字，翻页时会滑动")

    log2 = ConversationLog(Path(d) / "logs2")
    log2.add("出错", None, "⛔")
    assert ppt.make_ppt(log2.path, Path(d) / "reports") is None
    print("  ✓ 没有成功的问答就不生成")


# Export the same in-memory records to all three formats without creating a log file.
# 用同一组内存问答导出三种格式，过程不生成日志文件。
from unittest.mock import patch  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    output_dir = Path(d) / "exports"
    question = "英伟达近期表现如何？"
    skipped = [
        conversation_record("你好", full, "你好"),
        conversation_record("你指哪一只？", "Need more information: Which stock?", "Clarification"),
        conversation_record("失败的问题", None, "失败"),
    ]
    records = skipped + [conversation_record(question, dict(full, data=data7), "显示")]
    exporters = (
        (report.make_report_from_records, output_dir / "report.md"),
        (slides.make_slides_from_records, output_dir / "slides.html"),
        (ppt.make_ppt_from_records, output_dir / "deck.pptx"),
    )
    for export, path in exporters:
        assert export([], path) is None and export(skipped, path) is None
    assert not output_dir.exists()

    with (
        patch.object(report, "make_points", return_value=({"title": "英伟达", "points": ["近期表现"]}, False)),
        patch.object(slides, "make_plan", side_effect=ppt.make_plan),
        patch.object(slides, "fetch_prices", side_effect=ppt.fetch_prices),
    ):
        for export, path in exporters:
            assert export(records, path) == path and path.is_file()

    markdown = (output_dir / "report.md").read_text(encoding="utf-8")
    html = (output_dir / "slides.html").read_text(encoding="utf-8")
    deck = Presentation(output_dir / "deck.pptx")
    deck_text = " ".join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
    for content in (markdown, html, deck_text):
        assert question in content and "失败的问题" not in content and "Which stock?" not in content
    assert sorted(path.name for path in Path(d).rglob("*") if path.is_file()) == ["deck.pptx", "report.md", "slides.html"]
    print("  ✓ 内存问答可生成 Markdown、HTML 和 PPT，无可用问答时不生成文件")

# ========== 11. Tool output caps / 工具输出上限 ==========
print("\n=== 11. 工具输出上限 ===")
from datetime import date as _date, timedelta as _td  # noqa: E402
from tools import stocks, fred  # noqa: E402
from tools.downsample import downsample  # noqa: E402

# Build ten years of daily data (weekdays only), offline / 造十年的每日数据（只算平日），不上网
_days = []
_d = _date(2015, 11, 2)
while _d <= _date(2026, 11, 26):
    if _d.weekday() < 5:
        _days.append(_d.isoformat())
    _d += _td(days=1)
assert len(_days) > 2800

# 11a. downsample itself / 11a. downsample 本身
rows = [{"date": d, "v": i} for i, d in enumerate(_days)]
small, freq = downsample(rows[:100])
assert freq is None and len(small) == 100
print("  ✓ 150 笔以内不降频")
monthly, freq = downsample(rows)
assert freq == "每月" and len(monthly) <= 150
assert monthly[-1] == rows[-1]  # Each period keeps its last row, so the last point is the latest value / 每期取最后一笔，最后一个点就是最新值
print(f"  ✓ 十年每日 {len(rows)} 笔 → {freq} {len(monthly)} 笔，最新值保留")
weekly, freq = downsample(rows[:400])
assert freq == "每周" and len(weekly) <= 150
print("  ✓ 一年多的数据选最细的可用频率（每周）")

# 11b. get_stock_price: ten years daily -> monthly, summary still from daily data / 11b. get_stock_price：十年每日 → 每月，summary 仍用每日数据
_spike = _days[1000]  # Put a peak on one day and check downsampling doesn't lose it / 在某一天放一个最高价，降频后看有没有漏掉


def _fake_td(params):
    values = [{"datetime": d, "open": "10", "high": ("999" if d == _spike else "11"),
               "low": "9", "close": "10.5", "volume": "100"} for d in _days]
    return {"values": values, "meta": {"exchange": "TEST", "currency": "USD"}}


stocks.td_get = _fake_td
r = stocks.get_stock_price("XAU/USD", start_date="2015-11-01", end_date="2026-11-26")
assert r["prices_frequency"] == "每月" and len(r["prices"]) <= 150
assert r["summary"]["trading_days"] == len(_days)
assert r["summary"]["period_high"] == 999 and r["summary"]["period_high_date"] == _spike
spike_month = [p for p in r["prices"] if p["date"][:7] == _spike[:7]][0]
assert spike_month["high"] == 999  # When merging into monthly candles, the high is the month's extreme / 合并成月线时，最高价取整月极值
assert "降频" in r["notes"][0]
size = len(json.dumps(r, ensure_ascii=False))
assert size < 20000, size
print(f"  ✓ 股价十年 → 月线 {len(r['prices'])} 根，{size:,} 字；summary 和月线都没漏掉最高价")


# 11c. get_fred_series: ten years daily -> monthly, with summary / 11c. get_fred_series：十年每日 → 每月，附 summary
def _fake_fred(path, params):
    if path == "/series":
        return {"seriess": [{"id": "DGS10", "title": "10Y", "frequency": "Daily",
                             "seasonal_adjustment": "NSA", "units": "Percent"}]}
    obs = [{"date": d, "value": ("9.99" if d == _spike else "4.0")} for d in _days]
    obs[5]["value"] = "."  # Missing values must be dropped / 缺值要被丢掉
    return {"observations": obs}


fred.fred_get = _fake_fred
r = fred.get_fred_series("DGS10", start_date="2015-11-01", end_date="2026-11-26")
assert len(r["observations"]) <= 150 and "降频" in r["note"]
assert r["summary"]["high"] == {"date": _spike, "value": 9.99}
assert r["summary"]["count"] == len(_days) - 1
size = len(json.dumps(r, ensure_ascii=False))
assert size < 20000, size
print(f"  ✓ FRED 十年每日 → {len(r['observations'])} 笔，{size:,} 字；summary 有期间最高")
r = fred.get_fred_series("DGS10")
assert len(r["observations"]) == 12 and "summary" not in r
print("  ✓ 没给日期时照旧回传最新 12 笔")

# 11d. Last safeguard: any tool result over the cap is truncated / 11d. 最后一道保险：任何工具结果超过上限都会被截断
huge = {"rows": ["x" * 100] * 1000}  # about 100k characters / 约 10 万字
msg = agent.tool_message({"id": "t", "function": {"name": "fake"}}, huge)
body = json.loads(msg["content"])
assert body["truncated"] is True and body["original_chars"] > 100000
assert len(msg["content"]) < agent.MAX_TOOL_RESULT_CHARS + 1000
print(f"  ✓ 10 万字的结果被截断，附说明，最后只送 {len(msg['content']):,} 字")
normal = agent.tool_message({"id": "t", "function": {"name": "fake"}}, {"a": 1})
assert json.loads(normal["content"]) == {"a": 1}
print("  ✓ 正常大小的结果原样送出")

# 11e. read_filing's largest page must not hit the global cap (hitting it would also cut next_offset)
# 11e. read_filing 最大页不能撞到全局上限（撞到会连 next_offset 一起被剪掉）
from tools import sec_reader  # noqa: E402

assert sec_reader.MAX_PAGE_CHARS < agent.MAX_TOOL_RESULT_CHARS
schema_max = sec_reader.TOOLS[0]["function"]["parameters"]["properties"]["max_chars"]["maximum"]
assert schema_max == sec_reader.MAX_PAGE_CHARS
# Build a document with lots of newlines: a one-cell-per-line table, where escaping inflates the size most / 造一份"换行特别多"的文件：一格一行的表格，转义后字数膨胀最明显
_rows = "".join(f'<tr><td>"Item {i}"</td><td>{i * 1.5}</td></tr>' for i in range(20000))
sec_reader.fetch_text = lambda url: f"<html><body><table>{_rows}</table></body></html>"
_url = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
page = sec_reader.read_filing(_url, max_chars=sec_reader.MAX_PAGE_CHARS)
msg = agent.tool_message({"id": "t", "function": {"name": "read_filing"}}, page)
body = json.loads(msg["content"])
assert "truncated" not in body, "最大页被全局上限剪掉了"
assert body["has_more"] is True and body["next_offset"] == sec_reader.MAX_PAGE_CHARS
print(f"  ✓ read_filing 最大页（换行很多的文件）包装后 {len(msg['content']):,} 字，没被剪，书签还在")
try:
    sec_reader.read_filing(_url, max_chars=sec_reader.MAX_PAGE_CHARS + 1)
    raise AssertionError("超过一页上限应该报错")
except ValueError:
    pass
print("  ✓ 直接调用时要求超过一页上限会报错")


# ========== 12. Keys don't leak / key 不外泄 ==========
print("\n=== 12. key 不外泄 ===")
import contextlib  # noqa: E402
import importlib  # noqa: E402
import io  # noqa: E402

import redact  # noqa: E402
import tools.fred  # noqa: E402
import tools.stocks  # noqa: E402

# Part 11 replaced fred_get / td_get with fakes; reload the real versions here / 第 11 部分把 fred_get / td_get 换成了假的，这里重新载入真的版本
real_fred = importlib.reload(tools.fred)
real_stocks = importlib.reload(tools.stocks)

# 12a. Layer 1: trigger a real network error (an .invalid domain never resolves, so no network is needed)
# 12a. 第 1 层：真的触发网络错误（.invalid 网域一定连不上，不用上网也能测）
FAKE_KEY = "TESTKEY_should_never_leak_123"
real_fred.FRED_API_KEY = FAKE_KEY
real_fred.FRED_BASE = "https://api.stlouisfed.invalid/fred"
try:
    real_fred.fred_get("/series", {"series_id": "DGS10"})
    raise AssertionError("应该连不上")
except RuntimeError as e:
    assert FAKE_KEY not in str(e) and "连不上 FRED" in str(e), str(e)
    assert e.__cause__ is None and e.__suppress_context__  # The original error with the URL is not chained along / 原本带网址的错误不会被附带出去
print("  ✓ FRED 连不上时，错误信息不带 key")

real_stocks.TWELVE_DATA_API_KEY = FAKE_KEY
real_stocks.TD_URL = "https://api.twelvedata.invalid/time_series"
try:
    real_stocks.td_get({"symbol": "AAPL"})
    raise AssertionError("应该连不上")
except RuntimeError as e:
    assert FAKE_KEY not in str(e) and "连不上 Twelve Data" in str(e), str(e)
print("  ✓ Twelve Data 连不上时，错误信息不带 key")

# 12b. Layer 2: even if a tool puts the key in its error, it is redacted before reaching the model or the screen
# 12b. 第 2 层：就算某个工具把 key 写进错误信息，交给模型和印出来之前也会被遮掉
LEAK = "LEAKKEY_from_some_future_tool_999"
redact.SECRETS.append(LEAK)


def _leaky_tool():
    raise RuntimeError(f"Max retries exceeded with url: /api?apikey={LEAK}")


agent.TOOL_FUNCTIONS["get_opr"] = _leaky_tool
out = io.StringIO()
with contextlib.redirect_stdout(out):
    msg, error = agent.run_tool({"id": "t", "function": {"name": "get_opr", "arguments": "{}"}})
assert LEAK not in msg["content"] and "***" in msg["content"]
assert LEAK not in error
assert LEAK not in out.getvalue()
print("  ✓ 工具错误里的 key：交给模型、返回、印到终端都已遮掉")

msg = agent.tool_message({"id": "t", "function": {"name": "x"}}, {"note": f"key={LEAK}"})
assert LEAK not in msg["content"]
print("  ✓ 正常结果里如果出现 key 也会被遮掉")
redact.SECRETS.remove(LEAK)


# ========== 13. Older SEC filings / SEC 旧文件 ==========
print("\n=== 13. SEC 旧文件 ===")
from tools import sec as sec_mod  # noqa: E402


def _block(rows):
    """rows: [(form, filing_date), ...] newest to oldest -> SEC's column-wise format"""  # rows: [(form, filing_date), ...] 由新到旧 → SEC 的「一栏一栏」格式
    return {
        "form": [r[0] for r in rows],
        "filingDate": [r[1] for r in rows],
        "reportDate": [r[1] for r in rows],
        "accessionNumber": [f"0000320193-{i:02d}-000001" for i in range(len(rows))],
        "primaryDocument": ["doc.htm"] * len(rows),
        "items": [""] * len(rows),
    }


# recent: one 10-K per year 2016-2025 with many Form 4s in between; oldest is 2015-10-07 / recent：2016-2025 每年一份 10-K，中间夹很多 Form 4；最旧到 2015-10-07
_recent = []
for y in range(2025, 2015, -1):
    _recent += [("4", f"{y}-12-01"), ("10-K", f"{y}-11-01"), ("4", f"{y}-06-01")]
_recent += [("10-K", "2015-10-28"), ("4", "2015-10-07")]  # Apple's real 2015 10-K is also in recent / 真实的苹果 2015 年报也在 recent 里
# Older file: before 2015, one 10-K per year, back to 1994 / 旧文件：2015 年以前，每年一份 10-K，到 1994
_older = [("10-K", f"{y}-11-01") for y in range(2014, 1993, -1)] + [("4", "1994-01-26")]

_requested = []


def _fake_sec(url):
    _requested.append(url)
    if url.endswith("CIK0000320193.json"):
        return {"name": "Apple Inc.", "tickers": ["AAPL"], "fiscalYearEnd": "0926", "filings": {
            "recent": _block(_recent),
            "files": [{"name": "CIK0000320193-submissions-001.json",
                       "filingFrom": "1994-01-26", "filingTo": "2015-10-05"}],
        }}
    if url.endswith("submissions-001.json"):
        return _block(_older)
    raise AssertionError(f"不该请求 {url}")


sec_mod.sec_get = _fake_sec

# 13a. Recent filings: read only recent, never the older files / 13a. 最近的文件：只读 recent，不碰旧文件
_requested.clear()
r = sec_mod.get_company_filings("320193", form_types=["10-K"], limit=3)
assert [f["filing_date"][:4] for f in r["filings"]] == ["2025", "2024", "2023"]
assert len(_requested) == 1, _requested
assert r["coverage"]["more_available"] is True and "note" in r["coverage"]
print("  ✓ 查最近的文件只发 1 次请求；还有更多时会明说")

# 13b. Old period: older files are read automatically; 2010-2015 should have 6 / 13b. 旧期间：自动去翻旧文件，2010-2015 应该有 6 份
_requested.clear()
r = sec_mod.get_company_filings("320193", form_types=["10-K"], limit=20,
                                start_date="2010-01-01", end_date="2015-12-31")
years = [f["filing_date"][:4] for f in r["filings"]]
assert years == ["2015", "2014", "2013", "2012", "2011", "2010"], years
assert len(_requested) == 2
assert r["coverage"]["more_available"] is False
print(f"  ✓ 2010-2015 年 10-K：找到 {len(years)} 份（recent 1 份 + 旧文件 5 份），由新到旧")

# 13c. Period entirely within recent: older files untouched / 13c. 期间整个在 recent 范围内：不碰旧文件
_requested.clear()
r = sec_mod.get_company_filings("320193", form_types=["10-K"], start_date="2020-01-01")
assert len(r["filings"]) == 6 and len(_requested) == 1
print("  ✓ 期间都在 recent 里时，不会多下载旧文件")

# 13d. Earlier than EDGAR: say so truthfully / 13d. 比 EDGAR 还早：照实说明
r = sec_mod.get_company_filings("320193", form_types=["10-K"], start_date="1985-01-01", end_date="1993-12-31")
assert r["filings"] == []
assert r["coverage"]["edgar_history_starts"] == "1994-01-26" and "1994-01-26" in r["coverage"]["note"]
print("  ✓ 查 EDGAR 以前的年份：没有文件，并说明资料从 1994 年开始")


# ========== 14. Financials: merge renamed tags / 财务数字：合并换过名字的科目 ==========
print("\n=== 14. 财务数字合并科目 ===")


def _fy(y):
    """Apple-style fiscal year: early October of the previous year to late September"""  # 苹果式财年：上一年 10 月初到当年 9 月底
    return f"{y - 1}-10-01", f"{y}-09-28"


_NEW, _OLD = "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"
_fake_facts = {
    # New name: FY2018-FY2026; old name: FY2008-FY2018 (FY2018 in both, same figure) / 新名称：FY2018-FY2026；旧名称：FY2008-FY2018（FY2018 两边都有、数字一样）
    _NEW: [{"start": _fy(y)[0], "end": _fy(y)[1], "val": y * 1000, "form": "10-K", "filed": f"{y}-11-01"}
           for y in range(2018, 2027)],
    _OLD: [{"start": _fy(y)[0], "end": _fy(y)[1], "val": y * 1000, "form": "10-K", "filed": f"{y}-11-01"}
           for y in range(2008, 2019)],
    # Assets: the same date's balance appears in the 10-K and in the next 10-Q (filed later) / 资产：同一天的余额在年报和下一季的季报里都会出现（季报比较晚提交）
    "Assets": [f for y in range(2020, 2023) for f in (
        {"end": f"{y}-09-28", "val": y, "form": "10-K", "filed": f"{y}-11-01"},
        {"end": f"{y}-09-28", "val": y, "form": "10-Q", "filed": f"{y + 1}-02-01"},
    )],
}
sec_mod.fetch_tag = lambda cik, tag, unit: ("Apple Inc.", _fake_facts.get(tag, []))

r = sec_mod.get_company_financials("320193", "revenue", limit=20)
ends = [v["period_end"][:4] for v in r["values"]]
assert ends == [str(y) for y in range(2026, 2007, -1)], ends
assert r["values"][0]["xbrl_tag"] == _NEW and r["values"][-1]["xbrl_tag"] == _OLD
assert [v for v in r["values"] if v["period_end"].startswith("2018")][0]["xbrl_tag"] == _NEW  # Duplicate periods use the new name / 重复期间用新名称
assert r["xbrl_tags"] == [_NEW, _OLD] and "tags_note" in r
print(f"  ✓ 营收合并两个科目名称：{len(ends)} 年（FY2008-FY2026），重复的 FY2018 用新名称")

r = sec_mod.get_company_financials("320193", "revenue", limit=5)
assert len(r["values"]) == 5 and r["coverage"]["more_available"] is True
assert r["coverage"]["earliest_available"].startswith("2008") and "2008" in r["coverage"]["note"]
print("  ✓ 只列 5 年时，会说明共有 19 期、最早到 2008 年")

r = sec_mod.get_company_financials("320193", "total_assets", limit=10)
assert [v["date"][:4] for v in r["values"]] == ["2022", "2021", "2020"]
print("  ✓ 资产年度值：季报重复列出同一天的余额，年报那一年不会被弄丢")

_fake_facts[_OLD] = [{"start": _fy(2018)[0], "end": _fy(2018)[1], "val": 1, "form": "10-K", "filed": "2018-11-01"}]
r = sec_mod.get_company_financials("320193", "revenue", limit=20)
assert r["xbrl_tags"] == [_NEW] and "tags_note" not in r
print("  ✓ 旧名称没有贡献任何一期时，不会误报换过名称")


# ========== 15. Stock prices over 5,000 rows fetched in chunks / 股价超过 5,000 笔分段拿 ==========
print("\n=== 15. 股价分段拿 ===")
import tools.stocks as stocks_mod  # noqa: E402

_gold_days = []
_d = _date(2006, 11, 1)
while _d <= _date(2026, 11, 26):
    if _d.weekday() < 5:
        _gold_days.append(_d.isoformat())
    _d += _td(days=1)
assert len(_gold_days) > 5000
_td_calls = []


def _fake_twelve(params):
    # 和真的 Twelve Data 一样：end_date 不包含当天；超过 5,000 笔只给最新的 5,000 笔
    """Like the real Twelve Data: end_date is exclusive; over 5,000 rows returns only the newest 5,000"""
    _td_calls.append(params.get("end_date"))
    days = [d for d in _gold_days
            if d >= params.get("start_date", "0000") and d < params.get("end_date", "9999")]
    days = days[-stocks_mod.TD_MAX_ROWS:]
    if not days:
        raise RuntimeError("No data is available on the specified dates")
    return {"meta": {"exchange": "TEST", "currency": "USD"},
            "values": [{"datetime": d, "open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "0"}
                       for d in days]}


stocks_mod.td_get = _fake_twelve
r = stocks_mod.get_stock_price("XAU/USD", start_date="2006-11-01", end_date="2026-11-26")
assert r["summary"]["start_date"] == "2006-11-01", r["summary"]["start_date"]
assert r["summary"]["trading_days"] == len(_gold_days)  # No day missing, none duplicated / 一天都没少、也没重复
assert len(_td_calls) == 2
assert not any("最早只拿到" in n for n in r["notes"])
print(f"  ✓ 20 年 {len(_gold_days):,} 个交易日：分 2 次拿齐，起点正确，没有重复")

_td_calls.clear()
r = stocks_mod.get_stock_price("XAU/USD", start_date="2020-01-01", end_date="2026-11-26")
assert len(_td_calls) == 1 and r["summary"]["start_date"] == "2020-01-01"
print("  ✓ 5,000 笔以内只请求 1 次")

stocks_mod.MAX_CHUNKS = 1
r = stocks_mod.get_stock_price("XAU/USD", start_date="2006-11-01", end_date="2026-11-26")
assert r["summary"]["start_date"] > "2006-11-01"
gap_note = [n for n in r["notes"] if "最早只拿到" in n]
assert gap_note and "2006-11-01" in gap_note[0], r["notes"]
stocks_mod.MAX_CHUNKS = 4
print("  ✓ 超过分段上限时，会明说最早只拿到哪一天")

print("\n全部通过 ✅")
