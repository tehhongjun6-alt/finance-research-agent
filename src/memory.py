"""Short-term memory: remember the last few "question + final answer" turns so the agent can follow up. / 短期记忆：记住最近几轮的"问题 + 最终答案"，让 agent 能接着上一题聊。

Design principles: / 设计原则：
- Store only the question and a slim answer: reply + answer + data (data without url), not raw tool results
- 只记问题和精简后的答案：reply + answer + data（data 去掉 url），不记工具原始结果
- Don't store explanation or limitations: the former is unverified, the latter mostly only matters for that question
- explanation、limitations 不记：前者没经过核实，后者大多只跟当题有关
- The full answer is saved separately in logs/ (see log.py) for summaries and for people / - 完整答案另外存在 logs/（见 log.py），给"对话总结"和人回头看
- No turn limit, only characters / - 不限轮数，只看字数
- Over trigger_chars, compress(): old turns that were hard to get go into the 重点区, the rest are dropped / - 超过 trigger_chars 就 compress()：得来不易的旧对话进重点区，其他丢掉

Usage: / 用法：
    memory = ShortMemory()
    memory.add("苹果营收多少？", answer_dict)
    memory.to_messages()   # for the execution-phase model / 交给执行阶段的模型
    memory.to_text()       # for the planner / 交给 planner
"""
import json
import re
from pathlib import Path

from llm import call_model

COMPRESS_PROMPT = (Path(__file__).parent / "prompts" / "compress.md").read_text(encoding="utf-8")

# Memory compression settings (used by compress(), added in later steps) / 记忆压缩的设定（之后几步的 compress() 会用到）
TRIGGER_CHARS = 15000     # Over this many characters, start compressing / 总字数超过这个数，就开始压缩
TARGET_CHARS = 7500       # Compress down to this many characters or fewer / 压缩到这个字数以下
SUMMARY_MAX_CHARS = 3000  # 重点区 limit; over it, the model rewrites the whole section / 重点区上限；超过就让模型整段重写
KEEP_RECENT = 3           # The most recent turns are never compressed / 最近几轮永远不压缩

DEFAULT_MAX_CHARS = TRIGGER_CHARS  # Until compress() exists, still drop the oldest turn over this limit / compress() 做好之前，超过这个数照旧丢最旧的一轮


MEMORY_DATA_FIELDS = ["item", "value", "date", "source"]  # Keep only these fields per data item (no url) / data 每笔只留这些（不要 url）


def slim_answer(answer):
    # 把完整答案精简成记忆用的版本：reply（用户看到的那段话）+ answer + data（去掉 url）。
    # 存 reply，连问几个"为什么"时说法才会前后一致；reply 和 answer 一样时只存一次。
    """Slim the full answer down for memory: reply (what the user saw) + answer + data (without url).

    reply is kept so a series of "why?" follow-ups stays consistent; if it equals answer, it is stored once.
    """
    slim = {}
    reply = answer.get("reply", "")
    if reply and reply.strip() != str(answer.get("answer", "")).strip():
        slim["reply"] = reply
    slim["answer"] = answer.get("answer", "")
    slim["data"] = [
        {k: row.get(k, "") for k in MEMORY_DATA_FIELDS}
        for row in answer.get("data", []) if isinstance(row, dict)
    ]
    return slim


def answer_to_text(answer):
    # 答案可能是字典（4b 的 JSON）或普通文字（例如反问、出错信息），统一转成文字。
    """The answer may be a dict (4b JSON) or plain text (e.g. a clarification or error); turn it into text either way."""
    if isinstance(answer, str):
        return answer
    return json.dumps(slim_answer(answer), ensure_ascii=False)


# ========== Classify a turn for compression / 压缩时给每一轮分类 ==========
# Simple tools: one call gets the number, easy to look up again / 简单工具：一次就查到数字，要再查也容易
SIMPLE_TOOLS = {"get_opr", "get_opr_history", "get_exchange_rate", "get_stock_price",
                "get_fred_series", "get_company_financials", "find_company", "get_company_filings"}
# Hard tools: reading a filing or searching for a series; the result is hard to get again / 难的工具：读文件、找序列，结果不容易再拿到
HARD_TOOLS = {"read_filing", "search_fred_series"}
MANY_TOOL_CALLS = 3  # This many calls or more counts as hard-won / 调用这么多次以上，就算得来不易


