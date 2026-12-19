"""4b structured output: define the final answer format, check it, and render it as readable text. / 4b 结构化输出：规定最终答案的格式、检查格式、再整理成人看的文字。

Same pattern as validation.py: / 和 validation.py 是同一个套路：
- validation.py checks the arguments the model gives to "tools" / validation.py 检查模型交给"工具"的参数
- answer.py     checks the answer the model gives to "the user" / answer.py 检查模型交给"用户"的答案

Three functions: / 三个函数：
1. parse_answer(text)   turn the model's reply (text) into a Python dict / 把模型的回复（文字）转成 Python 字典
2. check_answer(obj)    check fields are present and of the right type / 检查栏位齐不齐、类型对不对
3. render_answer(obj)   render as readable text (the explanation section is marked unverified) / 整理成人看的文字（解释那一区标"未核实"）
"""
import json
import re

# ========== Answer format / 答案格式 ==========
# Instructions for the model, placed in the system prompt (used by agent / system.md) / 放进 system prompt 给模型看的说明（之后在 agent / system.md 里使用）
ANSWER_FORMAT_TEXT = """最终答案必须是一个 JSON 对象，格式如下：
{
  "reply": "用聊天的语气回答用户，不超过 200 字",
  "answer": "一两句话的正式结论",
  "data": [
    {"item": "数据名称", "value": "数值和单位", "date": "数据日期", "source": "FRED / SEC / BNM / Twelve Data", "url": "连结，没有就写空字符串"}
  ],
  "explanation": ["你自己补充的解释，没有就给空列表"],
  "limitations": ["数据的限制，例如日期、没查到的部分"]
}
规则：
- reply 是用户在屏幕上看到的回答：用自然的口语，像跟朋友讨论一样。先直接回答，再补一两句重点或背景；不要列点、不要标题、不要"根据数据显示"这种报告腔。
- reply 里的数字必须已经在 data 里，而且写法一样（data 写 2.75%，reply 也写 2.75%）；data 里没有的数字会被程序连同那一句删掉。
- 打招呼、问概念、讨论原因时，data 可以是空列表，reply 直接用讲的回答。
- answer 照样要写：一两句话的正式结论，给总结报告和 PPT 用。
- data 里只能放工具返回的数字，不能凭记忆。由工具数字算出来的（涨跌幅、差额）也放进 data，source 写"由 XX 计算"。
- data 的 value 只放数值和单位，例如 "125.53 美元"、"-14.01%"，不超过 40 个字；说明写在 item。
- 文件里的事件也算数据：item 写文件和事件，例如 "8-K Item 5.02 CEO 辞任"，value 写最短的结果，例如 "辞任，即时生效"。
- explanation 只放推论和一般知识，尽量不写数字。一定要引用数字时，那个数字必须已经在 data 里；data 里没有的数字（包括自己算的、凭记忆的）会被程序连同那一句一起删掉。
- 简短：只放回答问题需要的东西。
  - answer 不超过 100 字。
  - data 最多 8 项，只放 answer 用到的数字；走势题放起点、终点、最高、最低等关键点，不要逐年列出。
  - explanation、limitations 各最多 3 项，每项一句话；不重复 answer 已经说过的话，没有就给空列表。"""

# Top-level field -> expected type / 顶层栏位 → 应该是什么类型
TOP_FIELDS = {
    "reply": str,
    "answer": str,
    "data": list,
    "explanation": list,
    "limitations": list,
}

MAX_VALUE_CHARS = 40  # data.value holds only a number and unit; too long means the model stuffed a description in / data.value 只放数值和单位，太长代表模型把描述塞进来了
MAX_REPLY_CHARS = 200  # reply is read on screen like a chat message / reply 是在屏幕上像聊天一样读的

