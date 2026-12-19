"""Eval graders: decide whether one agent run passes the checks of one case. / Eval 评分器：判断 agent 的一次回答有没有通过某一题的检查。

Judging only: no model calls, no network. Running the agent and collecting data is run_eval.py's job (step 3).
只做判断，不调用模型、不上网。执行 agent、收集资料是 run_eval.py 的工作（第 3 次）。

Format of one run, produced by run_eval.py: / 一次回答（run）的格式，由 run_eval.py 产生：
{
    "answer": {...} or "text",      # final answer (4b JSON); text for clarifications or errors / agent 的最终答案（4b 的 JSON）；反问或出错时是文字
    "clarification": True / False,   # did the agent ask back / agent 有没有反问
    "tool_calls": [{"name": "get_fred_series", "args": {...}}, ...],
    "model_calls": [{"input_tokens": 1234, "output_tokens": 56}, ...],
    "seconds": 42.0,
    "error": None or "message",      # when the agent stopped midway (⛔) / agent 中途停下（⛔）时
}

Usage: / 用法：
    result = grade_case(case, run)
    result["passed"]   # True only if every check passes / 全部检查都通过才是 True
    result["checks"]   # each item: {"type", "passed", "detail"} / 每一项：{"type", "passed", "detail"}
"""
import re

from answer import matches_language

# ========== 1. Turn the answer into one block of text / 把答案变成一段文字 ==========


def answer_text(answer):
    """Join every text field of the answer into one string for number and keyword search."""  # 答案的所有文字栏位接成一段，用来找数字和关键字。
    if answer is None:
        return ""
    if isinstance(answer, str):
        return answer
    parts = [str(answer.get("answer", "")), str(answer.get("reply", ""))]
    for row in answer.get("data") or []:
        if isinstance(row, dict):
            parts += [str(row.get(k, "")) for k in ("item", "value", "date")]
    for field in ("explanation", "limitations"):
        parts += [str(x) for x in answer.get(field) or []]
    return "\n".join(parts)


# ========== 2. Find numbers (with units) in text / 从文字里找出数字（含单位） ==========

# Remove digits inside dates (2024-03-01, 2024年3月1日, 2024/03/01) first, / 日期里的数字（2024-03-01、2024年3月1日、2024/03/01）先拿掉，
# otherwise the 03 in "2024-03-01" is read as 3 and "OPR 3.00%" wrongly passes / 不然 "2024-03-01" 里的 03 会被当成 3，误判 "OPR 3.00%" 通过
DATE_RE = re.compile(r"\d{4}\s*[-/年]\s*\d{1,2}(?:\s*[-/月]\s*\d{1,2}\s*日?)?")

# Numbers: 1,234.56 or 1234.56, optionally preceded by $ or a minus sign. / 数字：1,234.56 或 1234.56；前面可以有 $ 或负号。
# Must not directly follow a Latin letter or digit (2024 in "FY2024" does not count), but may follow Chinese ("营收3910.35亿").
# 前面不能紧接英文字母或数字（"FY2024" 里的 2024 不算），但可以紧接中文（"营收3910.35亿"）。
# Note: cannot use \w, because Chinese characters count as \w in Python / 注意不能用 \w：Python 里中文字也算 \w
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9.])(-|−)?\$?\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)")

# Unit after a number -> (kind, multiplier) / 数字后面的单位 → (种类, 倍数)
UNIT_WORDS = [
    ("万亿", "money", 1e12), ("亿", "money", 1e8), ("万", "money", 1e4),
    ("trillion", "money", 1e12), ("billion", "money", 1e9), ("million", "money", 1e6),
    ("bn", "money", 1e9), ("B", "money", 1e9), ("mn", "money", 1e6),
    ("个百分点", "percent", 1), ("百分点", "percent", 1), ("%", "percent", 1),
    ("个基点", "percent", 0.01), ("基点", "percent", 0.01), ("bp", "percent", 0.01),
    ("份", "count", 1), ("个", "count", 1), ("次", "count", 1), ("笔", "count", 1), ("家", "count", 1),
]

CHINESE_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CHINESE_COUNT_RE = re.compile(r"([一二两三四五六七八九十])\s*(份|个|次|笔|家)")


