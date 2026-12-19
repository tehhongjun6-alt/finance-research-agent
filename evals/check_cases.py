"""Check the eval cases themselves for problems. / 检查 eval 题目本身有没有问题。

python evals\\check_cases.py          format check only, offline / 只检查格式（不上网）
python evals\\check_cases.py --live   re-verify every expected answer with the real tools / 再用真的工具把每个标准答案重查一次

Format is documented in evals/README.md. / 格式说明见 evals/README.md。
"""
import json
import os
import re
import sys
from pathlib import Path

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"  # Checking cases does not need tracing / 检查题目不需要 tracing
sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tools import TOOL_FUNCTIONS  # noqa: E402
from validation import validate_args  # noqa: E402

CASES_FILE = Path(__file__).resolve().parent / "cases.json"

CATEGORIES = {"基本查数", "回归题", "多步骤", "拒绝反问", "多轮追问", "读文件", "聊天"}
UNITS = {"%", "USD", "USD/oz", "count"}
ID_PATTERN = re.compile(r"^[a-z0-9_]+$")

# Check type -> required fields / 检查类型 → 必须有的栏位
CHECK_FIELDS = {
    "number": ["expected", "unit"],
    "text_any": ["any"],
    "text_none": ["none"],
    "tool_called": ["tool"],
    "max_tool_calls": ["limit"],
    "max_call_input_tokens": ["limit"],
    "max_seconds": ["limit"],
    "clarification": [],
    "data_has_no_item": ["contains"],
    "reply": ["max_chars"],
    "reply_numbers_in_data": [],
    "reply_any": ["any"],
    "reply_language": [],
    "memory_any": ["section", "any"],
}
# These only measure efficiency, not the answer; every case needs at least one check that is not one of these / 这些只看效率，不看答案；每题至少要有一项不是这些的检查
EFFICIENCY_CHECKS = {"max_tool_calls", "max_call_input_tokens", "max_seconds"}


# ========== 1. Format check / 格式检查 ==========

def check_number(where, c):
    errors = []
    if not isinstance(c["expected"], (int, float)) or isinstance(c["expected"], bool):
        errors.append(f"{where} expected 必须是数字")
    if c["unit"] not in UNITS:
        errors.append(f"{where} unit 只能是 {sorted(UNITS)}，收到 {c['unit']!r}")
    has_abs, has_rel = "abs_tol" in c, "rel_tol" in c
    if has_abs == has_rel:
        errors.append(f"{where} 要有 abs_tol 或 rel_tol 其中一个")
    tol = c.get("abs_tol", c.get("rel_tol"))
    if tol is not None and (not isinstance(tol, (int, float)) or tol < 0):
        errors.append(f"{where} 误差必须是 >= 0 的数字")
    if "source" not in c and not c.get("note"):
        errors.append(f"{where} 没有 source 的数字要写 note 说明怎么来的")
    if "source" in c:
        src = c["source"]
        if src.get("tool") not in TOOL_FUNCTIONS:
            errors.append(f"{where} source.tool 不存在: {src.get('tool')!r}")
        elif errs := validate_args(src["tool"], src.get("args", {})):
            errors.append(f"{where} source.args 不合格: {errs}")  # Use the same argument validation as the agent / 用和 agent 一样的参数校验
        if not isinstance(src.get("path"), list) or not src["path"]:
            errors.append(f"{where} source.path 必须是非空列表")
    return errors


