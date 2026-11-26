"""4a argument validation: before running a tool, check the model's arguments against the tool's schema. / 4a 参数校验：执行工具之前，按工具的 schema 检查模型给的参数。

Different from planner.py's validate_plan: / 和 planner.py 的 validate_plan 不同：
- validate_plan checks the "plan" (only whether tool names exist) / - validate_plan 检查的是"计划"（只看工具名存不存在）
- validate_args checks "every actual tool call" (type, required, enum, range, date format) / - validate_args 检查的是"每一次真正的工具调用"（类型、必填、enum、范围、日期格式）
"""
import re
from datetime import date

from tools import TOOLS

# Tool name -> parameter schema, read straight from TOOLS rather than kept as a separate copy / 工具名 → 参数 schema，直接从 TOOLS 读，不另外维护一份
SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}

# JSON Schema type -> Python type / JSON Schema 的类型 → Python 的类型
JSON_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def check_value(name, value, spec):
    """Check one argument value; returns a list of errors (empty list = OK)."""  # 检查单个参数值，返回错误列表（空列表 = 没问题）。
    expected = spec.get("type")
    if expected:
        python_type = JSON_TYPES[expected]
        # In Python True also counts as int, so exclude it explicitly / Python 里 True 也算 int，要特别排除
        is_bool_as_number = expected in ("integer", "number") and isinstance(value, bool)
        if not isinstance(value, python_type) or is_bool_as_number:
            # Wrong type makes the remaining checks pointless; return now / 类型都不对，后面的检查没有意义，直接返回
            return [f"参数 {name} 应该是 {expected}，收到的是 {type(value).__name__}: {value!r}"]

    errors = []

    if "enum" in spec and value not in spec["enum"]:
        errors.append(f"参数 {name} 只能是 {spec['enum']} 其中之一，收到 {value!r}")

    if "minimum" in spec and value < spec["minimum"]:
        errors.append(f"参数 {name} 不能小于 {spec['minimum']}，收到 {value}")

    if "maximum" in spec and value > spec["maximum"]:
        errors.append(f"参数 {name} 不能大于 {spec['maximum']}，收到 {value}")

    if spec.get("format") == "date":
        try:
            if not DATE_PATTERN.match(value):
                raise ValueError
            date.fromisoformat(value)  # Then check the date really exists, e.g. 2025-02-30 doesn't / 再检查日期是否真的存在，例如 2025-02-30 不存在
        except ValueError:
            errors.append(f"参数 {name} 必须是存在的日期，格式 YYYY-MM-DD，收到 {value!r}")

    if expected == "array" and "items" in spec:
        for i, item in enumerate(value):
            errors += check_value(f"{name}[{i}]", item, spec["items"])

    return errors


def validate_args(tool_name, args):
    """Check all arguments of one tool call; returns a list of errors (empty list = OK to run)."""  # 检查一次工具调用的全部参数，返回错误列表（空列表 = 可以执行）。
    schema = SCHEMAS.get(tool_name)
    if schema is None:
        return [f"没有这个工具: {tool_name}，可用工具: {sorted(SCHEMAS)}"]

    if not isinstance(args, dict):
        return [f"参数必须是 JSON 对象，收到 {type(args).__name__}"]

    properties = schema.get("properties", {})
    errors = []

    for required_name in schema.get("required", []):
        if required_name not in args:
            errors.append(f"缺少必填参数 {required_name}")

    for name, value in args.items():
        if name not in properties:
            errors.append(f"没有参数 {name}，可用参数: {list(properties) or '无'}")
            continue
        errors += check_value(name, value, properties[name])

    return errors