def find_numbers(text):
    """Find every number in the text; returns [(value, unit kind or None, original text), ...]. / 找出文字里所有的数字，返回 [(数值, 单位种类或 None, 原文), ...]。

    Values are already multiplied by the unit, e.g. "652.25 亿" -> 65225000000; "25 个基点" -> 0.25.
    数值已经乘上单位倍数，例如 "652.25 亿" → 65225000000；"25 个基点" → 0.25。
    """
    text = DATE_RE.sub(" ", text)
    found = []
    for m in NUMBER_RE.finditer(text):
        value = float(m.group(2).replace(",", ""))
        if m.group(1):
            value = -value
        after = text[m.end():m.end() + 12].lstrip()  # Long enough to see "trillion" and the character after it / 要够长，才看得到 "trillion" 和后面那个字
        kind, multiplier, unit_word = None, 1, ""
        for word, word_kind, word_mult in UNIT_WORDS:
            if after.startswith(word):
                # An English unit must not be followed by a Latin letter, so "5 Bank" is not read as 5 billion
                # 英文单位后面不能紧接英文字母，免得 "5 Bank" 被当成 50 亿、"3 million" 以外的字误中
                if word.isalpha() and word.isascii() and after[len(word):len(word) + 1].isalpha():
                    continue
                kind, multiplier, unit_word = word_kind, word_mult, word
                break
        raw = f"{m.group(0).strip()} {unit_word}".strip()
        found.append((value * multiplier, kind, raw))
    for m in CHINESE_COUNT_RE.finditer(text):
        found.append((float(CHINESE_DIGITS[m.group(1)]), "count", m.group(0)))
    return found


# Which numbers each check unit accepts / 每种检查单位，接受哪些数字
def candidates(numbers, unit):
    if unit == "%":
        # Must have % or percentage points, otherwise dates and years match by mistake
        return [n for n in numbers if n[1] == "percent"]  # 一定要有 % 或百分点，不然日期、年份会误中
    if unit == "count":
        return [n for n in numbers if n[1] == "count"]    # Must have a count word such as 份 or 次 / 一定要有"份""次"之类
    if unit == "USD":
        return [n for n in numbers if n[1] in ("money", None)]
    if unit == "USD/oz":
        return [n for n in numbers if n[1] is None]       # Gold price, e.g. "618.1 美元" / 金价：例如 "618.1 美元"
    raise ValueError(f"不认识的单位 {unit}")


def within(value, check):
    expected = check["expected"]
    value = abs(value)  # Compare absolute values: "减少 0.25" and "-0.25" both count / 用绝对值比较："减少 0.25" 和 "-0.25" 都算
    if "abs_tol" in check:
        return abs(value - abs(expected)) <= check["abs_tol"] + 1e-9
    return abs(value - abs(expected)) <= abs(expected) * check["rel_tol"] + 1e-9


# ========== 3. Each check type / 每一种检查 ==========


def check_number(check, run, text):
    found = candidates(find_numbers(text), check["unit"])
    for value, _, raw in found:
        if within(value, check):
            return True, f"找到 {raw}（≈ {value:g}），标准答案 {check['expected']:g}"
    shown = ", ".join(raw for _, _, raw in found[:6]) or "没有"
    return False, f"没有接近 {check['expected']:g} {check['unit']} 的数字；答案里这类数字：{shown}"


def check_text_any(check, run, text):
    hits = [w for w in check["any"] if w in text]
    if hits:
        return True, f"出现 {hits[0]!r}"
    return False, f"一个都没出现：{check['any']}"


def check_text_none(check, run, text):
    hits = [w for w in check["none"] if w in text]
    if hits:
        return False, f"出现了不该出现的 {hits}"
    return True, "没有出现"


def check_tool_called(check, run, text):
    names = [c["name"] for c in run.get("tool_calls", [])]
    if check["tool"] in names:
        return True, f"调用了 {check['tool']}"
    return False, f"没有调用 {check['tool']}；实际调用：{names or '无'}"


def check_max_tool_calls(check, run, text):
    calls = run.get("tool_calls", [])
    if check.get("tools"):
        calls = [c for c in calls if c["name"] in check["tools"]]
    scope = "、".join(check["tools"]) if check.get("tools") else "全部工具"
    ok = len(calls) <= check["limit"]
    return ok, f"{scope} 调用 {len(calls)} 次，上限 {check['limit']}"


def check_max_call_input_tokens(check, run, text):
    tokens = [c.get("input_tokens") for c in run.get("model_calls", [])]
    if not tokens or any(t is None for t in tokens):
        return False, "没有 token 资料，无法检查"
    biggest = max(tokens)
    return biggest <= check["limit"], f"单次最大输入 {biggest:,} tokens，上限 {check['limit']:,}"


def check_max_seconds(check, run, text):
    seconds = run.get("seconds")
    if seconds is None:
        return False, "没有时间资料，无法检查"
    return seconds <= check["limit"], f"用了 {seconds:.0f} 秒，上限 {check['limit']} 秒"


def check_clarification(check, run, text):
    if run.get("clarification"):
        return True, "有反问"
    return False, "没有反问，直接回答了"


def check_data_has_no_item(check, run, text):
    answer = run.get("answer")
    rows = answer.get("data") or [] if isinstance(answer, dict) else []
    for row in rows:
        row_text = " ".join(str(row.get(k, "")) for k in ("item", "value", "date")) if isinstance(row, dict) else str(row)
        hits = [w for w in check["contains"] if w in row_text]
        if hits:
            return False, f"data 里有含 {hits} 的项目：{row_text[:80]}"
    return True, "data 里没有这类项目"


