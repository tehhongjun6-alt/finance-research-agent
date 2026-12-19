"""Eval runner: give each case to the agent, collect the answer and trajectory, grade it, save the results.
Eval 执行器：逐题把问题交给 agent，收集答案和过程，交给评分器打分，存下结果。

python evals\\run_eval.py                        run all cases / 跑全部题目
python evals\\run_eval.py --only gold_2006_11_01  run selected cases, comma-separated / 只跑某几题（用逗号分开）
python evals\\run_eval.py --repeat 3             run each case 3 times to find unstable cases / 每题跑 3 次，找出不稳定的题目
python evals\\run_eval.py --save-baseline      save this run as the baseline evals/baseline.json / 跑完把这次结果存成基准线 evals/baseline.json

Every case starts fresh: nothing written to logs/, no mixing with normal conversations.
每一题都是全新开始：不写进 logs/，不会混进平常的对话记录。
A case with "history" first asks those questions in the same conversation (short-term memory), then the real question;
only the last question is recorded and graded.
有 "history" 的题目，会先在同一个对话里问完那几题（带短期记忆），再问真正的题目；只记录、评分最后一题。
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
from memory import ShortMemory  # noqa: E402
from planner import is_clarification  # noqa: E402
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


class _HistoryFailed(Exception):
    """An earlier turn failed, so the real question is not asked."""  # 前面的问题出错了，真正的题目就不问了


@observe(as_type="chain", name="eval_case")
def run_case(case):
    """Run one case and return the run format the graders expect (see graders.py)."""  # 跑一题，返回评分器要的 run 格式（见 graders.py）。
    update_span(name=f"eval:{case['id']}")  # Makes the case easy to spot in Langfuse / 在 Langfuse 里一眼看出是哪一题
    # A fresh memory per case, like typing new in main.py; long-conversation cases lower the compression limits
    # 每题一个新的记忆，就像在 main.py 输入 new；长对话的题目会把压缩字数调小
    lang = case.get("lang", "zh")
    memory = ShortMemory(**case.get("memory", {}))
    output = io.StringIO()
    error = None

    # Earlier turns: ask them first so memory has context; not recorded or graded / 前面几轮：先问，让记忆有上下文；不记录、不评分
    history = []
    for q in case.get("history", []):
        try:
            with contextlib.redirect_stdout(output):
                h_text, h_answer, h_calls = run_agent(q, memory, lang=lang)
        except Exception as e:
            h_text, h_answer = f"程序出错：{redact(str(e))}", None
        history.append({"question": q, "answer": h_answer if h_answer is not None else h_text})
        if h_answer is None:
            error = f"前面的问题出错（{q}）：{h_text[:100]}"
            break
        with contextlib.redirect_stdout(output):  # Compression may call the model and print / 压缩可能调用模型、印东西
            memory.add(q, h_answer, h_calls)  # Same as main.py: only successful answers go into memory / 和 main.py 一样：成功的答案才记进记忆

    recorder.start()
    started = time.perf_counter()
    try:
        if error:
            raise _HistoryFailed()
        # The agent prints a lot; capture it into the result so the terminal shows one line per case / agent 平常会印很多过程，这里收起来存进结果，终端只印每题一行
        with contextlib.redirect_stdout(output):
            text, answer, _ = run_agent(case["question"], memory, lang=lang)
    except _HistoryFailed:
        text, answer = "", None
    except Exception as e:
        text, answer, error = "", None, f"程序出错：{redact(str(e))}"
    seconds = time.perf_counter() - started
    record = recorder.stop()

    # Classify the outcome from run_agent's return value / 照 run_agent 的返回值判断是哪一种结果
    clarification = False
    if error is None and not isinstance(answer, dict):
        if answer == text and is_clarification(answer):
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
        "history": history,
        # What memory held before the last question: shows whether compression happened / 问最后一题之前记忆里有什么：看得出有没有压缩
        "memory": {"pinned": memory.pinned, "summary": memory.summary, "recent_turns": len(memory)},
    }


def summarize(results):
    """Case-level totals. With --repeat, a case passes only if every attempt passed."""  # 以题目为单位统计。用 --repeat 时，每次都通过这一题才算通过
    by_case = {}  # id -> list of results, one per attempt / id → 每次的结果
    for r in results:
        by_case.setdefault(r["id"], []).append(r)
    total = len(by_case)
    by_category = {}
    stable, flaky, failed = [], [], []
    for cid, attempts in by_case.items():
        n_pass = sum(a["passed"] for a in attempts)
        all_pass = n_pass == len(attempts)
        cat = by_category.setdefault(attempts[0]["category"], {"passed": 0, "total": 0})
        cat["total"] += 1
        cat["passed"] += all_pass
        (stable if all_pass else failed if n_pass == 0 else flaky).append(cid)
    tokens = [sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in r["run"]["model_calls"])
              for r in results]
    seconds = [r["run"]["seconds"] for r in results]
    runs = len(results)
    return {
        "passed": len(stable),
        "total": total,
        "by_category": by_category,
        "runs": runs,  # Total attempts = cases x repeat / 总共跑了几次 = 题数 × 重复次数
        "runs_passed": sum(r["passed"] for r in results),
        "flaky": flaky,  # Passed some attempts, failed others / 有时过、有时不过
        "always_failed": failed,  # Failed every attempt / 每次都失败
        "avg_seconds": round(sum(seconds) / runs, 1) if runs else 0,
        "avg_tokens": round(sum(tokens) / runs) if runs else 0,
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
    repeat = 1
    if "--repeat" in argv:  # Run each case N times to spot unstable cases / 每题跑 N 次，找出不稳定的题目
        repeat = int(argv[argv.index("--repeat") + 1])
        if repeat < 1:
            sys.exit("--repeat 至少是 1")

    started = datetime.now()
    commit = git_commit()
    meta = {"started": started.isoformat(timespec="seconds"), "commit": commit, "model": MODEL,
            "cases": len(cases), "repeat": repeat}
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{started:%Y-%m-%d_%H%M%S}_{commit}.json"

    times = f"｜每题 {repeat} 次" if repeat > 1 else ""
    print(f"Eval：{len(cases)} 题{times}｜模型 {MODEL}｜版本 {commit}\n")
    results = []
    for n, case in enumerate(cases, 1):
        for attempt in range(1, repeat + 1):
            label = f"{case['id']} #{attempt}" if repeat > 1 else case["id"]
            print(f"[{n:2}/{len(cases)}] {label:31}", end=" ", flush=True)
            run = run_case(case)
            grade = grade_case(case, run)
            results.append({"id": case["id"], "category": case["category"], "question": case["question"],
                            "attempt": attempt, "passed": grade["passed"], "checks": grade["checks"], "run": run})
            tokens = sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in run["model_calls"])
            mark = "✓ 通过" if grade["passed"] else "✗ 失败"
            print(f"{mark}  {run['seconds']:5.0f}s  {tokens:>7,} tokens")
            for c in grade["checks"]:
                if not c["passed"]:
                    print(f"        {c['type']}：{c['detail']}")
            save(path, meta, results)  # Save after every run so an interrupted run is not wasted / 每次都存，中途中断也不会全部白跑

    data = save(path, meta, results)
    s = data["summary"]
    print("\n========== 总结 ==========")
    print(f"正确率  {s['passed']}/{s['total']} ({s['passed'] / s['total']:.0%})"
          + ("（每次都通过才算）" if repeat > 1 else ""))
    if repeat > 1:
        print(f"  单次通过 {s['runs_passed']}/{s['runs']} ({s['runs_passed'] / s['runs']:.0%})")
    print("  " + "    ".join(f"{k} {v['passed']}/{v['total']}" for k, v in s["by_category"].items()))
    print(f"平均时间 {s['avg_seconds']} 秒｜平均 {s['avg_tokens']:,} tokens｜合计 {s['total_tokens']:,} tokens")
    if repeat > 1:
        counts = {}
        for r in results:
            counts[r["id"]] = counts.get(r["id"], 0) + r["passed"]
        if s["flaky"]:
            print("不稳定的题目：" + ", ".join(f"{i}（{counts[i]}/{repeat}）" for i in s["flaky"]))
        if s["always_failed"]:
            print(f"每次都失败：{', '.join(s['always_failed'])}")
    elif s["always_failed"]:
        print(f"失败的题目：{', '.join(s['always_failed'])}")
    print(f"\n结果：{show(path)}")

    if "--save-baseline" in argv:
        shutil.copy(path, BASELINE_FILE)
        print(f"已存成基准线：{show(BASELINE_FILE)}")
    flush()
    return data


if __name__ == "__main__":
    main()
