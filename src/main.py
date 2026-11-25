"""程序入口：读用户问题 → 交给 agent → 打印答案。"""
import sys

from agent import run_agent


def main():
    # 用法 1：python main.py "马来西亚 OPR 是多少？"  → 问一次就结束
    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        print(run_agent(question))
        return

    # 用法 2：python main.py  → 进入对话模式，可以一直问
    print("金融研究 Agent（输入 exit 退出）")
    while True:
        question = input("\n你的问题：").strip()
        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            break

        try:
            answer = run_agent(question)
        except Exception as e:
            print(f"\n出错了：{e}")
            continue

        print("\n----- 回答 -----")
        print(answer)


if __name__ == "__main__":
    main()