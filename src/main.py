"""Program entry: read the user's question -> hand it to the agent -> print the answer."""  # 程序入口：读用户问题 → 交给 agent → 打印答案。
import contextlib
import io
import sys

from agent import run_agent
from config import require_model_config
from log import SAVE_CONVERSATION_LOGS, ConversationLog
from memory import ShortMemory
from report import make_report
from ppt import make_ppt
from slides import make_slides
from tracing import flush

# The Windows terminal isn't UTF-8 by default and printing ✓ ⚠ fails; switch to UTF-8 here so PYTHONUTF8 isn't needed
# Windows 终端默认不是 UTF-8，印 ✓ ⚠ 这类符号会报错；这里统一改成 UTF-8，就不用每次先设 PYTHONUTF8
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


def ask(question, memory=None, verbose=False):
    """Run the agent; hide its step-by-step output unless verbose."""  # 执行 agent；不是 verbose 时，把过程输出收起来不印
    if verbose:
        return run_agent(question, memory)
    print("思考中…", flush=True)
    with contextlib.redirect_stdout(io.StringIO()):
        return run_agent(question, memory)


def short_text(text, answer):
    """Only the chat reply; clarifications and errors are shown in full."""  # 只显示聊天版回答；反问和出错照原样显示
    if isinstance(answer, dict):
        return answer.get("reply") or answer["answer"]
    return text


def main():
    try:
        require_model_config()  # Check .env before the first question, not halfway through / 在问第一题之前就检查 .env，而不是问到一半才出错
    except RuntimeError as e:
        print(e)
        return
    args = sys.argv[1:]
    verbose = "--verbose" in args  # Show planning, tool calls and full answers / 显示规划、工具调用和完整答案
    args = [a for a in args if a != "--verbose"]

    # Usage 1: python main.py "马来西亚 OPR 是多少？" -> ask once and exit, no memory needed / 用法 1：python main.py "马来西亚 OPR 是多少？"  → 问一次就结束，不需要记忆
    if args:
        text, answer, _ = ask(" ".join(args), verbose=verbose)
        print(text if verbose else short_text(text, answer))
        return

    # Usage 2: python main.py -> conversation mode, ask repeatedly, remembers recent turns / 用法 2：python main.py  → 进入对话模式，可以一直问，会记得最近几轮
    print("金融研究 Agent（输入 exit 退出，new 开新话题，detail 看上一题的数据和来源，"
          "summary 生成总结报告，slides 生成网页简报，ppt 生成 PPT）")
    memory = ShortMemory()
    log = ConversationLog(enabled=SAVE_CONVERSATION_LOGS)
    last_full = None  # Full text of the previous answer, for the detail command / 上一题的完整内容，给 detail 指令用

    while True:
        question = input("\n你的问题：").strip()
        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            break
        if question.lower() == "new":
            memory.clear()
            log.new_file()
            print("已清空记忆（包括重点和偏好），开始新话题。")
            continue
        if question.lower() == "detail":
            print(last_full or "还没有问过问题。")
            continue
        if question.lower() in ("summary", "slides", "ppt"):
            if not SAVE_CONVERSATION_LOGS:
                print("对话记录已暂停，无法从当前聊天生成总结或简报。")
                continue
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
            text, answer, tool_calls = ask(question, memory, verbose)
        except Exception as e:
            print(f"\n出错了：{e}")
            continue

        last_full = text
        if verbose:
            print("\n----- 回答 -----")
            print(text)
        else:
            print(short_text(text, answer))

        # Save the full answer only when conversation logging is enabled / 启用记录时才保存完整答案
        log_path = log.add(question, answer, text)

        # answer is None on error; don't store it in memory so the error doesn't affect the next question / 出错时 answer 是 None，不记进记忆，免得错误信息干扰下一题
        if answer is not None:
            memory.add(question, answer, tool_calls)  # Tool records let compression judge the turn / 工具记录让压缩判断这一轮值不值得留
        if verbose:
            log_status = f"logs/{log_path.name}" if log_path is not None else "已暂停"
            print(f"\n（记忆：{len(memory)} 轮，{memory.total_chars()} 字｜记录：{log_status}）")


if __name__ == "__main__":
    try:
        main()
    finally:
        # Langfuse sends data in background batches; flush before exit or the last batch is lost / Langfuse 在背景批次送数据，结束前一定要送完，否则最后一批会遗失
        flush()