def classify(turn):
    # 判断这一轮压缩时要丢（A）还是留进重点区（B）。偏好（C）由模型在压缩时挑出来，不在这里判断。
    """Decide whether a turn is dropped (A) or kept in the 重点区 (B) when compressing.

    Preferences (C) are picked out by the model during compression, not here.
    B: a hard tool was used, or 3+ tool calls, or data has a computed number ("由 XX 计算").
    A: everything else: no tools, only simple tools used 2 times or fewer, clarifications and errors.
    """
    try:
        answer = json.loads(turn["answer"])
    except (json.JSONDecodeError, TypeError):
        answer = None
    if not isinstance(answer, dict):
        return "A"  # Clarification, error or raw text: nothing worth keeping / 反问、出错、原文：没有值得留的东西

    tools = turn.get("tools") or []
    if any(t.get("name") in HARD_TOOLS for t in tools):
        return "B"
    if len(tools) >= MANY_TOOL_CALLS:
        return "B"
    for row in answer.get("data") or []:
        source = str(row.get("source", "")) if isinstance(row, dict) else ""
        if "由" in source and "计算" in source:
            return "B"
    return "A"


# ========== One 重点区 entry / 重点区的一条 ==========
# Arguments that say which data was fetched (dates and limits are left out) / 说明查了哪一份数据的参数（日期、数量不写）
SOURCE_ARGS = ["series_id", "keyword", "cik", "metric", "form_types", "ticker", "year", "currency_code",
               "query", "url", "section"]


def how_found(tools):
    """How the data was found: each successful tool with its identifying arguments, no repeats."""  # 怎么查到的：成功的工具和关键参数，不重复
    lines = []
    for t in tools or []:
        if t.get("error"):
            continue
        args = t.get("args") if isinstance(t.get("args"), dict) else {}
        shown = ", ".join(f"{k}={args[k]}" for k in SOURCE_ARGS if args.get(k) not in (None, ""))
        line = f"{t.get('name')}({shown})"
        if line not in lines:
            lines.append(line)
    return lines


def summary_entry(turn):
    # B 轮在重点区的一条。数字由程序从 data 照抄（数值、日期、来源），模型不碰，所以压缩不会把数字改错。
    """One 重点区 entry for a B turn. Numbers are copied by code from data (value, date, source);
    the model never writes them, so compression cannot change a number.
    """
    answer = json.loads(turn["answer"])
    lines = [f"问题：{turn['question']}", f"结论：{answer.get('answer', '')}"]
    rows = [r for r in answer.get("data") or [] if isinstance(r, dict)]
    if rows:
        lines.append("数字：")
        lines += [f"- {r.get('item', '')}：{r.get('value', '')}（{r.get('date', '')}，{r.get('source', '')}）" for r in rows]
    found = how_found(turn.get("tools"))
    if found:
        lines.append("怎么查到的：" + "；".join(found))
    if answer.get("reply"):
        lines.append(f"讨论重点：{answer['reply']}")
    return "\n".join(lines)


# ========== Rewrite an over-long 重点区 / 重点区太长时重写 ==========
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text):
    return {m.group().replace(",", "") for m in NUMBER_RE.finditer(text)}


def _prompt_section(title):
    """One "## title" section of compress.md."""  # compress.md 里的一节
    return COMPRESS_PROMPT.split(f"## {title}", 1)[1].split("\n## ", 1)[0]


def review_turns(turns, need):
    # 压缩时问模型一次：挑出用户偏好、把 need 里那几轮的问题补成完整句子。
    # 程序再检查：偏好必须是用户问题里的原文；完整问题不能多出这几轮都没有的数字。出错就当作没有。
    # 返回 (偏好列表, {轮的位置: 完整问题})。
    """Ask the model once during compression: pick out user preferences, and rewrite the questions of the
    turns in need as full sentences. Code then checks: a preference must be verbatim text from a user question;
    a full question must not add a number that is not in these turns. On error, treat as none.
    Returns (list of preferences, {turn position: full question}).
    """
    listing = "\n".join(f"{i}. 用户：{t['question']}\n   回答：{t['answer'][:300]}" for i, t in enumerate(turns))
    prompt = (_prompt_section("挑出偏好、补完整问题")
              .replace("{need}", json.dumps(need)).replace("{turns}", listing))
    try:
        data = call_model([{"role": "user", "content": prompt}])
        text = (data["choices"][0]["message"].get("content") or "").strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        result = json.loads(text)
    except Exception as e:
        print(f"  ⚠ 挑偏好、补问题失败，跳过：{e}")
        return [], {}

    prefs = []
    for p in result.get("preferences") or []:
        p = str(p).strip()
        if p and any(p in t["question"] for t in turns) and p not in prefs:
            prefs.append(p)  # Verbatim from the user only / 只收用户原文
    # Numbers may come from any of these turns (e.g. "FY2024" from the question before) / 数字可以来自这几轮的任何一轮（例如上一题的"FY2024"）
    context_numbers = _numbers(" ".join(t["question"] + t["answer"] for t in turns))
    questions = {}
    for k, q in (result.get("questions") or {}).items():
        try:
            i = int(k)
        except ValueError:
            continue
        q = str(q).strip()
        if i in need and q and len(q) <= 200 and not (_numbers(q) - context_numbers):
            questions[i] = q
    return prefs, questions