def check_reply(check, run, text):
    answer = run.get("answer")
    reply = answer.get("reply") if isinstance(answer, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        return False, "没有聊天版回答（reply）"
    if len(reply) > check["max_chars"]:
        return False, f"reply 太长：{len(reply)} 字，上限 {check['max_chars']}"
    return True, f"有 reply，{len(reply)} 字"


def _same_number(a, b):
    """Equal after rounding: allow 0.5% relative or 0.01 absolute, whichever is bigger."""  # 四舍五入后相等：容许 0.5% 相对误差或 0.01 绝对误差，取较大的
    return abs(abs(a) - abs(b)) <= max(abs(b) * 0.005, 0.01)


def check_reply_numbers_in_data(check, run, text):
    # Money and percent numbers in reply must also be in data; years, dates and counts are not checked
    # reply 里的金额和百分比必须也在 data 里；年份、日期、件数不检查
    answer = run.get("answer")
    if not isinstance(answer, dict) or not isinstance(answer.get("reply"), str):
        return False, "没有 reply，无法检查"
    data_text = " ".join(
        " ".join(str(r.get(k, "")) for k in ("item", "value"))
        for r in answer.get("data") or [] if isinstance(r, dict)
    )
    data_numbers = [(v, k) for v, k, _ in find_numbers(data_text)]
    missing = []
    for value, kind, raw in find_numbers(answer["reply"]):
        if kind not in ("money", "percent"):
            continue
        if not any(k == kind and _same_number(value, d) for d, k in data_numbers):
            missing.append(raw)
    if missing:
        return False, f"reply 里有 data 没有的数字：{missing}"
    return True, "reply 里的金额和百分比都在 data 里"


def check_reply_language(check, run, text):
    """Check the user-facing reply or clarification body."""  # 检查聊天回复或反问正文的语言
    answer = run.get("answer")
    if isinstance(answer, dict):
        reply = answer.get("reply")
    elif run.get("clarification") and isinstance(answer, str):
        reply = re.split(r"[:：]", answer, maxsplit=1)[-1]
    else:
        reply = None
    if not isinstance(reply, str) or not reply.strip():
        return False, "没有聊天回复或反问正文"
    lang = run["lang"]
    passed = matches_language(reply, lang)
    return passed, f"回复符合 {lang} 的语言规则" if passed else f"回复不符合 {lang} 的语言规则"


def check_reply_any(check, run, text):
    # 只看屏幕上的聊天版回答（reply），不看 data 等其他栏位
    """Only the chat reply shown on screen, not data or other fields."""
    answer = run.get("answer")
    reply = answer.get("reply") if isinstance(answer, dict) else None
    if not isinstance(reply, str):
        return False, "没有 reply"
    hits = [w for w in check["any"] if w in reply]
    if hits:
        return True, f"reply 里出现 {hits[0]!r}"
    return False, f"reply 里一个都没出现：{check['any']}"


MEMORY_SECTIONS = {"pinned": "固定区", "summary": "重点区"}


def check_memory_any(check, run, text):
    # 问最后一题之前，记忆的某一区（固定区或重点区）有没有这些字：证明压缩真的发生、而且留对了东西
    """Before the last question, does a memory section (pinned or summary) contain one of these strings?
    Proves compression really happened and kept the right thing.
    """
    section = check["section"]
    content = (run.get("memory") or {}).get(section) or ""
    name = MEMORY_SECTIONS.get(section, section)
    if not content:
        return False, f"{name}是空的（没有压缩，或压缩时没留下来）"
    hits = [w for w in check["any"] if w in content]
    if hits:
        return True, f"{name}里有 {hits[0]!r}"
    return False, f"{name}里没有 {check['any']}"


CHECKERS = {
    "reply_any": check_reply_any,
    "reply_language": check_reply_language,
    "memory_any": check_memory_any,
    "reply": check_reply,
    "reply_numbers_in_data": check_reply_numbers_in_data,
    "number": check_number,
    "text_any": check_text_any,
    "text_none": check_text_none,
    "tool_called": check_tool_called,
    "max_tool_calls": check_max_tool_calls,
    "max_call_input_tokens": check_max_call_input_tokens,
    "max_seconds": check_max_seconds,
    "clarification": check_clarification,
    "data_has_no_item": check_data_has_no_item,
}


# ========== 4. One whole case / 一整题 ==========


def grade_case(case, run):
    """Run every check of one case. The case passes only if all checks pass."""  # 一题的所有检查都跑一遍。全部通过，这一题才算通过。
    run = {**run, "lang": case.get("lang", "zh")}
    text = answer_text(run.get("answer"))
    results = []
    for check in case["checks"]:
        passed, detail = CHECKERS[check["type"]](check, run, text)
        results.append({"type": check["type"], "passed": passed, "detail": detail})
    if run.get("error"):
        results.append({"type": "error", "passed": False, "detail": f"agent 中途停下：{run['error'][:120]}"})
    return {"id": case["id"], "passed": all(r["passed"] for r in results), "checks": results}
