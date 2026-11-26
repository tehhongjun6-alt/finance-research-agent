"""Conversation log: save every turn's full Q&A to logs/, one file per conversation. / 对话记录：把每一轮的完整问答存进 logs/，一个对话一个文件。

- Short-term memory (memory.py) keeps only a slim version, for follow-up questions / - 短期记忆（memory.py）只存精简版，给模型追问用
- This keeps the full version (JSON Lines: one line per turn), for conversation summaries and for people to look back
- 这里存完整版（JSON Lines：一行一轮），给"对话总结"用，也方便人回头看

File: logs/2026-11-26_153012.jsonl / 文件：logs/2026-11-26_153012.jsonl
"""
import json
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


class ConversationLog:
    def __init__(self, log_dir=LOG_DIR):
        self.log_dir = Path(log_dir)
        self.path = None  # The file is created on the first write / 第一次写入时才建立文件

    def new_file(self):
        """Call when starting a new topic: the next turn goes into a new file."""  # 开新话题时调用：下一轮写进新的文件。
        self.path = None

    def add(self, question, answer, display_text):
        # 记下一轮。answer 是结构化字典或文字；display_text 是屏幕上显示的内容。
        """Record one turn. answer is a structured dict or text; display_text is what was shown on screen."""
        if self.path is None:
            self.log_dir.mkdir(exist_ok=True)
            self.path = self.log_dir / f"{datetime.now():%Y-%m-%d_%H%M%S}.jsonl"
        record = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "question": question,
            "answer": answer,
            "display": display_text,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return self.path
