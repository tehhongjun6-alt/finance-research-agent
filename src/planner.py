# 规划器：在动手查数据之前，先让模型把问题拆成研究计划（结构化 JSON）。
"""Planner: before fetching any data, have the model break the question into a research plan (structured JSON)."""
import json
from datetime import date
from pathlib import Path

from llm import call_model
from tools import TOOLS, TOOL_FUNCTIONS
from tracing import observe

PLANNER_PROMPT = (Path(__file__).parent / "prompts" / "planner.md").read_text(encoding="utf-8")
CLARIFICATION_LANGUAGE_RULE = {
    "zh": "无论用户用什么语言提问，clarification_question 必须用中文。",
    "en": "Regardless of the language of the question, write clarification_question in English.",
}


CLARIFICATION_PREFIX = {"zh": "需要更多信息：", "en": "Need more information: "}


def is_clarification(text):
    """Recognize the current prefixes and the prefix used by older Chinese logs."""  # 识别两种语言的前缀及旧中文记录
    return isinstance(text, str) and text.startswith((
        CLARIFICATION_PREFIX["zh"].rstrip("："), CLARIFICATION_PREFIX["en"].rstrip(),
    ))


def tool_list_text():
    # 从 TOOLS 自动生成工具清单（含参数），加了新工具 planner 也会知道。
    """Build the tool list (with parameters) from TOOLS automatically, so the planner knows about new tools."""
    lines = []
    for t in TOOLS:
        fn = t["function"]
        props = fn["parameters"].get("properties", {})
        required = fn["parameters"].get("required", [])

        params = []
        for name, spec in props.items():
            mark = "" if name in required else "?"   # ? marks optional / ? 表示选填
            params.append(f"{name}{mark}: {spec.get('type', 'any')}")

        lines.append(f"- {fn['name']}({', '.join(params)}): {fn['description']}")
    return "\n".join(lines)


def parse_json(text):
    """The model sometimes wraps JSON in ```json ... ```; strip it before parsing."""  # 模型有时会把 JSON 包在 ```json ... ``` 里，先去掉再解析。
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


def validate_plan(plan):
    """Hand-written validation: check the model's JSON has the shape we want."""  # 手写校验：检查模型给的 JSON 是不是我们要的形状。
    if not isinstance(plan, dict):
        raise ValueError("计划不是 JSON 对象")
    if not isinstance(plan.get("goal"), str):
        raise ValueError("缺少 goal")

    if plan.get("needs_clarification"):
        if not plan.get("clarification_question"):
            raise ValueError("需要澄清，但没有写 clarification_question")
        return plan

    sub_questions = plan.get("sub_questions")
    if not isinstance(sub_questions, list) or not sub_questions:
        raise ValueError("sub_questions 必须是非空列表")

    for sq in sub_questions:
        if not isinstance(sq, dict) or not isinstance(sq.get("question"), str):
            raise ValueError(f"子问题格式不对: {sq}")
        tools = sq.get("tools", [])
        unknown = [t for t in tools if t not in TOOL_FUNCTIONS]
        if unknown:
            # The model made up a tool that doesn't exist: drop it, but don't throw away the whole plan / 模型编了不存在的工具：去掉它，但不让整个计划作废
            print(f"  ⚠ 计划里有不存在的工具，已移除: {unknown}")
            sq["tools"] = [t for t in tools if t in TOOL_FUNCTIONS]

    return plan


@observe(as_type="chain", name="planner")
def make_plan(question, history_text="", lang="zh"):
    # history_text：短期记忆转成的文字（memory.to_text()），用来补完整"那利润呢？"这类追问。
    """history_text: short-term memory as text (memory.to_text()), used to complete follow-ups like "那利润呢？"."""
    prompt = (
        PLANNER_PROMPT
        .replace("{today}", date.today().isoformat())
        .replace("{tool_list}", tool_list_text())
        .replace("{language_rule}", CLARIFICATION_LANGUAGE_RULE[lang])
        .replace("{history}", history_text or "（没有之前的对话）")
    )
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": question},
    ]
    # No tools passed: the planning phase can only think, not fetch / 不传 tools：规划阶段只能想，不能查
    data = call_model(messages, response_format={"type": "json_object"})
    text = data["choices"][0]["message"]["content"]

    try:
        return validate_plan(parse_json(text))
    except (json.JSONDecodeError, ValueError) as e:
        # A planning failure is not fatal: skip planning and the agent still works / 规划失败不致命：跳过规划，agent 照样能工作
        print(f"  ⚠ 计划解析失败，跳过规划直接执行: {e}")
        return None


def print_plan(plan):
    print(f"  目标: {plan['goal']}")
    for sq in plan.get("sub_questions", []):
        tools = ", ".join(sq.get("tools", [])) or "无"
        deps = sq.get("depends_on") or []
        dep_text = f"  (依赖: {deps})" if deps else ""
        print(f"  {sq.get('id', '?')}. {sq['question']}  [工具: {tools}]{dep_text}")