# Numbers checked in explanation: with a decimal point or % (e.g. 125.53, -14%); / explanation 里要检查的数字：有小数点的、或带 % 的（例如 125.53、-14%）；
# integers like years, dates or "3 份文件" are not checked / 年份、日期、"3 份文件"这种整数不检查
NUMBER_RE = re.compile(r"\d[\d,]*\.\d+%?|\d+%")

# Numbers checked in reply: the above, plus integers with a money or rate unit (e.g. 3910 亿, 25 个基点); / reply 里要检查的数字：上面那些，再加上带金额或利率单位的整数（例如 3910 亿、25 个基点）；
# years, dates and counts are still not checked / 年份、日期、件数一样不检查
REPLY_NUMBER_RE = re.compile(
    r"\d[\d,]*\.\d+%?|\d+%|\d[\d,]*(?=\s*(?:个?基点|个?百分点|万亿|兆|亿|万|美元|令吉|trillion|billion|million))"
)
BASIS_POINT_RE = re.compile(r"\s*个?基点")

# Split reply into sentences, keeping the punctuation / 把 reply 切成句子，保留标点
SENTENCE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;\n]*")

LABEL_BEFORE_RE = re.compile(r"(附件|Item|Exhibit|EX-)\s*$", re.IGNORECASE)

# Required fields of each data item (url may be an empty string) / data 里每一笔必须有的栏位（url 可以是空字符串）
DATA_FIELDS = ["item", "value", "date", "source", "url"]


DATA_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


# Unit after a number -> multiplier. 万亿 must come before 万 and 亿 / 数字后面的单位 → 倍数。万亿 要排在 万、亿 前面
UNIT_RE = re.compile(r"\s*(万亿|兆|trillion|billion|million|亿|万)", re.IGNORECASE)
UNIT_MULTIPLIER = {"万亿": 1e12, "兆": 1e12, "trillion": 1e12, "billion": 1e9, "million": 1e6, "亿": 1e8, "万": 1e4}


def _unit_multiplier(text, end):
    """Multiplier of the unit written right after position end in text (1 if none)."""  # text 里 end 位置后面紧接的单位的倍数（没有就是 1）
    m = UNIT_RE.match(text, end)
    return UNIT_MULTIPLIER[m.group(1).lower()] if m else 1


def _to_float(text):
    return float(text.replace(",", "").rstrip("%"))


def _is_supported(n, data_numbers, multiplier=1):
    # data 里有没有这个数字（容许四舍五入和正负号）。multiplier：n 后面的单位倍数，
    # 例如 1.02 万亿 = 1.02e12，要和 data 里换算后的 10,170.11 亿 = 1.017e12 比（四舍五入的误差也跟着放大）。
    """Is number n (as written) in data, allowing rounding and sign? e.g. 5.5 = 5.50, 4.69 ~ 4.6853, 14.01% ~ -14.01%.

    multiplier: the unit written after n, so 1.02 万亿 (1.02e12) is compared with 10,170.11 亿 (1.017e12);
    the rounding tolerance scales with it.
    """
    value = _to_float(n) * multiplier
    digits = n.rstrip("%").split(".")
    tol = (0.5 * 10 ** -len(digits[1]) if len(digits) > 1 else 0.5) * multiplier
    return any(abs(abs(d) - abs(value)) <= tol + 1e-9 * multiplier for d in data_numbers)


def _data_numbers(obj):
    """Every number written in data (item, value, date)."""  # data 里写到的所有数字（item、value、date）
    if not isinstance(obj.get("data"), list):
        return None
    data_text = " ".join(
        f"{r.get('item', '')} {r.get('value', '')} {r.get('date', '')}"
        for r in obj["data"] if isinstance(r, dict)
    )
    numbers = []
    for m in DATA_NUMBER_RE.finditer(data_text):
        value = _to_float(m.group())
        numbers.append(value)
        mult = _unit_multiplier(data_text, m.end())
        if mult != 1:  # Also keep the number in full size, so "1.02 万亿" can match "10,170.11 亿" / 同时记下换算后的完整大小
            numbers.append(value * mult)
    return numbers


