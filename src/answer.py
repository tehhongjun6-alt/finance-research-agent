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
  "answer": "一两句话直接回答问题",
  "data": [
    {"item": "数据名称", "value": "数值和单位", "date": "数据日期", "source": "FRED / SEC / BNM / Twelve Data", "url": "连结，没有就写空字符串"}
  ],
  "explanation": ["你自己补充的解释，没有就给空列表"],
  "limitations": ["数据的限制，例如日期、没查到的部分"]
}
规则：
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
    "answer": str,
    "data": list,
    "explanation": list,
    "limitations": list,
}

MAX_VALUE_CHARS = 40  # data.value holds only a number and unit; too long means the model stuffed a description in / data.value 只放数值和单位，太长代表模型把描述塞进来了

# Numbers checked in explanation: with a decimal point or % (e.g. 125.53, -14%); / explanation 里要检查的数字：有小数点的、或带 % 的（例如 125.53、-14%）；
# integers like years, dates or "3 份文件" are not checked / 年份、日期、"3 份文件"这种整数不检查
NUMBER_RE = re.compile(r"\d[\d,]*\.\d+%?|\d+%")

LABEL_BEFORE_RE = re.compile(r"(附件|Item|Exhibit|EX-)\s*$", re.IGNORECASE)

# Required fields of each data item (url may be an empty string) / data 里每一笔必须有的栏位（url 可以是空字符串）
DATA_FIELDS = ["item", "value", "date", "source", "url"]


DATA_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _to_float(text):
    return float(text.replace(",", "").rstrip("%"))


def _is_supported(n, data_numbers):
    """Is number n (as written) in data, allowing rounding and sign? e.g. 5.5 = 5.50, 4.69 ~ 4.6853, 14.01% ~ -14.01%."""  # data 里有没有这个数字（容许四舍五入和正负号）
    value = _to_float(n)
    digits = n.rstrip("%").split(".")
    tol = 0.5 * 10 ** -len(digits[1]) if len(digits) > 1 else 0.5
    return any(abs(abs(d) - abs(value)) <= tol + 1e-9 for d in data_numbers)


def unsupported_numbers(obj):
    """Numbers in explanation that are not in data: {explanation index: [numbers]}."""  # explanation 里不在 data 的数字：{第几项: [数字]}
    if not (isinstance(obj.get("data"), list) and isinstance(obj.get("explanation"), list)):
        return {}
    data_text = " ".join(
        f"{r.get('item', '')} {r.get('value', '')} {r.get('date', '')}"
        for r in obj["data"] if isinstance(r, dict)
    )
    data_numbers = [_to_float(m.group()) for m in DATA_NUMBER_RE.finditer(data_text)]
    result = {}
    for i, item in enumerate(obj["explanation"]):
        if not isinstance(item, str):
            continue
        missing = []
        for m in NUMBER_RE.finditer(item):
            if LABEL_BEFORE_RE.search(item[:m.start()]):  # "附件 99.1" and "Item 5.02" are identifiers, not data / "附件 99.1"、"Item 5.02" 是编号，不是数据
                continue
            if not _is_supported(m.group(), data_numbers):
                missing.append(m.group())
        if missing:
            result[i] = missing
    return result


def repair_answer(obj):
    """Fix small problems in code instead of asking the model to rewrite (a rewrite costs 20-30 s).

    - data item without url: fill in an empty string
    - explanation sentence with numbers not in data: drop that sentence (explanation is the unverified section)
    Returns a list of notes on what was changed.
    """  # 用程序修小问题，不退回重写（重写一次要 20 到 30 秒）：补空的 url；删掉含 data 没有数字的补充说明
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
def check_answer(obj):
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

    return errors


# ========== 3. Display / 显示 ==========
def render_answer(obj):
    """Render a valid answer as readable text."""  # 把合格的答案整理成人看的文字。
    lines = ["答案：" + obj["answer"], ""]

    lines.append("📊 数据（来自工具）")
    if obj["data"]:
        for row in obj["data"]:
            line = f"- {row['item']}：{row['value']}（{row['date']}，{row['source']}）"
            if row["url"]:
                line += f"\n  {row['url']}"
            lines.append(line)
    else:
        lines.append("- 无")

    if obj["explanation"]:
        lines += ["", "💬 模型补充说明（未经工具核实，请自行判断）"]
        lines += [f"- {x}" for x in obj["explanation"]]

    if obj["limitations"]:
        lines += ["", "⚠ 数据限制"]
        lines += [f"- {x}" for x in obj["limitations"]]

    return "\n".join(lines)
