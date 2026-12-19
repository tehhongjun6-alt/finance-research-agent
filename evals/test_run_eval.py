"""Offline test for the runner: a fake agent, no model calls, no network, no cost. / 执行器的离线测试：用假的 agent，不调用模型、不上网、不花钱。

Usage (from the project root): python evals\\test_run_eval.py / 用法（在项目根目录）：python evals\\test_run_eval.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_eval  # noqa: E402
import recorder  # noqa: E402  run_eval already added src to the path / （run_eval 已经把 src 加进路径）
from llm import call_model  # noqa: E402,F401  make sure llm imports (recorder is wired in) / 确认 llm 能载入（recorder 已接上）


def fake_agent(question, memory=None):
    """Fake agent: different outcomes per question, calling recorder like the real one."""  # 模拟 agent：照问题给不同的结果，并像真的一样呼叫 recorder。
    print("这行是 agent 的过程输出，不该出现在终端")
    if question == "利率是多少？":  # Must match exactly: the fed funds question also contains "利率是多少" / 要完全相同：联邦基金那题也含"利率是多少"
        recorder.model_call({"prompt_tokens": 2000, "completion_tokens": 100})
        return "需要更多信息：哪个国家？", "需要更多信息：哪个国家？"
    if "FY2027" in question:
        recorder.model_call({"prompt_tokens": 3000, "completion_tokens": 200})
        return "⛔ 模型调用失败，已停止（第 2 轮）：timeout", None
    if question == "那利润呢？":
        # Answers correctly only if memory has the earlier turn / 记忆里有前一题才答得对
        if memory is None or "苹果" not in memory.to_text():
            return "需要更多信息：哪家公司？", "需要更多信息：哪家公司？"
        recorder.tool_call("get_company_financials", '{"cik": "AAPL", "metric": "net_income"}', None)
        recorder.model_call({"prompt_tokens": 1000, "completion_tokens": 50})
        return "答案：937.36 亿美元", {"answer": "苹果 FY2024 净利润 937.36 亿美元", "data": [],
                                       "explanation": [], "limitations": []}
    if question == "微软呢？":
        raise AssertionError("前面的问题出错时，不应该再问最后一题")
    if "1985" in question:
        raise RuntimeError("意外的程序错误")
    recorder.model_call({"prompt_tokens": 2300, "completion_tokens": 700})
    recorder.tool_call("get_fred_series", '{"series_id": "FEDFUNDS"}', None)
    recorder.model_call({"prompt_tokens": 5000, "completion_tokens": 300})
    answer = {"answer": "2024 年 3 月联邦基金有效利率 5.33%", "data": [], "explanation": [], "limitations": []}
    return "答案：5.33%", answer


run_eval.run_agent = lambda q, m=None, lang="zh": (*fake_agent(q, m), [])  # run_agent returns 3 values / run_agent 回传 3 个值
with tempfile.TemporaryDirectory() as d:
    run_eval.RESULTS_DIR = Path(d) / "results"
    run_eval.BASELINE_FILE = Path(d) / "baseline.json"
    ids = "fedfunds_2024_03,clarify_which_rate,aapl_fy2027_revenue,aapl_1985_annual_report"
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        data = run_eval.main(["--only", ids, "--save-baseline"])
    printed = out.getvalue()

    results = {r["id"]: r for r in data["results"]}
    assert len(results) == 4

    r = results["fedfunds_2024_03"]
    assert r["passed"], r["checks"]
    assert r["run"]["tool_calls"] == [{"name": "get_fred_series", "args": {"series_id": "FEDFUNDS"}, "error": None}]
    assert [c["input_tokens"] for c in r["run"]["model_calls"]] == [2300, 5000]
    print("  ✓ 正常回答：答案、工具调用、每次模型调用的 tokens 都记录到了，评分通过")

    r = results["clarify_which_rate"]
    assert r["run"]["clarification"] is True and r["passed"]
    saved_agent = run_eval.run_agent
    english_clarification = "Need more information: Which country?"
    try:
        run_eval.run_agent = lambda q, m=None, lang="zh": (english_clarification, english_clarification, [])
        english_run = run_eval.run_case({"id": "english_clarification_test", "question": "Which rate?"})
        assert english_run["clarification"] is True and english_run["error"] is None
        run_eval.run_agent = lambda q, m=None, lang="zh": (english_clarification, None, [])
        error_run = run_eval.run_case({"id": "english_error_test", "question": "Which rate?"})
        assert error_run["clarification"] is False and error_run["error"] == english_clarification
    finally:
        run_eval.run_agent = saved_agent
    print("  ✓ 中英文反问都识别为 clarification，出错靠返回值识别")

    r = results["aapl_fy2027_revenue"]
    assert r["run"]["error"].startswith("⛔") and not r["passed"]
    print("  ✓ agent 中途停下（⛔）：记成 error，那一题失败")

    r = results["aapl_1985_annual_report"]
    assert "意外的程序错误" in r["run"]["error"] and not r["passed"]
    print("  ✓ 程序当掉：不会让整个 eval 停下，记成 error，继续下一题")

    assert "这行是 agent 的过程输出" not in printed
    assert "这行是 agent 的过程输出" in results["fedfunds_2024_03"]["run"]["agent_output"]
    print("  ✓ agent 的过程输出存进结果，没有洗版终端")

    s = data["summary"]
    assert (s["passed"], s["total"]) == (2, 4)
    assert s["by_category"]["拒绝反问"] == {"passed": 1, "total": 3}
    assert s["total_tokens"] == 2300 + 700 + 5000 + 300 + 2000 + 100 + 3000 + 200
    print("  ✓ 总结：正确率、各类别、tokens 合计都对")

    files = list(run_eval.RESULTS_DIR.glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["summary"]["total"] == 4
    assert run_eval.BASELINE_FILE.exists()
    print(f"  ✓ 结果存进 results/{files[0].name[:24]}…，并存成基准线")

    assert recorder._current is None
    print("  ✓ 跑完 recorder 已关闭，不会影响平常使用")

# ---------- Multi-turn cases / 多轮追问 ----------
with tempfile.TemporaryDirectory() as d:
    run_eval.RESULTS_DIR = Path(d) / "results"
    cases = {c["id"]: c for c in json.loads(run_eval.CASES_FILE.read_text(encoding="utf-8"))["cases"]}

    language_calls = []

    def language_agent(question, memory, *, lang):
        language_calls.append((question, len(memory), lang))
        return "The policy rate did not change.", {"reply": "The policy rate did not change."}, []

    with contextlib.redirect_stdout(io.StringIO()):
        saved = run_eval.run_agent
        run_eval.run_agent = language_agent
        try:
            case = cases["lang_en_followup"]
            result = run_eval.run_case(case)
        finally:
            run_eval.run_agent = saved
    assert result["error"] is None
    assert language_calls == [(case["history"][0], 0, "en"), (case["question"], 1, "en")]

    r = run_eval.run_case(cases["followup_aapl_profit"])
    assert r["error"] is None and "937.36" in r["answer"]["answer"], r
    assert [c["name"] for c in r["tool_calls"]] == ["get_company_financials"]  # Only the last turn is recorded / 只记录最后一题
    assert [c["input_tokens"] for c in r["model_calls"]] == [1000]
    assert r["history"][0]["question"] == "苹果公司 FY2024 财年的营收是多少？"
    print("  ✓ 多轮追问：前一题进了记忆，追问答得出来；只记录最后一题")

    made = []

    class SpyMemory(run_eval.ShortMemory):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

    saved_mem, saved_agent = run_eval.ShortMemory, run_eval.run_agent
    run_eval.ShortMemory = SpyMemory
    history_calls = [{"name": "get_company_financials", "args": {"cik": "AAPL"}, "error": None}]
    run_eval.run_agent = lambda q, m=None, lang="zh": (*fake_agent(q, m), history_calls if "营收" in q else [])
    run_eval.run_case(cases["followup_aapl_profit"])
    assert made[0].turns[0]["tools"] == history_calls, made[0].turns[0]
    run_eval.ShortMemory, run_eval.run_agent = saved_mem, saved_agent
    print("  ✓ 前一题的工具调用记录也存进了记忆（压缩时用来分类）")

    bad = dict(cases["followup_switch_company"], history=["FY2027 会怎样？"])  # Fake agent fails on FY2027 / 假 agent 遇到 FY2027 会失败
    r = run_eval.run_case(bad)
    assert r["error"].startswith("前面的问题出错") and r["answer"] is None, r
    print("  ✓ 前面的问题出错：不问最后一题，记成 error")

# ---------- --repeat: find unstable cases / 找出不稳定的题目 ----------
attempts = {"n": 0}


def flaky_agent(question, memory=None):
    """Fed funds question passes on attempts 1 and 3, fails on 2; the clarify question always passes."""  # 联邦基金那题第 1、3 次对，第 2 次错；反问那题每次都对
    if question == "利率是多少？":
        return fake_agent(question, memory)
    attempts["n"] += 1
    text, answer = fake_agent(question, memory)
    if attempts["n"] == 2:
        answer = dict(answer, answer="2024 年 3 月联邦基金有效利率 4.00%")
    return text, answer


run_eval.run_agent = lambda q, m=None, lang="zh": (*flaky_agent(q, m), [])
with tempfile.TemporaryDirectory() as d:
    run_eval.RESULTS_DIR = Path(d) / "results"
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        data = run_eval.main(["--only", "fedfunds_2024_03,clarify_which_rate", "--repeat", "3"])
    printed = out.getvalue()
    s = data["summary"]
    assert len(data["results"]) == 6 and [r["attempt"] for r in data["results"]] == [1, 2, 3, 1, 2, 3]
    assert (s["passed"], s["total"], s["runs_passed"], s["runs"]) == (1, 2, 5, 6), s
    assert s["flaky"] == ["fedfunds_2024_03"] and s["always_failed"] == []
    assert "不稳定的题目：fedfunds_2024_03（2/3）" in printed, printed
    print("  ✓ --repeat 3：每题跑 3 次；2/3 通过的题目列为不稳定，不算通过")

print("\n全部通过 ✅")