def _missing_numbers(text, data_numbers, pattern):
    """Numbers in text (found by pattern) that are not in data."""  # 文字里（用 pattern 找到的）不在 data 的数字
    missing = []
    for m in pattern.finditer(text):
        if LABEL_BEFORE_RE.search(text[:m.start()]):  # "附件 99.1" and "Item 5.02" are identifiers, not data / "附件 99.1"、"Item 5.02" 是编号，不是数据
            continue
        n = m.group()
        if _is_supported(n, data_numbers) or _is_supported(n, data_numbers, _unit_multiplier(text, m.end())):
            continue
        # 25 基点 = 0.25 个百分点: data may write it either way / 25 基点 = 0.25 个百分点：data 两种写法都可能
        if BASIS_POINT_RE.match(text, m.end()) and _is_supported(f"{_to_float(n) / 100:.4f}", data_numbers):
            continue
        missing.append(n)
    return missing


def unsupported_numbers(obj):
    """Numbers in explanation that are not in data: {explanation index: [numbers]}."""  # explanation 里不在 data 的数字：{第几项: [数字]}
    data_numbers = _data_numbers(obj)
    if data_numbers is None or not isinstance(obj.get("explanation"), list):
        return {}
    result = {}
    for i, item in enumerate(obj["explanation"]):
        if isinstance(item, str) and (missing := _missing_numbers(item, data_numbers, NUMBER_RE)):
            result[i] = missing
    return result


def unsupported_reply_numbers(obj):
    """Sentences of reply with numbers not in data: [(sentence, [numbers])]."""  # reply 里含有 data 没有的数字的句子：[(句子, [数字])]
    data_numbers = _data_numbers(obj)
    reply = obj.get("reply")
    if data_numbers is None or not isinstance(reply, str):
        return []
    if reply.strip() == str(obj.get("answer", "")).strip():  # reply copied from answer: same standard as answer, not checked / reply 是照抄 answer：和 answer 同一标准，不检查
        return []
    result = []
    for m in SENTENCE_RE.finditer(reply):
        if missing := _missing_numbers(m.group(), data_numbers, REPLY_NUMBER_RE):
            result.append((m.group(), missing))
    return result


def repair_answer(obj):
    """Fix small problems in code instead of asking the model to rewrite (a rewrite costs 20-30 s).

    - data item without url: fill in an empty string
    - explanation sentence with numbers not in data: drop that sentence (explanation is the unverified section)
    - reply missing: use answer
    - reply sentence with numbers not in data: drop that sentence; if nothing is left, use answer
    Returns a list of notes on what was changed.
    """  # 用程序修小问题，不退回重写（重写一次要 20 到 30 秒）：补空的 url；删掉含 data 没有数字的补充说明；没有 reply 就用 answer；删掉 reply 里含 data 没有数字的句子
    notes = []
    if isinstance(obj.get("data"), list):
        for i, row in enumerate(obj["data"]):
            if isinstance(row, dict) and "url" not in row:
                row["url"] = ""
                notes.append(f"data[{i}] 没有 url，补上空字符串")
    bad = unsupported_numbers(obj)
    if bad:
        obj["explanation"] = [x for i, x in enumerate(obj["explanation"]) if i not in bad]
        for i, missing in bad.items():
            notes.append(f"删掉 explanation[{i}]：数字 {missing} 不在 data 里")

    has_answer = isinstance(obj.get("answer"), str) and obj["answer"].strip()
    if not (isinstance(obj.get("reply"), str) and obj["reply"].strip()) and has_answer:
        obj["reply"] = obj["answer"]
        notes.append("没有 reply，用 answer 代替")
    bad_sentences = unsupported_reply_numbers(obj)
    if bad_sentences:
        for sentence, missing in bad_sentences:
            obj["reply"] = obj["reply"].replace(sentence, "", 1)
            notes.append(f"删掉 reply 的一句：数字 {missing} 不在 data 里")
        obj["reply"] = obj["reply"].strip()
        if not obj["reply"] and has_answer:
            obj["reply"] = obj["answer"]
            notes.append("reply 删完是空的，用 answer 代替")

    # reply too long: drop whole sentences from the end; keep at least the first sentence
    # reply 太长：从最后一句开始整句删掉；至少留第一句
    reply = obj.get("reply")
    if isinstance(reply, str) and len(reply) > MAX_REPLY_CHARS:
        sentences = [m.group() for m in SENTENCE_RE.finditer(reply)]
        while len(sentences) > 1 and len("".join(sentences).strip()) > MAX_REPLY_CHARS:
            sentences.pop()
        trimmed = "".join(sentences).strip()
        if trimmed.endswith(("；", ";", "，", ",")):  # Cut after a clause: end it as a full sentence / 删在分句后面：改成句号收尾
            trimmed = trimmed[:-1] + "。"
        if len(trimmed) < len(reply):
            obj["reply"] = trimmed
            notes.append(f"reply 太长（{len(reply)} 字），删掉后面几句，剩 {len(trimmed)} 字")
    return notes


