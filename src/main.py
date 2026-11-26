"""程序入口：读用户问题 → 交给 agent → 打印答案。"""
import sys

from agent import run_agent
from log import ConversationLog
from memory import ShortMemory

# Windows 终端默认不是 UTF-8，印 ✓ ⚠ 这类符号会报错；这里统一改成 UTF-8，就不用每次先设 PYTHONUTF8
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


def main():
    # 用法 1：python main.py "马来西亚 OPR 是多少？"  → 问一次就结束，不需要记忆
    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        text, _ = run_agent(question)
        print(text)
        return

    # 用法 2：python main.py  → 进入对话模式，可以一直问，会记得最近几轮
    print("金融研究 Agent（输入 exit 退出，输入 new 开新话题）")
    memory = ShortMemory()
    log = ConversationLog()

    while True:
        question = input("\n你的问题：").strip()
        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            break
        if question.lower() == "new":
            memory.clear()
            log.new_file()
            print("已清空记忆，开始新话题。")
            continue

        try:
            text, answer = run_agent(question, memory)
        except Exception as e:
            print(f"\n出错了：{e}")
            continue

        print("\n----- 回答 -----")
        print(text)

        # 完整答案存进 logs/（出错也记，方便回头查问题）
        log_path = log.add(question, answer, text)

        # 出错时 answer 是 None，不记进记忆，免得错误信息干扰下一题
        if answer is not None:
            memory.add(question, answer)
        print(f"\n（记忆：{len(memory)} 轮，{memory.total_chars()} 字｜记录：logs/{log_path.name}）")


if __name__ == "__main__":
    main()
