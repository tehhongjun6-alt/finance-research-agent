"""Conversation summary report: turn one conversation (one file in logs/) into a Markdown report. / 对话总结报告：把一次对话（logs/ 里的一个文件）整理成 Markdown 报告。

Division of work (same principle as 4b: the model never re-copies numbers): / 分工（和 4b 同一个原则：数字不让模型重新抄）：
- Code assembles directly: questions asked, data table, source links, limitations / - 程序直接整理：问过的问题、数据表、来源连结、数据限制
- The model only writes: the key takeaways (a few points) / - 模型只写：重点归纳（几条要点）

Usage: / 用法：
    path = make_report("logs/2026-11-26_161153.jsonl")   # -> reports/2026-11-26_161153_总结.md
"""
import json
import re
from pathlib import Path

from llm import call_model
from planner import parse_json

REPORT_DIR = Path(__file__).resolve().parent.parent / "reports"

POINTS_PROMPT = """你是金融研究助手。下面是用户和助手的一段对话，每一题都有助手的结论和工具查到的数据。
请把整段对话归纳成 3～6 条重点，给之后回头看的人一眼看懂"这次聊了什么、得到什么结论"。

规则：
- 只根据下面给的内容写，不要加入新的数字或新的事实。
- 引用数字时，要和下面的数据完全一致，并写上日期。
- 每条一两句话，不提供投资建议。
- 只输出 JSON：{"title": "报告标题（15 字以内）", "points": ["重点1", "重点2"]}

对话内容：
"""


# ========== 1. Read the log / 读记录 ==========
# Greetings and thanks don't count as a question; the report, slides and PPT all skip them / 打招呼、道谢这类话不算"一题"，报告、简报、PPT 都跳过
SMALL_TALK = {
    "你好", "您好", "嗨", "哈喽", "早安", "午安", "晚安", "早上好", "下午好", "晚上好",
    "谢谢", "多谢", "感谢", "谢啦", "谢谢你", "好的", "好", "ok", "okay", "收到", "明白", "了解",
    "再见", "拜拜", "hi", "hello", "hey", "thanks", "thank you", "bye",
}
CLARIFY_PREFIX = "需要更多信息"  # Prefix the agent uses when asking the user back (see agent.py) / agent 反问用户时的开头（见 agent.py）


def is_small_talk(question):
    """After removing punctuation and spaces, the whole message is just a greeting or thanks."""  # 去掉标点和空白后，整句只是打招呼或道谢。
    q = re.sub(r"[\s\W_]+", " ", question.lower()).strip()
    return q in SMALL_TALK


def load_log(path):
    """Read a .jsonl in logs/, one line per turn. Skips: / 读 logs/ 里的 .jsonl，一行一轮。跳过：
    - Failed questions (answer is None) / - 出错的题（answer 是 None）
    - Greetings and thanks ("你好", "谢谢") / - 打招呼、道谢（"你好""谢谢"）
    - Turns where the agent asked back ("需要更多信息：请问是哪家公司？"); the turn after the user's reply is the real question
    - agent 反问用户的题（"需要更多信息：请问是哪家公司？"），用户回答后的那一题才是正题
    """
    records = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        a = r.get("answer")
        if a is None or is_small_talk(r.get("question", "")):
            continue
        if isinstance(a, str) and a.startswith(CLARIFY_PREFIX):
            continue
        records.append(r)
    return records


# ========== 2. Parts assembled by code / 程序整理的部分 ==========
def collect(records):
    """Pull data, links and limitations out of the full answers (deduplicated), without the model."""  # 从完整答案里取出数据、连结、限制（去重），不经过模型。
    data, links, limitations = [], [], []
    seen_data, seen_links, seen_lim = set(), set(), set()

    for r in records:
        a = r["answer"]
        if not isinstance(a, dict):  # Clarifications and raw malformed answers have no structured data / 反问、格式不合格的原文：没有结构化数据
            continue
        for row in a.get("data", []):
            key = (row.get("item"), row.get("value"), row.get("date"))
            if key not in seen_data:
                seen_data.add(key)
                data.append(row)
            url = row.get("url", "")
            if url and url not in seen_links:
                seen_links.add(url)
                links.append((row.get("item", ""), row.get("date", ""), url))
        for x in a.get("limitations", []):
            if x not in seen_lim:
                seen_lim.add(x)
                limitations.append(x)
    return data, links, limitations


