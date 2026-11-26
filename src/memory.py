"""短期记忆：记住最近几轮的"问题 + 最终答案"，让 agent 能接着上一题聊。

设计原则：
- 只记问题和精简后的答案：answer + data（data 去掉 url），不记工具原始结果
- explanation、limitations 不记：前者没经过核实，后者大多只跟当题有关
- 完整答案另外存在 logs/（见 log.py），给"对话总结"和人回头看
- 最多留 max_turns 轮，总字数最多 max_chars；超过就从最旧的一轮开始丢
- 丢掉就是丢掉，不压缩（长期记忆以后再做）

用法：
    memory = ShortMemory()
    memory.add("苹果营收多少？", answer_dict)
    memory.to_messages()   # 交给执行阶段的模型
    memory.to_text()       # 交给 planner
"""
import json

DEFAULT_MAX_TURNS = 10
DEFAULT_MAX_CHARS = 15000


MEMORY_DATA_FIELDS = ["item", "value", "date", "source"]  # data 每笔只留这些（不要 url）


def slim_answer(answer):
    """把完整答案精简成记忆用的版本：只留 answer + data（去掉 url）。"""
    return {
        "answer": answer.get("answer", ""),
        "data": [
            {k: row.get(k, "") for k in MEMORY_DATA_FIELDS}
            for row in answer.get("data", []) if isinstance(row, dict)
        ],
    }


def answer_to_text(answer):
    """答案可能是字典（4b 的 JSON）或普通文字（例如反问、出错信息），统一转成文字。"""
    if isinstance(answer, str):
        return answer
    return json.dumps(slim_answer(answer), ensure_ascii=False)


class ShortMemory:
    def __init__(self, max_turns=DEFAULT_MAX_TURNS, max_chars=DEFAULT_MAX_CHARS):
        self.max_turns = max_turns
        self.max_chars = max_chars
        self.turns = []  # 每一笔：{"question": 文字, "answer": 文字}

    # ---------- 记录 ----------
    def add(self, question, answer):
        """记下一轮，然后修剪。"""
        self.turns.append({"question": question, "answer": answer_to_text(answer)})
        self.trim()

    def trim(self):
        """超过轮数或字数上限，就从最旧的一轮开始丢。"""
        while len(self.turns) > self.max_turns:
            self.turns.pop(0)
        # 至少保留最新的一轮，就算它本身超过字数上限
        while len(self.turns) > 1 and self.total_chars() > self.max_chars:
            self.turns.pop(0)

    def total_chars(self):
        return sum(len(t["question"]) + len(t["answer"]) for t in self.turns)

    def clear(self):
        self.turns = []

    # ---------- 输出 ----------
    def to_messages(self):
        """转成模型读的消息格式，放在新问题前面。"""
        messages = []
        for t in self.turns:
            messages.append({"role": "user", "content": t["question"]})
            messages.append({"role": "assistant", "content": t["answer"]})
        return messages

    def to_text(self):
        """转成一段文字给 planner 读；没有记忆就返回空字符串。"""
        if not self.turns:
            return ""
        lines = []
        for i, t in enumerate(self.turns, 1):
            lines.append(f"第 {i} 轮 用户：{t['question']}")
            lines.append(f"第 {i} 轮 回答：{t['answer']}")
        return "\n".join(lines)

    def __len__(self):
        return len(self.turns)
