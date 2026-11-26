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


def fake_agent(question):
    """Fake agent: different outcomes per question, calling recorder like the real one."""  # 模拟 agent：照问题给不同的结果，并像真的一样呼叫 recorder。
    print("这行是 agent 的过程输出，不该出现在终端")
    if question == "利率是多少？":  # Must match exactly: the fed funds question also contains "利率是多少" / 要完全相同：联邦基金那题也含"利率是多少"
        recorder.model_call({"prompt_tokens": 2000, "completion_tokens": 100})
        return "需要更多信息：哪个国家？", "需要更多信息：哪个国家？"
    if "FY2027" in question:
        recorder.model_call({"prompt_tokens": 3000, "completion_tokens": 200})
        return "⛔ 模型调用失败，已停止（第 2 轮）：timeout", None
    if "1985" in question:
        raise RuntimeError("意外的程序错误")
    recorder.model_call({"prompt_tokens": 2300, "completion_tokens": 700})
    recorder.tool_call("get_fred_series", '{"series_id": "FEDFUNDS"}', None)
    recorder.model_call({"prompt_tokens": 5000, "completion_tokens": 300})
    answer = {"answer": "2024 年 3 月联邦基金有效利率 5.33%", "data": [], "explanation": [], "limitations": []}
    return "答案：5.33%", answer


run_eval.run_agent = fake_agent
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
    print("  ✓ 反问：判断成 clarification，那一题通过")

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

print("\n全部通过 ✅")
