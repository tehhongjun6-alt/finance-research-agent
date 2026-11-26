"""Eval runner: give each case to the agent, collect the answer and trajectory, grade it, save the results.
Eval 执行器：逐题把问题交给 agent，收集答案和过程，交给评分器打分，存下结果。

python evals\\run_eval.py                        run all cases / 跑全部题目
python evals\\run_eval.py --only gold_2006_11_01  run selected cases, comma-separated / 只跑某几题（用逗号分开）
python evals\\run_eval.py --save-baseline         save this run as the baseline evals/baseline.json / 跑完把这次结果存成基准线 evals/baseline.json

Every case starts fresh: no short-term memory, nothing written to logs/, no mixing with normal conversations.
每一题都是全新开始：不带短期记忆、不写进 logs/，不会混进平常的对话记录。
Results go to evals/results/ (not in git). / 结果存在 evals/results/（不放进 git）。
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(EVALS))

import recorder  # noqa: E402
from agent import run_agent  # noqa: E402
from config import MODEL  # noqa: E402
from graders import grade_case  # noqa: E402
from redact import redact  # noqa: E402
from tracing import current_trace_id, flush, observe, update_span  # noqa: E402

CASES_FILE = EVALS / "cases.json"
RESULTS_DIR = EVALS / "results"
BASELINE_FILE = EVALS / "baseline.json"


def show(path):
    """Print a path: relative if inside the project, full path otherwise (e.g. a test temp folder)."""  # 印路径：在项目里就印相对路径，不在（例如测试用的暂存资料夹）就印完整路径。
    try:
        return path.relative_to(ROOT)
    except ValueError:
        return path


def git_commit():
    """Which version this run used; adds -dirty if there are uncommitted changes."""  # 这次是用哪个版本跑的。有还没提交的改动就加上 -dirty。
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                               capture_output=True, text=True).stdout.strip()
        return commit + ("-dirty" if dirty else "")
    except OSError:
        return "unknown"


@observe(as_type="chain", name="eval_case")
def run_case(case):
    """Run one case and return the run format the graders expect (see graders.py)."""  # 跑一题，返回评分器要的 run 格式（见 graders.py）。
    update_span(name=f"eval:{case['id']}")  # Makes the case easy to spot in Langfuse / 在 Langfuse 里一眼看出是哪一题
    recorder.start()
    output = io.StringIO()
    started = time.perf_counter()
    error = None
    try:
        # The agent prints a lot; capture it into the result so the terminal shows one line per case / agent 平常会印很多过程，这里收起来存进结果，终端只印每题一行
        with contextlib.redirect_stdout(output):
            text, answer = run_agent(case["question"])
    except Exception as e:
        text, answer, error = "", None, f"程序出错：{redact(str(e))}"
    seconds = time.perf_counter() - started
    record = recorder.stop()

    # Classify the outcome from run_agent's return value / 照 run_agent 的返回值判断是哪一种结果
    clarification = False
    if error is None and not isinstance(answer, dict):
        if text.startswith("需要更多信息"):
            clarification, answer = True, text
        else:
            error = text  # ⛔ stopped, or the answer format never passed / ⛔ 停止、或答案格式一直不合格
            answer = answer if isinstance(answer, str) else None

    return {
        "answer": answer,
        "clarification": clarification,
        "tool_calls": record["tool_calls"],
        "model_calls": record["model_calls"],
        "seconds": round(seconds, 1),
        "error": error,
        "trace_id": current_trace_id(),
        "agent_output": output.getvalue(),
    }


def summarize(results):
    total = len(results)
    by_category = {}
    for r in results:
        cat = by_category.setdefault(r["category"], {"passed": 0, "total": 0})
        cat["total"] += 1
        cat["passed"] += r["passed"]
    tokens = [sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in r["run"]["model_calls"])
              for r in results]
    seconds = [r["run"]["seconds"] for r in results]
    return {
        "passed": sum(r["passed"] for r in results),
        "total": total,
        "by_category": by_category,
        "avg_seconds": round(sum(seconds) / total, 1) if total else 0,
        "avg_tokens": round(sum(tokens) / total) if total else 0,
        "total_tokens": sum(tokens),
    }


def save(path, meta, results):
    data = {"meta": meta, "summary": summarize(results), "results": results}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    if "--only" in argv:
        wanted = set(argv[argv.index("--only") + 1].split(","))
        unknown = wanted - {c["id"] for c in cases}
        if unknown:
            sys.exit(f"没有这些题目：{sorted(unknown)}")
        cases = [c for c in cases if c["id"] in wanted]

    started = datetime.now()
    commit = git_commit()
    meta = {"started": started.isoformat(timespec="seconds"), "commit": commit, "model": MODEL,
            "cases": len(cases)}
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{started:%Y-%m-%d_%H%M%S}_{commit}.json"

    print(f"Eval：{len(cases)} 题｜模型 {MODEL}｜版本 {commit}\n")
    results = []
    for n, case in enumerate(cases, 1):
        print(f"[{n:2}/{len(cases)}] {case['id']:28}", end=" ", flush=True)
        run = run_case(case)
        grade = grade_case(case, run)
        results.append({"id": case["id"], "category": case["category"], "question": case["question"],
                        "passed": grade["passed"], "checks": grade["checks"], "run": run})
        tokens = sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in run["model_calls"])
        mark = "✓ 通过" if grade["passed"] else "✗ 失败"
        print(f"{mark}  {run['seconds']:5.0f}s  {tokens:>7,} tokens")
        for c in grade["checks"]:
            if not c["passed"]:
                print(f"        {c['type']}：{c['detail']}")
        save(path, meta, results)  # Save after every case so an interrupted run is not wasted / 每题都存一次，中途中断也不会全部白跑

    data = save(path, meta, results)
    s = data["summary"]
    print("\n========== 总结 ==========")
    print(f"正确率  {s['passed']}/{s['total']} ({s['passed'] / s['total']:.0%})")
    print("  " + "    ".join(f"{k} {v['passed']}/{v['total']}" for k, v in s["by_category"].items()))
    print(f"平均时间 {s['avg_seconds']} 秒｜平均 {s['avg_tokens']:,} tokens｜合计 {s['total_tokens']:,} tokens")
    failed = [r["id"] for r in results if not r["passed"]]
    if failed:
        print(f"失败的题目：{', '.join(failed)}")
    print(f"\n结果：{show(path)}")

    if "--save-baseline" in argv:
        shutil.copy(path, BASELINE_FILE)
        print(f"已存成基准线：{show(BASELINE_FILE)}")
    flush()
    return data


if __name__ == "__main__":
    main()