# ========== 1. Parse / 解析 ==========
def parse_answer(text):
    """Turn the model's reply into a dict. Returns (dict, list of errors)."""  # 把模型的回复转成字典。返回 (字典, 错误列表)。
    text = (text or "").strip()

    # Some models wrap it in ```json ... ```; strip that first / 有些模型会包一层 ```json ... ```，先拆掉
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        return None, [f"答案不是合法的 JSON: {e}"]

    if not isinstance(obj, dict):
        return None, [f"答案必须是 JSON 对象，收到 {type(obj).__name__}"]

    return obj, []


# ========== 2. Check / 检查 ==========
LANGUAGE_URL_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*://|www\.)[^\s<>\"'()\[\]。，！？；、]+", re.IGNORECASE)
HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f\U00030000-\U000323af]")
ENGLISH_LETTER_RE = re.compile(r"[A-Za-z]")
LANGUAGE_ERROR_TEXT = {
    "zh": "{field} 必须用中文，请用中文重写完整的 JSON。",
    "en": "{field} must be in English. Rewrite the complete JSON in English.",
}


class AnswerLanguageError(str):
    """A language mismatch that can be identified without reading the error text."""  # 无需解析错误提示即可识别的语言错误


def matches_language(text, lang):
    """Check the Han character share among Han characters and English letters."""  # 检查汉字占汉字和英文字母总数的比例
    text = LANGUAGE_URL_RE.sub("", text)
    chinese = len(HAN_RE.findall(text))
    total = chinese + len(ENGLISH_LETTER_RE.findall(text))
    if total < 5:
        return True
    if lang == "en":
        return chinese * 100 < total * 5
    return chinese * 100 > total * 30


