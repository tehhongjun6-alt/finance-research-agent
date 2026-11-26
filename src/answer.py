"""4b 结构化输出：规定最终答案的格式、检查格式、再整理成人看的文字。

和 validation.py 是同一个套路：
- validation.py 检查模型交给"工具"的参数
- answer.py     检查模型交给"用户"的答案

三个函数：
1. parse_answer(text)   把模型的回复（文字）转成 Python 字典
2. check_answer(obj)    检查栏位齐不齐、类型对不对
3. render_answer(obj)   整理成人看的文字（解释那一区标"未核实"）
"""
import json

# ========== 答案格式 ==========
# 放进 system prompt 给模型看的说明（之后在 agent / system.md 里使用）
ANSWER_FORMAT_TEXT = """最终答案必须是一个 JSON 对象，格式如下：
{
  "answer": "一两句话直接回答问题",
  "data": [
    {"item": "数据名称", "value": "数值和单位", "date": "数据日期", "source": "FRED / SEC / BNM / Alpha Vantage", "url": "连结，没有就写空字符串"}
  ],
  "explanation": ["你自己补充的解释，没有就给空列表"],
  "limitations": ["数据的限制，例如日期、没查到的部分"]
}
规则：
- data 里只能放工具返回的数字，不能凭记忆。
- 凭知识补充的背景说明，一律放在 explanation。"""

# 顶层栏位 → 应该是什么类型
TOP_FIELDS = {
    "answer": str,
    "data": list,
    "explanation": list,
    "limitations": list,
}

# data 里每一笔必须有的栏位（url 可以是空字符串）
DATA_FIELDS = ["item", "value", "date", "source", "url"]


# ========== 1. 解析 ==========
def parse_answer(text):
    """把模型的回复转成字典。返回 (字典, 错误列表)。"""
    text = (text or "").strip()

    # 有些模型会包一层 ```json ... ```，先拆掉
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


# ========== 2. 检查 ==========
def check_answer(obj):
    """检查答案格式，返回错误列表（空列表 = 合格）。"""
    errors = []

    # 顶层栏位：有没有、类型对不对
    for field, expected in TOP_FIELDS.items():
        if field not in obj:
            errors.append(f"缺少栏位 {field}")
        elif not isinstance(obj[field], expected):
            errors.append(f"栏位 {field} 应该是 {expected.__name__}，收到 {type(obj[field]).__name__}")

    if isinstance(obj.get("answer"), str) and not obj["answer"].strip():
        errors.append("answer 不能是空的")

    # data 里的每一笔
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
            # url 可以空，其余不能空
            for field in ["item", "value", "date", "source"]:
                if isinstance(row.get(field), str) and not row[field].strip():
                    errors.append(f"data[{i}].{field} 不能是空的")

    # explanation、limitations 里每一项都要是文字
    for field in ["explanation", "limitations"]:
        if isinstance(obj.get(field), list):
            for i, item in enumerate(obj[field]):
                if not isinstance(item, str):
                    errors.append(f"{field}[{i}] 应该是文字")

    return errors


# ========== 3. 显示 ==========
def render_answer(obj):
    """把合格的答案整理成人看的文字。"""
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
