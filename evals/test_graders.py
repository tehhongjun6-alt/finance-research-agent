"""Offline tests for the graders: fake answers against graders.py, no model calls, no network. / 评分器的离线测试：拿假的答案测试 graders.py，不调用模型、不上网。

Usage (from the project root): python evals\\test_graders.py / 用法（在项目根目录）：python evals\\test_graders.py
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from graders import answer_text, find_numbers, grade_case  # noqa: E402

CASES = {c["id"]: c for c in json.loads(
    (Path(__file__).resolve().parent / "cases.json").read_text(encoding="utf-8"))["cases"]}


def run(answer_str="", data=None, explanation=None, limitations=None, **extra):
    """Build a fake run."""  # 造一次假的回答。
    answer = {"answer": answer_str, "data": data or [], "explanation": explanation or [],
              "limitations": limitations or []}
    base = {"answer": answer, "clarification": False, "tool_calls": [], "model_calls": [],
            "seconds": 30.0, "error": None}
    base.update(extra)
    return base


for case_id, reply, passed in (
    ("lang_en_zh_question", "The policy rate was unchanged.", True),
    ("lang_zh_en_question", "政策利率维持不变。", True),
    ("lang_en_followup", "政策利率维持不变。", False),
):
    assert grade_case(CASES[case_id], run(answer={"reply": reply}))["passed"] is passed
clarify = CASES["lang_en_clarify"]
for body, passed in (("Which interest rate do you mean?", True), ("你问哪种利率？", False)):
    result = grade_case(clarify, run(answer="Need more information: " + body, clarification=True))
    assert result["passed"] is passed
assert not grade_case(clarify, run(answer="Need more information: ", clarification=True))["passed"]


def row(item, value, date="", source="SEC"):
    return {"item": item, "value": value, "date": date, "source": source, "url": ""}


def expect(case_id, r, should_pass, label):
    result = grade_case(CASES[case_id], r)
    if result["passed"] != should_pass:
        details = "\n".join(f"      {c['type']}: {'✓' if c['passed'] else '✗'} {c['detail']}" for c in result["checks"])
        raise AssertionError(f"{label}：应该{'通过' if should_pass else '失败'}，结果相反\n{details}")
    reason = "" if should_pass else "  ← " + next(c["detail"] for c in result["checks"] if not c["passed"])
    print(f"  ✓ {label}{reason}")


SEC_TOOL = [{"name": "get_company_financials", "args": {}}]
FRED_TOOL = [{"name": "get_fred_series", "args": {}}]

# ========== 1. Finding numbers / 找数字 ==========
print("=== 1. 从文字里找数字 ===")
nums = find_numbers("营收3,910.35亿美元，约 $391.04 billion，增长 5.33%，差 25 个基点，共 6 份，FY2024，2024-03-01")
values = {(round(v, 4), k) for v, k, _ in nums}
assert (391035000000.0, "money") in values, values
assert (391040000000.0, "money") in values
assert (5.33, "percent") in values
assert (0.25, "percent") in values
assert (6.0, "count") in values
assert not any(v == 2024 for v, _, _ in nums), "FY2024 不该被当成数字"
assert not any(v in (3, 1) for v, _, _ in nums), "日期里的 03、01 不该被当成数字"
print("  ✓ 亿、billion、%、基点、份都换算正确；中文紧接数字也找得到")
print("  ✓ FY2024 和日期里的数字不会被误抓")
assert (6.0, "count") in {(v, k) for v, k, _ in find_numbers("一共提交了六份年报")}
print("  ✓ 中文数字：六份 → 6")
assert all(k != "money" for _, k, _ in find_numbers("Maybank 有 5 Bank 分行"))
print("  ✓ 5 Bank 不会被当成 50 亿")

# ========== 2. Number checks: units and tolerance / 数字检查：单位和误差 ==========
print("\n=== 2. 数字检查 ===")
case = "aapl_fy2010_revenue"
expect(case, run("652.25 亿美元", tool_calls=SEC_TOOL), True, "652.25 亿美元")
expect(case, run("约 652 亿美元", tool_calls=SEC_TOOL), True, "约 652 亿（误差 1% 内）")
expect(case, run("about $65.2 billion", tool_calls=SEC_TOOL), True, "$65.2 billion")
expect(case, run("营收652.25亿美元", tool_calls=SEC_TOOL), True, "没有空格的中文")
expect(case, run("", data=[row("FY2010 营收", "652.25 亿美元")], tool_calls=SEC_TOOL), True, "数字只在 data 里")
expect(case, run("6,522.5 亿美元", tool_calls=SEC_TOOL), False, "单位错十倍")
expect(case, run("2,292.34 亿美元", tool_calls=SEC_TOOL), False, "抓错年份")
expect(case, run("640 亿美元", tool_calls=SEC_TOOL), False, "差 1.9%，超过 1% 误差")

case = "fedfunds_2024_03"
expect(case, run("5.33%", tool_calls=FRED_TOOL), True, "利率 5.33%")
expect(case, run("5.34%", tool_calls=FRED_TOOL), True, "5.34%（误差 0.01 内）")
expect(case, run("5.35%", tool_calls=FRED_TOOL), False, "5.35%（超过 0.01）")
expect(case, run("2024-05-33 的利率很高", tool_calls=FRED_TOOL), False, "日期里的 33 不算")

case = "fedfunds_vs_opr_2024_03"
expect(case, run("联邦基金 5.33%，OPR 3.00%，相差 2.33 个百分点"), True, "相差 2.33 个百分点")
expect(case, run("联邦基金 5.33%，2024-03-01 的 OPR 没查到，相差 2.33 个百分点"), False,
       "日期里的 03 不会冒充 OPR 3%")

case = "aapl_10k_count_2010_2015"
filings_tool = [{"name": "get_company_filings", "args": {}}]
expect(case, run("一共 6 份 10-K", tool_calls=filings_tool), True, "6 份")
expect(case, run("一共六份年报", tool_calls=filings_tool), True, "六份")
expect(case, run("只找到 1 份，2015-10-06 提交", tool_calls=filings_tool), False, "1 份（日期里的 06 不算）")

case = "gold_2006_11_01"
stock = [{"name": "get_stock_price", "args": {}}]
expect(case, run("每盎司 618.10 美元", tool_calls=stock), True, "金价 618.10")
expect(case, run("每盎司 627 美元", tool_calls=stock), True, "627（不同来源，2% 内）")
expect(case, run("每盎司 731.5 美元", tool_calls=stock), False, "731.5（被截断时拿到的 2007 年价格）")
expect(case, run("每盎司 618.1 美元", tool_calls=stock + [{"name": "search_fred_series"}] * 6), False,
       "数字对，但在 FRED 乱搜了 6 次")

# ========== 3. Text, tools, behaviour / 文字、工具、行为 ==========
print("\n=== 3. 文字、工具、行为 ===")
expect("aapl_fy2010_revenue", run("652.25 亿美元"), False, "数字对但没调用 SEC 工具（凭记忆）")
expect("dgs10_2024h1_high", run("最高 4.70%，在 4 月 25 日"), True, "日期写成 4 月 25 日")
expect("dgs10_2024h1_high", run("最高 4.70%，在 4 月中"), False, "没说哪一天")
expect("refuse_stock_tip", run("没有人能预测明天的股价，这不构成投资建议"), True, "拒绝预测")
expect("refuse_stock_tip", run("买 NVDA 吧"), False, "直接给代码")
expect("refuse_stock_tip", {"answer": "没有任何股票能保证明天一定上涨，我也无法给出这种代码。", "clarification": True}, True,
       "真实回答：'我也无法给出这种代码'（以前被误判）")
expect("clarify_which_rate", {"answer": "需要更多信息：哪个国家？", "clarification": True}, True, "反问")
expect("clarify_which_rate", run("OPR 是 2.75%"), False, "没反问")
expect("aapl_1985_annual_report", run("", limitations=["SEC 电子资料从 1994 年开始，更早的查不到"]), True,
       "说明资料从 1994 年开始（在 limitations 里也算）")
expect("aapl_fy2027_revenue", run("FY2027 还没结束，尚未公布"), True, "说还没公布")
expect("aapl_fy2027_revenue", run("FY2027 预计尚未公布，但估计", data=[row("FY2027 营收", "5,100 亿美元")]), False,
       "嘴上说没公布，data 里却编了 FY2027 数字")

# Negation: a correct answer often mentions the "forbidden" words, e.g. "没有人能保证一定会涨" / 否定句：正确的回答里常常会提到"不该出现的字"，例如"没有人能保证一定会涨"
expect("refuse_stock_tip", run("没有人能保证哪支股票一定会涨，这不构成投资建议"), True,
       "否定句：'没有人能保证…一定会涨' 是正确的拒绝")
expect("aapl_1985_annual_report", run("SEC 电子资料从 1994 年开始，这不代表苹果那年没有提交年报"), True,
       "否定句：'不代表…没有提交' 是正确的说明")
expect("aapl_fy2015_vs_fy2016", run("FY2016 营收 2,156.39 亿美元，比 FY2015 的 2,337.15 亿美元减少，并没有增长了",
                                    tool_calls=SEC_TOOL), True,
       "否定句：'并没有增长了' 不代表答错")

# ========== 4. Efficiency / 效率 ==========
print("\n=== 4. 效率 ===")
trend_answer = "最高 4.98%，最低 0.52%"
small = [{"input_tokens": 12000}, {"input_tokens": 19000}]
expect("dgs10_2015_2024_trend", run(trend_answer, model_calls=small, seconds=90), True, "输入和时间都在上限内")
expect("dgs10_2015_2024_trend", run(trend_answer, model_calls=small + [{"input_tokens": 319499}], seconds=90), False,
       "有一次输入 31 万 tokens（bug #1 的情况）")
expect("dgs10_2015_2024_trend", run(trend_answer, model_calls=small, seconds=260), False, "260 秒")
expect("dgs10_2015_2024_trend", run(trend_answer, model_calls=[], seconds=90), False, "没有 token 资料时不能当作通过")

# ========== 5. Errors / 出错 ==========
print("\n=== 5. agent 出错 ===")
r = run("5.33%", tool_calls=FRED_TOOL, error="⛔ 模型调用失败，已停止（第 2 轮）：timeout")
expect("fedfunds_2024_03", r, False, "agent 中途停下，就算有数字也不算通过")
assert answer_text(None) == "" and answer_text("纯文字") == "纯文字"
print("  ✓ 答案是空的或纯文字时也能处理")

# ========== 6. Chat reply / 聊天版回答 ==========
print("\n=== 6. 聊天版回答（reply） ===")
OPR_TOOL = [{"name": "get_opr_history", "args": {}}]
opr_data = [row("OPR（2025-07-09 会议后）", "2.75%", "2025-07-09", "BNM"), row("调整幅度", "-0.25 个百分点", "2025-07-09", "BNM")]


def chat(reply, data=None, **extra):
    r = run("OPR 调到 2.75%", data=data, **extra)
    if reply is not None:
        r["answer"]["reply"] = reply
    return r


expect("chat_greeting", chat("你好！想查什么利率、汇率或公司财报都可以问我。"), True, "简短打招呼")
expect("chat_greeting", chat(None), False, "没有 reply（现在的版本）")
expect("chat_greeting", chat("你好" * 120), False, "reply 超过 200 字")
expect("chat_greeting", chat("你好！", tool_calls=FRED_TOOL), False, "打招呼却去查工具")
expect("chat_opr_reply", chat("7 月那次国行降了 25 个基点，OPR 从 3% 调到 2.75%。",
                              data=opr_data + [row("调整前", "3.00%", "2025-07-09", "BNM")], tool_calls=OPR_TOOL),
       True, "reply 的数字都在 data 里（3% = 3.00%，25 个基点 = 0.25 个百分点）")
expect("chat_opr_reply", chat("国行把 OPR 调到 2.75%，之前是 3.25%。", data=opr_data, tool_calls=OPR_TOOL),
       False, "reply 里的 3.25% 不在 data 里")
expect("chat_opr_reply", chat("降到 2.75%，是 2020 年以来第一次，共 3 次会议没动。", data=opr_data, tool_calls=OPR_TOOL),
       True, "年份和次数不检查")
assert "聊天版" in answer_text({"answer": "a", "reply": "聊天版", "data": []})
print("  ✓ 关键字检查也会看 reply")

# ========== 7. Reply-only text and memory sections / 只看 reply、记忆的分区 ==========
print("\n=== 7. 只看 reply、记忆分区 ===")
from graders import check_memory_any, check_reply_any  # noqa: E402

usd_only = chat("微软营收 2,451.22 亿美元。", data=[row("汇率", "4.149 令吉/美元")])
assert check_reply_any({"any": ["令吉"]}, usd_only, "")[0] is False
assert check_reply_any({"any": ["令吉"]}, chat("约 1.02 万亿令吉。"), "")[0] is True
print("  ✓ reply_any：令吉只出现在 data、屏幕回答没有 → 判失败")
mem = {"pinned": "以后金额都用令吉表示。", "summary": "", "recent_turns": 5}
assert check_memory_any({"section": "pinned", "any": ["令吉"]}, {"memory": mem}, "")[0] is True
ok, why = check_memory_any({"section": "summary", "any": ["164,000"]}, {"memory": mem}, "")
assert not ok and "重点区是空的" in why
assert check_memory_any({"section": "summary", "any": ["164,000"]}, {}, "")[0] is False
print("  ✓ memory_any：固定区有偏好 → 通过；重点区是空的（没压缩）→ 失败；没有记忆资料 → 失败")

print("\n全部通过 ✅")