def check_answer(obj, lang="zh"):
    """Check the answer format; returns a list of errors (empty list = valid)."""  # 检查答案格式，返回错误列表（空列表 = 合格）。
    errors = []

    # Top-level fields: present and of the right type / 顶层栏位：有没有、类型对不对
    for field, expected in TOP_FIELDS.items():
        if field not in obj:
            errors.append(f"缺少栏位 {field}")
        elif not isinstance(obj[field], expected):
            errors.append(f"栏位 {field} 应该是 {expected.__name__}，收到 {type(obj[field]).__name__}")

    if isinstance(obj.get("answer"), str) and not obj["answer"].strip():
        errors.append("answer 不能是空的")

    if isinstance(obj.get("reply"), str):
        if not obj["reply"].strip():
            errors.append("reply 不能是空的")
        elif len(obj["reply"]) > MAX_REPLY_CHARS:
            errors.append(f"reply 太长（{len(obj['reply'])} 字）：不超过 {MAX_REPLY_CHARS} 字，细节放 data 和 explanation")
    for sentence, missing in unsupported_reply_numbers(obj):
        errors.append(f"reply 里的数字 {missing} 不在 data 里：先把数字放进 data，或删掉这句「{sentence.strip()[:40]}」")

    # Each item in data / data 里的每一笔
    if isinstance(obj.get("data"), list):
        for i, row in enumerate(obj["data"]):
            if not isinstance(row, dict):
                errors.append(f"data[{i}] 应该是对象")
                continue
            for field in DATA_FIELDS:
                if field not in row:
                    errors.append(f"data[{i}] 缺少 {field}")
                elif not isinstance(row[field], str):
                    errors.append(f"data[{i}].{field} 应该是文字")
            # url may be empty; the others may not / url 可以空，其余不能空
            for field in ["item", "value", "date", "source"]:
                if isinstance(row.get(field), str) and not row[field].strip():
                    errors.append(f"data[{i}].{field} 不能是空的")

    # data.value must not be too long / data.value 不能太长
    if isinstance(obj.get("data"), list):
        for i, row in enumerate(obj["data"]):
            v = row.get("value") if isinstance(row, dict) else None
            if isinstance(v, str) and len(v) > MAX_VALUE_CHARS:
                errors.append(f"data[{i}].value 太长（{len(v)} 字）：value 只放数值和单位，说明写在 item")

    # Numbers in explanation must appear in data first (#8: facts from tools must not sit only in the "unverified" section)
    # explanation 里的数字必须先出现在 data（#8：工具查到的事实不能只放在"未核实"区）
    for i, missing in unsupported_numbers(obj).items():
        errors.append(f"explanation[{i}] 里的数字 {missing} 不在 data 里："
                      "工具查到或算出来的数字要先放进 data，不确定的就删掉")

    # Every item in explanation and limitations must be text / explanation、limitations 里每一项都要是文字
    for field in ["explanation", "limitations"]:
        if isinstance(obj.get(field), list):
            for i, item in enumerate(obj[field]):
                if not isinstance(item, str):
                    errors.append(f"{field}[{i}] 应该是文字")

    for field in ("reply", "answer"):
        text = obj.get(field)
        if isinstance(text, str) and not matches_language(text, lang):
            errors.append(AnswerLanguageError(LANGUAGE_ERROR_TEXT[lang].format(field=field)))

    return errors


# ========== 3. Display / 显示 ==========
ANSWER_DISPLAY = {
    "zh": {
        "answer": "答案：",
        "data": "📊 数据（来自工具）",
        "row": "- {item}：{value}（{date}，{source}）",
        "empty": "- 无",
        "explanation": "💬 模型补充说明（未经工具核实，请自行判断）",
        "limitations": "⚠ 数据限制",
    },
    "en": {
        "answer": "Answer: ",
        "data": "📊 Data (from tools)",
        "row": "- {item}: {value} ({date}, {source})",
        "empty": "- None",
        "explanation": "💬 Model commentary (not verified by tools; use your judgment)",
        "limitations": "⚠ Data limitations",
    },
}


def render_answer(obj, lang="zh"):
    """Render a valid answer as readable text in the selected language."""  # 用选定语言整理出可读的答案。
    labels = ANSWER_DISPLAY[lang]
    lines = []
    reply = obj.get("reply", "")
    if reply and reply.strip() != obj["answer"].strip():
        lines += [reply, ""]
    lines += [labels["answer"] + obj["answer"], ""]

    lines.append(labels["data"])
    if obj["data"]:
        for row in obj["data"]:
            line = labels["row"].format(**row)
            if row["url"]:
                line += f"\n  {row['url']}"
            lines.append(line)
    else:
        lines.append(labels["empty"])

    if obj["explanation"]:
        lines += ["", labels["explanation"]]
        lines += [f"- {x}" for x in obj["explanation"]]

    if obj["limitations"]:
        lines += ["", labels["limitations"]]
        lines += [f"- {x}" for x in obj["limitations"]]

    return "\n".join(lines)