def rewrite_summary(text, limit):
    # 让模型把太长的重点区重写到 limit 字以内。程序再检查：不能超过、不能出现原文没有的数字。
    # 不合格或出错就返回 None，由呼叫的地方退回旧办法。
    """Ask the model to rewrite an over-long 重点区 to within limit characters, then check it in code:
    not too long, and no number that is not in the original. Returns None if it fails, so the caller falls back.
    """
    prompt = _prompt_section("重写重点区")
    prompt = prompt.replace("{limit}", str(limit)).replace("{summary}", text)
    try:
        data = call_model([{"role": "user", "content": prompt}])
        new = (data["choices"][0]["message"].get("content") or "").strip()
    except Exception as e:
        print(f"  ⚠ 重点区重写失败，改用丢掉最旧的条目：{e}")
        return None
    if not new or len(new) > limit:
        print(f"  ⚠ 重点区重写后 {len(new)} 字，还是超过 {limit}，改用丢掉最旧的条目")
        return None
    added = _numbers(new) - _numbers(text)
    if added:
        print(f"  ⚠ 重点区重写出现原文没有的数字 {sorted(added)}，改用丢掉最旧的条目")
        return None
    return new


class ShortMemory:
    def __init__(self, max_chars=DEFAULT_MAX_CHARS, trigger_chars=TRIGGER_CHARS, target_chars=TARGET_CHARS,
                 summary_max_chars=SUMMARY_MAX_CHARS):
        # 字数设定可以调小，方便测试压缩 / The character settings can be lowered to test compression
        self.max_chars = max_chars                  # Hard cap, last safeguard / 硬上限，最后一道保险
        self.trigger_chars = trigger_chars          # Over this, compress / 超过就压缩
        self.target_chars = target_chars            # Compress down to this / 压缩到这个数以下
        self.summary_max_chars = summary_max_chars  # 重点区 limit / 重点区上限
        # Memory has three sections; compress() fills the first two / 记忆分三区；前两区由 compress() 填
        self.pinned = ""   # 固定区: user preferences, copied verbatim, never rewritten / 固定区：用户偏好，照原文抄，永远不改写
        self.summary = ""  # 重点区: hard-to-get answers from older turns, at most SUMMARY_MAX_CHARS / 重点区：旧对话里得来不易的答案，最多 SUMMARY_MAX_CHARS 字
        # Recent turns, kept as raw text / 最近的对话，原文保留
        # each item: {"question": text, "answer": text, "tools": [{"name", "args", "error"}]}
        # 每一笔：{"question": 文字, "answer": 文字, "tools": [{"name", "args", "error"}]}
        self.turns = []

    # ---------- Recording / 记录 ----------
    def add(self, question, answer, tools=None):
        # 记下一轮，然后修剪。tools 是这一题调用过的工具（和 recorder 同格式），压缩时用来判断这一轮值不值得留。
        # tools 只给程序看，不送给模型，也不算进字数。
        """Record one turn, then trim.

        tools: the tool calls made for this question (same format as recorder), used later by compression
        to judge whether the turn is worth keeping. Only code reads them; they are not sent to the model or counted.
        """
        self.turns.append({
            "question": question,
            "answer": answer_to_text(answer),
            "tools": [{"name": t.get("name"), "args": t.get("args"), "error": t.get("error")} for t in tools or []],
        })
        if self.total_chars() > self.trigger_chars:
            self.compress()
        self.trim()

    def compress(self):
        # 压缩：把最旧的几轮移出"最近对话"，直到总字数 ≤ target_chars（最近 KEEP_RECENT 轮不动）。
        # 移出来的：A 丢掉，B 整理成一条重点放进重点区。返回移出了几轮。
        # 也问模型一次：从移出的旧对话挑出用户偏好放进固定区（照原文抄、只增不改），并把 B 轮的问题补成完整句子。
        """Move the oldest turns out of "recent turns" until the total is <= target_chars (the last KEEP_RECENT stay).

        Moved turns: A is dropped, B becomes one entry in the 重点区. Returns how many turns were moved.
        The model is also asked once to pick out user preferences for the 固定区 (verbatim, only appended,
        never rewritten) and to rewrite the questions of B turns as full sentences.
        """
        moved = []
        while len(self.turns) > KEEP_RECENT and self.total_chars() > self.target_chars:
            moved.append(self.turns.pop(0))
        if not moved:
            return 0
        keep = [i for i, t in enumerate(moved) if classify(t) == "B"]
        prefs, questions = review_turns(moved, keep)
        for p in prefs:
            if p not in self.pinned.split("\n"):
                self.pinned = (self.pinned + "\n" + p).strip()
        entries = [self._summary_entry(dict(moved[i], question=questions.get(i, moved[i]["question"]))) for i in keep]
        if entries:
            self._merge_summary(entries)
        return len(moved)

    def _summary_entry(self, turn):
        return summary_entry(turn)

    def _merge_summary(self, entries):
        # 新的重点接在旧重点区后面。没超过上限就只是接上去；超过了才让模型整段重写。
        # 模型重写失败（出错、还是太长、改了数字）时，退回旧办法：从最旧那条开始丢。
        """Append new entries to the 重点区. Under the limit, just append; over it, the model rewrites the whole section.

        If the rewrite fails (error, still too long, or a number changed), fall back to dropping the oldest entry.
        """
        merged = "\n\n".join([p for p in self.summary.split("\n\n") if p] + entries)
        if len(merged) <= self.summary_max_chars:
            self.summary = merged
            return
        rewritten = rewrite_summary(merged, self.summary_max_chars)
        if rewritten is not None:
            self.summary = rewritten
            return
        parts = merged.split("\n\n")
        while len(parts) > 1 and len("\n\n".join(parts)) > self.summary_max_chars:
            parts.pop(0)
        self.summary = "\n\n".join(parts)

    def trim(self):
        # 最后一道保险：压缩完还是超过硬上限（例如最近几轮本身就很长），就从最旧的一轮开始丢。
        """Last safeguard: still over the hard cap after compressing (e.g. the recent turns alone are long), drop from the oldest turn."""
        # Always keep the newest turn, even if it alone exceeds the character limit / 至少保留最新的一轮，就算它本身超过字数上限
        while len(self.turns) > 1 and self.total_chars() > self.max_chars:
            self.turns.pop(0)

    def total_chars(self):
        """Characters of all three sections (tool records not counted)."""  # 三区加起来的字数（工具记录不算）
        return len(self.pinned) + len(self.summary) + sum(len(t["question"]) + len(t["answer"]) for t in self.turns)

    def clear(self):
        """Start a new topic: empty all three sections."""  # 开新话题：三区全部清空
        self.pinned = ""
        self.summary = ""
        self.turns = []

    # ---------- Output / 输出 ----------
    def memory_text(self):
        # 固定区 + 重点区 的文字；两区都空就返回空字符串。
        """Text of the 固定区 + 重点区; empty string when both are empty."""
        parts = []
        if self.pinned:
            parts.append("【固定区：用户偏好，一直适用】\n" + self.pinned)
        if self.summary:
            parts.append("【重点区：更早的对话里查到的重点，数字照原文】\n" + self.summary)
        return "\n\n".join(parts)

    def to_messages(self):
        # 转成模型读的消息格式，放在新问题前面：先放固定区 + 重点区，再放最近几轮问答。
        # 固定区和重点区用一组"用户说明 + 助手确认"放进去，不另外加 system 消息，免得有些中转站不接受。
        """Convert to the model's message format, placed before the new question:
        固定区 + 重点区 first, then the recent turns.

        The two sections go in as a "user note + assistant acknowledgement" pair rather than an extra
        system message, which some relays do not accept.
        """
        messages = []
        text = self.memory_text()
        if text:
            messages.append({"role": "user", "content": "（以下是之前对话的记忆，不是新问题）\n\n" + text})
            messages.append({"role": "assistant", "content": "好的，我会参考这些记忆。"})
        for t in self.turns:
            messages.append({"role": "user", "content": t["question"]})
            messages.append({"role": "assistant", "content": t["answer"]})
        return messages

    def to_text(self):
        # 转成一段文字给 planner 读：固定区 + 重点区在前，再接最近几轮；没有记忆就返回空字符串。
        """Convert to one block of text for the planner: 固定区 + 重点区 first, then recent turns;
        returns an empty string when there is no memory.
        """
        lines = []
        text = self.memory_text()
        if text:
            lines.append(text)
        for i, t in enumerate(self.turns, 1):
            lines.append(f"第 {i} 轮 用户：{t['question']}")
            lines.append(f"第 {i} 轮 回答：{t['answer']}")
        return "\n".join(lines)

    def __len__(self):
        return len(self.turns)
