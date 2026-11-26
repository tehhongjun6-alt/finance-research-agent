"""Program entry: read the user's question -> hand it to the agent -> print the answer."""  # 程序入口：读用户问题 → 交给 agent → 打印答案。
import sys

from agent import run_agent
from log import ConversationLog
from memory import ShortMemory
from report import make_report
from ppt import make_ppt
from slides import make_slides
from tracing import flush

# The Windows terminal isn't UTF-8 by default and printing ✓ ⚠ fails; switch to UTF-8 here so PYTHONUTF8 isn't needed
# Windows 终端默认不是 UTF-8，印 ✓ ⚠ 这类符号会报错；这里统一改成 UTF-8，就不用每次先设 PYTHONUTF8
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


def main():
    # Usage 1: python main.py "马来西亚 OPR 是多少？" -> ask once and exit, no memory needed / 用法 1：python main.py "马来西亚 OPR 是多少？"  → 问一次就结束，不需要记忆
    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        text, _ = run_agent(question)
        print(text)
        return

    # Usage 2: python main.py -> conversation mode, ask repeatedly, remembers recent turns / 用法 2：python main.py  → 进入对话模式，可以一直问，会记得最近几轮
    print("金融研究 Agent（输入 exit 退出，new 开新话题，summary 生成总结报告，slides 生成网页简报，ppt 生成 PPT）")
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
        if question.lower() in ("summary", "slides", "ppt"):
            if log.path is None:
                print("这个话题还没有问答，没有东西可以整理。")
                continue
            if question.lower() == "summary":
                print("\n[总结] 整理报告中...")
                out = make_report(log.path)
            elif question.lower() == "slides":
                print("\n[简报] 制作网页简报中...")
                out = make_slides(log.path)
            else:
                print("\n[PPT] 制作 PPT 中...")
                out = make_ppt(log.path)
            if out is None:
                print("这个话题没有成功的问答，没有东西可以整理。")
            else:
                print(f"已生成：reports/{out.name}")
            continue

        try:
            text, answer = run_agent(question, memory)
        except Exception as e:
            print(f"\n出错了：{e}")
            continue

        print("\n----- 回答 -----")
        print(text)

        # Save the full answer to logs/ (errors too, to help debugging later) / 完整答案存进 logs/（出错也记，方便回头查问题）
        log_path = log.add(question, answer, text)

        # answer is None on error; don't store it in memory so the error doesn't affect the next question / 出错时 answer 是 None，不记进记忆，免得错误信息干扰下一题
        if answer is not None:
            memory.add(question, answer)
        print(f"\n（记忆：{len(memory)} 轮，{memory.total_chars()} 字｜记录：logs/{log_path.name}）")


if __name__ == "__main__":
    try:
        main()
    finally:
        # Langfuse sends data in background batches; flush before exit or the last batch is lost / Langfuse 在背景批次送数据，结束前一定要送完，否则最后一批会遗失
        flush()
