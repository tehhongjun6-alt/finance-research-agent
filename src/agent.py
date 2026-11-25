"""Agent 的核心：先规划，再执行工具 + while 循环。"""
import json
from datetime import date
from pathlib import Path

from config import MAX_STEPS
from llm import call_model
from planner import make_plan, print_plan
from tools import TOOLS, TOOL_FUNCTIONS

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.md").read_text(encoding="utf-8")


def build_system_prompt():
    # 用 replace 而不是 format：prompt 里如果有 { } 会让 format 出错
    return SYSTEM_PROMPT.replace("{today}", date.today().isoformat())


def run_tool(tool_call):
    """执行模型要求的一个工具。出错不崩溃，把错误交给模型。"""
    name = tool_call["function"]["name"]
    try:
        args = json.loads(tool_call["function"]["arguments"] or "{}")
        if name not in TOOL_FUNCTIONS:
            raise ValueError(f"没有这个工具: {name}")
        result = TOOL_FUNCTIONS[name](**args)
        content = json.dumps(result, ensure_ascii=False)
        print(f"  ✓ {name}({args})")
    except Exception as e:
        content = json.dumps({"error": str(e)}, ensure_ascii=False)
        print(f"  ✗ {name} 出错: {e}")

    return {
        "role": "tool",
        "tool_call_id": tool_call["id"],
        "content": content,
    }


def run_agent(question):
    # ---------- 阶段 1：规划 ----------
    print("\n[规划] 拆解问题...")
    plan = make_plan(question)

    if plan:
        print_plan(plan)
        if plan.get("needs_clarification"):
            return f"需要更多信息：{plan['clarification_question']}"

    user_content = question
    if plan:
        user_content += (
            "\n\n请按照下面的研究计划完成研究：\n"
            + json.dumps(plan, ensure_ascii=False, indent=2)
        )

    # ---------- 阶段 2：执行 ----------
    messages = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": user_content},
    ]

    step = 0
    while step < MAX_STEPS:
        step += 1
        print(f"\n[第 {step} 轮] 调用模型...")
        data = call_model(messages, TOOLS)
        choice = data["choices"][0]
        message = choice["message"]
        messages.append(message)

        if choice["finish_reason"] != "tool_calls":
            print(f"[第 {step} 轮] 模型认为已经够了，结束")
            return message["content"]

        print(f"[第 {step} 轮] 模型要调用 {len(message['tool_calls'])} 个工具：")
        for tool_call in message["tool_calls"]:
            messages.append(run_tool(tool_call))

    return f"超过 {MAX_STEPS} 轮上限，强制停止。"