# ========== 3. Parts written by the model / 模型写的部分 ==========
def conversation_text(records):
    # 交给模型的对话内容：问题 + 结论 + 数据（不含 explanation，免得把没核实的说法写进重点）。
    """Conversation content for the model: question + conclusion + data (no explanation, so unverified claims don't become takeaways)."""
    parts = []
    for i, r in enumerate(records, 1):
        a = r["answer"]
        parts.append(f"第 {i} 题：{r['question']}")
        if isinstance(a, dict):
            parts.append(f"结论：{a.get('answer', '')}")
            for row in a.get("data", []):
                parts.append(f"- {row.get('item')}：{row.get('value')}（{row.get('date')}，{row.get('source')}）")
        else:
            parts.append(f"回答：{a}")
        parts.append("")
    return "\n".join(parts)


def fallback_points(records):
    """Fallback when the model fails: use each question's conclusion as a takeaway."""  # 模型失败时的备案：直接用每题的结论当重点。
    points = []
    for r in records:
        a = r["answer"]
        if isinstance(a, dict) and a.get("answer"):
            points.append(a["answer"])
    return {"title": "对话总结", "points": points}


def make_points(records):
    # 让模型写重点；格式不对或调用失败，就用备案。返回 (结果, 是否由模型产生)。
    """Have the model write takeaways; on bad format or a failed call, use the fallback. Returns (result, whether the model produced it)."""
    try:
        reply = call_model(
            [{"role": "user", "content": POINTS_PROMPT + conversation_text(records)}],
            response_format={"type": "json_object"},
        )
        obj = parse_json(reply["choices"][0]["message"]["content"])
        if (isinstance(obj, dict) and isinstance(obj.get("title"), str)
                and isinstance(obj.get("points"), list) and obj["points"]
                and all(isinstance(p, str) for p in obj["points"])):
            return obj, True
        print("  ⚠ 重点格式不对，改用每题的结论")
    except Exception as e:  # A broken relay and broken JSON are handled the same way / 中转站坏掉、JSON 坏掉都一样处理
        print(f"  ⚠ 生成重点失败，改用每题的结论: {e}")
    return fallback_points(records), False


# ========== 4. Build the Markdown / 组成 Markdown ==========
def cell(text):
    """Table cells must not contain | or newlines."""  # 表格格子里不能有 | 和换行。
    return str(text).replace("|", "/").replace("\n", " ")


def render_report(records, points, by_model, log_name=""):
    data, links, limitations = collect(records)
    first_time = records[0].get("time", "")[:10]

    lines = [f"# {points['title']}", "",
             f"日期：{first_time}　｜　共 {len(records)} 题　｜　记录：{log_name}", ""]

    lines.append("## 重点" + ("（模型归纳，数字请以下方数据表为准）" if by_model else "（各题结论）"))
    lines += [f"- {p}" for p in points["points"]]

    lines += ["", "## 问过的问题"]
    lines += [f"{i}. {r['question']}" for i, r in enumerate(records, 1)]

    lines += ["", "## 数据（来自工具）"]
    if data:
        lines += ["| 项目 | 数值 | 日期 | 来源 |", "|---|---|---|---|"]
        lines += [f"| {cell(d.get('item'))} | {cell(d.get('value'))} | {cell(d.get('date'))} | {cell(d.get('source'))} |"
                  for d in data]
    else:
        lines.append("- 无")

    if links:
        lines += ["", "## 来源连结"]
        lines += [f"- {item}（{date}）：{url}" for item, date, url in links]

    if limitations:
        lines += ["", "## 数据限制"]
        lines += [f"- {x}" for x in limitations]

    lines += ["", "---", "以上为资料整理，不构成投资建议。"]
    return "\n".join(lines) + "\n"


# ========== 5. Entry point / 入口 ==========
def make_report(log_path, report_dir=REPORT_DIR):
    # 读一份对话记录 → 写一份报告，返回报告路径；没有可总结的内容就返回 None。
    """Read one conversation log -> write one report and return its path; returns None if there is nothing to summarise."""
    log_path = Path(log_path)
    records = load_log(log_path)
    if not records:
        return None

    points, by_model = make_points(records)
    text = render_report(records, points, by_model, log_path.name)

    report_dir = Path(report_dir)
    report_dir.mkdir(exist_ok=True)
    out = report_dir / f"{log_path.stem}_总结.md"
    out.write_text(text, encoding="utf-8")
    return out


if __name__ == "__main__":
    # Can also be used standalone: python src/report.py logs/2026-11-26_161153.jsonl / 也可以单独用：python src/report.py logs/2026-11-26_161153.jsonl
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        print("用法：python src/report.py logs/xxx.jsonl")
        sys.exit(1)
    out = make_report(sys.argv[1])
    print(f"已生成报告：{out}" if out else "这份记录没有成功的问答，没有东西可以总结。")
