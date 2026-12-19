"""Telegram bot: chat with the agent from Telegram. Run: python src\\telegram_bot.py / Telegram 机器人：在 Telegram 里跟 agent 聊天。启动：python src\\telegram_bot.py

- Long polling (getUpdates): asks Telegram for new messages, no public URL needed / 轮询：不断问 Telegram 有没有新消息，不需要公开网址
- Only users in TELEGRAM_ALLOWED_IDS get a reply; everyone else is ignored, so nobody else spends your model budget
  只有 TELEGRAM_ALLOWED_IDS 名单里的人会得到回应，其他人一律不理，不会花到你的模型费用
- One memory and one log per chat, same as the terminal chat / 每个聊天一份记忆、一份记录，跟终端聊天一样
- Commands: /new new topic, /detail data and sources of the last answer / 指令：/new 开新话题，/detail 看上一题的数据和来源
"""
import contextlib
import io
import threading
import time

import requests

import config
from agent import run_agent
from log import ConversationLog
from main import short_text
from memory import ShortMemory
from redact import redact

MAX_MESSAGE_CHARS = 4096  # Telegram's limit for one message / Telegram 一则消息的字数上限
POLL_SECONDS = 30  # How long one getUpdates call waits for a new message / 一次 getUpdates 最多等多久
RETRY_SECONDS = 5  # Wait this long after a network error / 网络出错后等几秒再试

HELP_TEXT = (
    "你好！我是金融研究助手，可以查马来西亚 OPR 和令吉汇率、美国利率和经济数据、美股股价，以及美国上市公司的 SEC 文件和财报。\n"
    "直接问我就行，我会记得前面聊过的内容。\n\n"
    "/new  开新话题（清空记忆）\n"
    "/detail  看上一题的数据和来源\n"
    "/help  显示这段说明"
)


# ========== Telegram API ==========
class TelegramBot:
    """Thin wrapper over the Telegram HTTP API. Errors never contain the token (it sits in the URL)."""  # Telegram HTTP API 的简单包装。错误信息绝不带 token（token 在网址里）

    def __init__(self, token):
        self.token = token

    def call(self, method, params=None, timeout=40):
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        try:
            r = requests.post(url, json=params or {}, timeout=timeout)
            data = r.json()
        except Exception as e:
            # from None: hide the original error, its message contains the URL with the token / from None：不带出原始错误，它的内容有带 token 的网址
            raise RuntimeError(f"Telegram 连不上（{type(e).__name__}）") from None
        if not data.get("ok"):
            raise RuntimeError(redact(f"Telegram 出错 {r.status_code}：{data.get('description')}"))
        return data["result"]

    def get_updates(self, offset=None):
        params = {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        return self.call("getUpdates", params, timeout=POLL_SECONDS + 10)

    def send(self, chat_id, text):
        for part in split_message(text):
            self.call("sendMessage", {"chat_id": chat_id, "text": part})  # Plain text: no Markdown to escape / 纯文字：不用处理 Markdown 符号

    def typing(self, chat_id):
        try:
            self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=10)
        except RuntimeError:
            pass  # The typing indicator is a nicety; never let it break a reply / 「正在输入」只是好看，不能因为它让回答失败


def split_message(text, limit=MAX_MESSAGE_CHARS):
    """Split a long text into parts of at most limit characters, preferably at a line break."""  # 长文字切成每段不超过 limit 字，尽量在换行处切
    text = text or "（没有内容）"
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > limit // 2 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    parts.append(text)
    return parts


# ========== One chat's state / 一个聊天的状态 ==========
class ChatState:
    def __init__(self):
        self.memory = ShortMemory()
        self.log = ConversationLog()
        self.last_full = None  # Full text of the last answer, for /detail / 上一题的完整内容，给 /detail 用


def ask_agent(question, memory):
    """Run the agent with its step-by-step output hidden."""  # 执行 agent，过程输出不印
    with contextlib.redirect_stdout(io.StringIO()):
        return run_agent(question, memory)


def keep_typing(bot, chat_id, stop):
    """Re-send "typing" every 4 seconds until stop is set (the indicator lasts 5 seconds)."""  # 每 4 秒再送一次「正在输入」，直到 stop（这个提示只会亮 5 秒）
    while not stop.is_set():
        bot.typing(chat_id)
        stop.wait(4)


