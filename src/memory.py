"""Short-term memory: remember the last few "question + final answer" turns so the agent can follow up. / 短期记忆：记住最近几轮的"问题 + 最终答案"，让 agent 能接着上一题聊。

Design principles: / 设计原则：
- Store only the question and a slim answer: reply + answer + data (data without url), not raw tool results
- 只记问题和精简后的答案：reply + answer + data（data 去掉 url），不记工具原始结果
- Don't store explanation or limitations: the former is unverified, the latter mostly only matters for that question
- explanation、limitations 不记：前者没经过核实，后者大多只跟当题有关
- The full answer is saved separately in logs/ (see log.py) for summaries and for people / - 完整答案另外存在 logs/（见 log.py），给"对话总结"和人回头看
- Keep at most max_turns turns and max_chars characters; beyond that, drop from the oldest turn / - 最多留 max_turns 轮，总字数最多 max_chars；超过就从最旧的一轮开始丢
- Dropped means dropped, no compression (long-term memory is for later) / - 丢掉就是丢掉，不压缩（长期记忆以后再做）

Usage: / 用法：
    memory = ShortMemory()
    memory.add("苹果营收多少？", answer_dict)
    memory.to_messages()   # for the execution-phase model / 交给执行阶段的模型
    memory.to_text()       # for the planner / 交给 planner
"""
import json

DEFAULT_MAX_TURNS = 10
DEFAULT_MAX_CHARS = 15000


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


class ShortMemory:
    def __init__(self, max_turns=DEFAULT_MAX_TURNS, max_chars=DEFAULT_MAX_CHARS):
        self.max_turns = max_turns
        self.max_chars = max_chars
        self.turns = []  # each item: {"question": text, "answer": text} / 每一笔：{"question": 文字, "answer": 文字}

    # ---------- Recording / 记录 ----------
    def add(self, question, answer):
        """Record one turn, then trim."""  # 记下一轮，然后修剪。
        self.turns.append({"question": question, "answer": answer_to_text(answer)})
        self.trim()

    def trim(self):
        """Over the turn or character limit: drop from the oldest turn."""  # 超过轮数或字数上限，就从最旧的一轮开始丢。
        while len(self.turns) > self.max_turns:
            self.turns.pop(0)
        # Always keep the newest turn, even if it alone exceeds the character limit / 至少保留最新的一轮，就算它本身超过字数上限
        while len(self.turns) > 1 and self.total_chars() > self.max_chars:
            self.turns.pop(0)

    def total_chars(self):
        return sum(len(t["question"]) + len(t["answer"]) for t in self.turns)

    def clear(self):
        self.turns = []

    # ---------- Output / 输出 ----------
    def to_messages(self):
        """Convert to the model's message format, placed before the new question."""  # 转成模型读的消息格式，放在新问题前面。
        messages = []
        for t in self.turns:
            messages.append({"role": "user", "content": t["question"]})
            messages.append({"role": "assistant", "content": t["answer"]})
        return messages

    def to_text(self):
        """Convert to one block of text for the planner; returns an empty string when there is no memory."""  # 转成一段文字给 planner 读；没有记忆就返回空字符串。
        if not self.turns:
            return ""
        lines = []
        for i, t in enumerate(self.turns, 1):
            lines.append(f"第 {i} 轮 用户：{t['question']}")
            lines.append(f"第 {i} 轮 回答：{t['answer']}")
        return "\n".join(lines)

    def __len__(self):
        return len(self.turns)