def check_structure(data):
    errors = []
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        return ["cases 必须是非空列表"]

    seen = set()
    for n, case in enumerate(cases):
        cid = case.get("id", f"#{n}")
        where = f"[{cid}]"
        if not isinstance(case.get("id"), str) or not ID_PATTERN.match(case["id"]):
            errors.append(f"{where} id 只能用小写英文、数字、底线")
        if cid in seen:
            errors.append(f"{where} id 重复")
        seen.add(cid)
        if case.get("category") not in CATEGORIES:
            errors.append(f"{where} category 只能是 {sorted(CATEGORIES)}")
        if case.get("lang", "zh") not in ("zh", "en"):
            errors.append(f"{where} lang 只能是 zh 或 en")
        for field in ("question", "why"):
            if not isinstance(case.get(field), str) or not case[field].strip():
                errors.append(f"{where} 缺少 {field}")
        if "history" in case:  # Questions asked first in the same conversation / 同一个对话里先问的问题
            h = case["history"]
            if not isinstance(h, list) or not h or not all(isinstance(q, str) and q.strip() for q in h):
                errors.append(f"{where} history 必须是非空的问题列表")
        if "memory" in case:  # Lowered compression limits for long-conversation cases / 长对话题目调小的压缩字数
            allowed = {"trigger_chars", "target_chars", "summary_max_chars"}
            mem = case["memory"]
            if not isinstance(mem, dict) or not mem or set(mem) - allowed or not all(
                    isinstance(v, int) and v > 0 for v in mem.values()):
                errors.append(f"{where} memory 只能有 {sorted(allowed)}，而且都是 > 0 的整数")
            elif "history" not in case:
                errors.append(f"{where} 有 memory 设定的题目要有 history")
        if case.get("category") == "多轮追问" and "history" not in case:
            errors.append(f"{where} 多轮追问的题目要有 history")

        checks = case.get("checks")
        if not isinstance(checks, list) or not checks:
            errors.append(f"{where} checks 必须是非空列表")
            continue
        if all(c.get("type") in EFFICIENCY_CHECKS for c in checks):
            errors.append(f"{where} 只有效率检查，至少要有一项检查答案本身")

        for i, c in enumerate(checks):
            cw = f"{where} checks[{i}]"
            ctype = c.get("type")
            if ctype not in CHECK_FIELDS:
                errors.append(f"{cw} 不认识的 type {ctype!r}")
                continue
            missing = [f for f in CHECK_FIELDS[ctype] if f not in c]
            if missing:
                errors.append(f"{cw} 缺少 {missing}")
                continue
            if ctype == "number":
                errors += check_number(cw, c)
            elif ctype == "memory_any" and c["section"] not in ("pinned", "summary"):
                errors.append(f"{cw} section 只能是 pinned 或 summary")
            elif ctype == "memory_any" and "memory" not in case:
                errors.append(f"{cw} memory_any 只能用在有 memory 设定的长对话题目")
            elif ctype in ("text_any", "text_none", "data_has_no_item", "reply_any", "memory_any"):
                values = c["any"] if ctype == "memory_any" else c[CHECK_FIELDS[ctype][0]]
                if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
                    errors.append(f"{cw} 必须是非空的文字列表")
            elif ctype == "tool_called" and c["tool"] not in TOOL_FUNCTIONS:
                errors.append(f"{cw} 工具不存在: {c['tool']!r}")
            elif ctype == "reply" and (not isinstance(c["max_chars"], int) or c["max_chars"] <= 0):
                errors.append(f"{cw} max_chars 必须是 > 0 的整数")
            elif ctype in EFFICIENCY_CHECKS:
                if not isinstance(c["limit"], int) or c["limit"] < 0:
                    errors.append(f"{cw} limit 必须是 >= 0 的整数")
                unknown = [t for t in c.get("tools", []) if t not in TOOL_FUNCTIONS]
                if unknown:
                    errors.append(f"{cw} 工具不存在: {unknown}")
    return errors


# ========== 2. Re-verify expected answers with the real tools / 用真的工具重查标准答案 ==========

def walk(value, path):
    """Pull one value out of a tool result by path. Syntax is in the README."""  # 照 path 从工具结果里取出一个值。写法见 README。
    for step in path:
        if step == "#len":
            value = len(value)
        elif isinstance(step, int):
            value = value[step]
        elif isinstance(step, dict):
            matches = [x for x in value if all(x.get(k) == v for k, v in step.items())]
            if not matches:
                raise LookupError(f"找不到符合 {step} 的项目")
            value = matches[0]
        else:
            value = value[step]
    return value


def within(actual, c):
    if "abs_tol" in c:
        return abs(actual - c["expected"]) <= c["abs_tol"] + 1e-9
    return abs(actual - c["expected"]) <= abs(c["expected"]) * c["rel_tol"] + 1e-9


def check_live(data):
    errors, cache = [], {}
    checked = skipped = 0
    for case in data["cases"]:
        for i, c in enumerate(case["checks"]):
            if c["type"] != "number":
                continue
            where = f"[{case['id']}] checks[{i}]"
            if "source" not in c:
                skipped += 1
                print(f"  - {where} 没有 source，跳过（{c.get('note', '')}）")
                continue
            src = c["source"]
            key = (src["tool"], json.dumps(src.get("args", {}), sort_keys=True))
            try:
                if key not in cache:  # Run each identical query only once to save API quota / 同样的查询只做一次，省 API 额度
                    cache[key] = TOOL_FUNCTIONS[src["tool"]](**src.get("args", {}))
                actual = walk(cache[key], src["path"])
            except Exception as e:
                errors.append(f"{where} 重查失败: {e}")
                continue
            checked += 1
            if within(actual, c):
                print(f"  ✓ {where} 标准答案 {c['expected']}，工具现在给 {actual}")
            else:
                errors.append(f"{where} 标准答案 {c['expected']}，但工具现在给 {actual}")
    print(f"  共重查 {checked} 个数字（{len(cache)} 次工具调用），跳过 {skipped} 个")
    return errors


def main():
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    cases = data.get("cases", [])
    print(f"=== 格式检查：{len(cases)} 题 ===")
    errors = check_structure(data)
    if not errors:
        counts = {}
        for case in cases:
            counts[case["category"]] = counts.get(case["category"], 0) + 1
        print("  ✓ 格式正确：" + "，".join(f"{k} {v} 题" for k, v in counts.items()))

    if "--live" in sys.argv and not errors:
        print("\n=== 用真的工具重查标准答案 ===")
        errors += check_live(data)

    if errors:
        print("\n❌ 有问题：")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)
    print("\n全部通过 ✅")


if __name__ == "__main__":
    main()