# ========== Handle one update / 处理一则消息 ==========
def handle_update(update, bot, states, ask=ask_agent, allowed=None):
    """Handle one Telegram update. Returns True if it was answered, False if ignored."""  # 处理一则 Telegram 消息。有回应返回 True，被忽略返回 False
    allowed = config.TELEGRAM_ALLOWED_IDS if allowed is None else allowed
    msg = update.get("message")
    if not msg:
        return False
    chat_id = msg.get("chat", {}).get("id")
    user_id = (msg.get("from") or {}).get("id")

    # Only private chats with an allowed user. Ignore silently: no reply, no model call, no cost / 只理名单里的人的私聊。静静地忽略：不回、不调用模型、不花钱
    if msg.get("chat", {}).get("type") != "private" or user_id not in allowed:
        print(f"忽略来自 {user_id} 的消息（不在名单里）")
        return False

    text = msg.get("text")
    if not text:
        bot.send(chat_id, "我目前只看得懂文字消息。")
        return True
    text = text.strip()

    state = states.setdefault(chat_id, ChatState())

    # Commands, e.g. /new or /new@my_bot / 指令，例如 /new 或 /new@my_bot
    if text.startswith("/"):
        command = text.split()[0].split("@")[0].lower()
        if command in ("/start", "/help"):
            bot.send(chat_id, HELP_TEXT)
        elif command == "/new":
            state.memory.clear()
            state.log.new_file()
            state.last_full = None
            bot.send(chat_id, "已清空记忆（包括重点和偏好），开始新话题。")
        elif command == "/detail":
            bot.send(chat_id, state.last_full or "还没有问过问题。")
        else:
            bot.send(chat_id, "不认识这个指令。输入 /help 看有哪些指令。")
        return True

    # A question: run the agent while showing "typing" / 一般问题：执行 agent，同时显示「正在输入」
    stop = threading.Event()
    threading.Thread(target=keep_typing, args=(bot, chat_id, stop), daemon=True).start()
    try:
        answer_text, answer, tool_calls = ask(text, state.memory)
    except Exception as e:
        answer_text, answer, tool_calls = f"出错了：{redact(str(e))}", None, []
    finally:
        stop.set()

    state.last_full = answer_text
    state.log.add(text, answer, answer_text)
    if answer is not None:  # Errors are not stored in memory / 出错的不记进记忆
        state.memory.add(text, answer, tool_calls)
    bot.send(chat_id, short_text(answer_text, answer))
    return True


# ========== Main loop / 主循环 ==========
def run(bot, states=None, ask=ask_agent, should_stop=lambda: False):
    """Poll forever, answering each message. A failed update never stops the bot."""  # 一直轮询，逐则回答。某一则出错不会让机器人停掉
    states = {} if states is None else states
    offset = None
    while not should_stop():
        try:
            updates = bot.get_updates(offset)
        except RuntimeError as e:
            print(f"⚠ {e}，{RETRY_SECONDS} 秒后再试")
            time.sleep(RETRY_SECONDS)
            continue
        for update in updates:
            offset = update["update_id"] + 1  # Move on even if this update fails, or it would repeat forever / 就算这则出错也要往前，不然会一直重复
            try:
                handle_update(update, bot, states, ask)
            except Exception as e:
                print(f"⚠ 处理消息出错：{redact(str(e))}")


def main():
    if not config.TELEGRAM_BOT_TOKEN:
        print("没有设置 TELEGRAM_BOT_TOKEN。请到 @BotFather 用 /newbot 建一个机器人，把 token 写进 .env。")
        return
    if not config.TELEGRAM_ALLOWED_IDS:
        print("没有设置 TELEGRAM_ALLOWED_IDS。请把你的 Telegram 数字 ID 写进 .env（用 @userinfobot 查），否则没有人能用。")
        return
    try:
        config.require_model_config()
        bot = TelegramBot(config.TELEGRAM_BOT_TOKEN)
        me = bot.call("getMe", timeout=15)
    except RuntimeError as e:
        print(e)
        return
    print(f"机器人已启动：@{me.get('username')}（只回应 {len(config.TELEGRAM_ALLOWED_IDS)} 位用户）。按 Ctrl+C 停止。")
    try:
        run(bot)
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    try:
        main()
    finally:
        from tracing import flush
        flush()  # Send the last Langfuse batch before exiting / 结束前把最后一批 Langfuse 数据送完
