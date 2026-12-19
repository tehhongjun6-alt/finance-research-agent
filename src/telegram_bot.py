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
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

import config
from agent import run_agent
from answer import render_answer
from export_language import localized_records
from log import SAVE_CONVERSATION_LOGS, ConversationLog, conversation_record
from main import short_text
from memory import ShortMemory
from planner import CLARIFICATION_PREFIX, is_clarification
from ppt import make_ppt_from_records
from redact import redact
from report import exportable_records, make_report_from_records
from slides import make_slides_from_records

MAX_MESSAGE_CHARS = 4096  # Telegram's limit for one message / Telegram 一则消息的字数上限
POLL_SECONDS = 30  # How long one getUpdates call waits for a new message / 一次 getUpdates 最多等多久
RETRY_SECONDS = 5  # Wait this long after a network error / 网络出错后等几秒再试

TYPED_LANGUAGE = {"中文": "zh", "english": "en"}

LANGUAGE_KEYBOARD = {
    "inline_keyboard": [[
        {"text": "中文", "callback_data": "lang:zh"},
        {"text": "English", "callback_data": "lang:en"},
    ]]
}

EXPORT_COMMANDS = {
    "/summary": (make_report_from_records, "summary.md"),
    "/slides": (make_slides_from_records, "slides.html"),
    "/ppt": (make_ppt_from_records, "slides.pptx"),
}

BOT_TEXT = {
    "start": {
        "zh": "你好！我是金融研究助手。请点击按钮，或发送「中文」或「English」选择语言。",
        "en": "Hi! I’m your financial research assistant. Tap a button or type English or 中文 to choose a language.",
    },
    "choose": {"zh": "请选择语言", "en": "Please choose a language"},
    "selected": {"zh": "已选择中文。", "en": "English selected."},
    "help": {
        "zh": (
            "你好！我是金融研究助手，可以查马来西亚 OPR 和令吉汇率、美国利率和经济数据、"
            "美股股价，以及美国上市公司的 SEC 文件和财报。\n"
            "直接问我就行，我会记得前面聊过的内容。\n\n"
            "/new  开新话题（清空记忆）\n"
            "/detail  看上一题的数据和来源\n"
            "/language  选择语言\n"
            "/summary  下载 Markdown 总结\n"
            "/slides  下载 HTML 网页简报\n"
            "/ppt  下载 PowerPoint 简报\n"
            "/help  显示这段说明"
        ),
        "en": (
            "Hi! I’m your financial research assistant. Ask me about Malaysia’s OPR and ringgit exchange rates, "
            "U.S. interest rates and economic data, U.S. stock prices, and SEC filings and financial statements.\n"
            "I’ll remember what we’ve discussed in this chat.\n\n"
            "/new  Start a new topic (clear memory)\n"
            "/detail  Show the data and sources for the last answer\n"
            "/language  Choose a language\n"
            "/summary  Download a Markdown summary\n"
            "/slides  Download an HTML slide deck\n"
            "/ppt  Download a PowerPoint deck\n"
            "/help  Show this message"
        ),
    },
    "memory_cleared": {
        "zh": "已清空记忆（包括重点和偏好），开始新话题。",
        "en": "Memory cleared, including key points and preferences. You can start a new topic.",
    },
    "no_answer": {"zh": "还没有问过问题。", "en": "You haven’t asked a question yet."},
    "unknown_command": {
        "zh": "不认识这个指令。输入 /help 看有哪些指令。",
        "en": "Unknown command. Use /help to see the available commands.",
    },
    "text_only": {"zh": "我目前只看得懂文字消息。", "en": "I can only read text messages for now."},
    "error": {"zh": "出错了：{detail}", "en": "Something went wrong. Please try again."},
    "empty": {"zh": "（没有内容）", "en": "(No content)"},
    "export_empty": {
        "zh": "当前话题还没有可导出的问答。先问一个研究问题吧。",
        "en": "There are no answers to export yet. Ask a research question first.",
    },
    "export_wait": {"zh": "正在生成文件，请稍等。", "en": "Generating your file. Please wait."},
    "detail_failed": {
        "zh": "暂时无法用中文显示上一题的详情。",
        "en": "I couldn’t display details for the previous question in English.",
    },
    "export_failed": {
        "zh": "文件生成失败，请重试。",
        "en": "I couldn’t generate the file. Please try again.",
    },
    "upload_failed": {
        "zh": "文件发送失败，请重试。",
        "en": "I couldn’t send the file. Please try again.",
    },
}


def bot_text(key, lang=None, separator="\n"):
    """Look up localized text, or show both languages before selection."""  # 取用指定语言的文字，未选择时显示双语
    translations = BOT_TEXT[key]
    if lang is None:
        return separator.join((translations["zh"], translations["en"]))
    return translations[lang]


# ========== Telegram API ==========
class TelegramBot:
    """Thin wrapper over the Telegram HTTP API. Errors never contain the token (it sits in the URL)."""  # Telegram HTTP API 的简单包装。错误信息绝不带 token（token 在网址里）

    def __init__(self, token):
        self.token = token

    def call(self, method, params=None, timeout=40, *, files=None):
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        try:
            if files is None:
                r = requests.post(url, json=params or {}, timeout=timeout)
            else:
                r = requests.post(url, data=params or {}, files=files, timeout=timeout)
            data = r.json()
        except Exception as e:
            # from None: hide the original error, its message contains the URL with the token / from None：不带出原始错误，它的内容有带 token 的网址
            raise RuntimeError(f"Telegram 连不上（{type(e).__name__}）") from None
        if not data.get("ok"):
            raise RuntimeError(redact(f"Telegram 出错 {r.status_code}：{data.get('description')}"))
        return data["result"]

    def get_updates(self, offset=None):
        params = {"timeout": POLL_SECONDS, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        return self.call("getUpdates", params, timeout=POLL_SECONDS + 10)

    def send(self, chat_id, text, reply_markup=None):
        for index, part in enumerate(split_message(text)):
            params = {"chat_id": chat_id, "text": part}
            if index == 0 and reply_markup is not None:
                params["reply_markup"] = reply_markup
            self.call("sendMessage", params)  # Plain text needs no Markdown escaping / 纯文字不用转义 Markdown

    def send_document(self, chat_id, path):
        """Upload a file to this Telegram chat."""  # 把文件上传到当前 Telegram 聊天
        with path.open("rb") as document:
            self.call("sendDocument", {"chat_id": chat_id},
                      timeout=60, files={"document": (path.name, document)})

    def answer_callback(self, callback_id):
        self.call("answerCallbackQuery", {"callback_query_id": callback_id}, timeout=5)

    def typing(self, chat_id):
        try:
            self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=10)
        except RuntimeError:
            pass  # The typing indicator is a nicety; never let it break a reply / 「正在输入」只是好看，不能因为它让回答失败


def split_message(text, limit=MAX_MESSAGE_CHARS):
    """Split a long text into parts of at most limit characters, preferably at a line break."""  # 长文字切成每段不超过 limit 字，尽量在换行处切
    text = text or bot_text("empty", "zh")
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
        self.lang = None  # The language is selected per chat / 每个聊天独立选择语言
        self.memory = ShortMemory()
        self.export_translations = {}  # Reuse translations within this topic / 同一话题内复用翻译
        self.export_records = []  # Full turns in the current topic / 当前话题的完整问答
        self.log = ConversationLog(enabled=SAVE_CONVERSATION_LOGS)


def ask_agent(question, memory, lang="zh"):
    """Run the agent with its step-by-step output hidden."""  # 执行 agent，过程输出不印
    with contextlib.redirect_stdout(io.StringIO()):
        return run_agent(question, memory, lang=lang)


def keep_typing(bot, chat_id, stop):
    """Re-send "typing" every 4 seconds until stop is set (the indicator lasts 5 seconds)."""  # 每 4 秒再送一次「正在输入」，直到 stop（这个提示只会亮 5 秒）
    while not stop.is_set():
        bot.typing(chat_id)
        stop.wait(4)


def export_chat(bot, chat_id, state, command):
    """Generate and send a temporary export from the current topic."""  # 从当前话题生成并发送临时导出文件
    records = exportable_records(state.export_records)
    if not records:
        bot.send(chat_id, bot_text("export_empty", state.lang))
        return

    generate, filename = EXPORT_COMMANDS[command]
    bot.send(chat_id, bot_text("export_wait", state.lang))
    error_key = "export_failed"
    try:
        lang = state.lang or "zh"
        records = localized_records(records, lang, state.export_translations)
        with TemporaryDirectory(prefix="finance-agent-export-") as directory:
            path = generate(records, Path(directory) / filename, lang=lang)
            if path is None:
                bot.send(chat_id, bot_text("export_empty", state.lang))
                return
            error_key = "upload_failed"
            bot.send_document(chat_id, path)
    except Exception as e:
        print(f"⚠ {command}：{redact(str(e))}")
        bot.send(chat_id, bot_text(error_key, state.lang))


def show_detail(bot, chat_id, state):
    """Show the last structured answer or clarification in the selected language."""  # 用当前语言显示上一题的结构化答案或反问
    if not state.export_records:
        bot.send(chat_id, bot_text("no_answer", state.lang))
        return

    lang = state.lang or "zh"
    answer = state.export_records[-1]["answer"]
    try:
        if isinstance(answer, dict):
            record = localized_records([{"answer": answer}], lang, state.export_translations)[0]
            text = render_answer(record["answer"], lang=lang)
        elif is_clarification(answer):
            body = answer.split("：" if answer.startswith(CLARIFICATION_PREFIX["zh"]) else ":", 1)[-1].strip()
            record = localized_records([{"answer": body}], lang, state.export_translations)[0]
            text = CLARIFICATION_PREFIX[lang] + record["answer"]
        else:
            text = bot_text("detail_failed", lang)
    except Exception as e:
        print(f"⚠ /detail：{redact(str(e))}")
        text = bot_text("detail_failed", lang)
    bot.send(chat_id, text)


# ========== Handle one update / 处理一则消息 ==========
def handle_update(update, bot, states, ask=ask_agent, allowed=None):
    """Handle one Telegram update. Returns True if it was answered, False if ignored."""  # 处理一则 Telegram 消息。有回应返回 True，被忽略返回 False
    allowed = config.TELEGRAM_ALLOWED_IDS if allowed is None else allowed
    callback = update.get("callback_query")
    if callback:
        user_id = (callback.get("from") or {}).get("id")
        if user_id not in allowed:
            return False

        chat = (callback.get("message") or {}).get("chat") or {}
        chat_id = chat.get("id")
        callback_id = callback.get("id")
        data = callback.get("data")
        if (chat.get("type") != "private" or chat_id is None or not callback_id
                or data not in ("lang:zh", "lang:en")):
            return False

        state = states.setdefault(chat_id, ChatState())
        state.lang = data.split(":", 1)[1]
        try:
            bot.answer_callback(callback_id)
        except RuntimeError as e:
            # An expired spinner must not suppress the language confirmation.
            # 按钮的加载提示过期时，仍然要发送语言切换确认。
            print(f"⚠ Telegram 按钮确认失败：{redact(str(e))}")
        bot.send(chat_id, bot_text("selected", state.lang))
        return True

    msg = update.get("message")
    if not msg:
        return False
    chat_id = msg.get("chat", {}).get("id")
    user_id = (msg.get("from") or {}).get("id")

    # Only private chats with an allowed user. Ignore silently: no reply, no model call, no cost / 只理名单里的人的私聊。静静地忽略：不回、不调用模型、不花钱
    if msg.get("chat", {}).get("type") != "private" or user_id not in allowed:
        print(f"忽略来自 {user_id} 的消息（不在名单里）")
        return False

    state = states.setdefault(chat_id, ChatState())
    text = (msg.get("text") or "").strip()
    if not text:
        bot.send(chat_id, bot_text("text_only", state.lang))
        return True

    lang = TYPED_LANGUAGE.get(text.casefold())
    if lang is not None:
        state.lang = lang
        bot.send(chat_id, bot_text("selected", lang))
        return True

    # Commands, e.g. /new or /new@my_bot / 指令，例如 /new 或 /new@my_bot
    if text.startswith("/"):
        command = text.split()[0].split("@")[0].lower()
        if command == "/start":
            bot.send(chat_id, bot_text("start"), reply_markup=LANGUAGE_KEYBOARD)
        elif command == "/language":
            bot.send(chat_id, bot_text("choose", state.lang, separator=" / "), reply_markup=LANGUAGE_KEYBOARD)
        elif command == "/help":
            bot.send(chat_id, bot_text("help", state.lang, separator="\n\n"))
        elif command == "/new":
            state.memory.clear()
            state.export_records.clear()
            state.log.new_file()
            state.export_translations.clear()
            bot.send(chat_id, bot_text("memory_cleared", state.lang))
        elif command == "/detail":
            show_detail(bot, chat_id, state)
        elif command in EXPORT_COMMANDS:
            export_chat(bot, chat_id, state, command)
        else:
            bot.send(chat_id, bot_text("unknown_command", state.lang))
        return True

    if state.lang is None:
        bot.send(chat_id, bot_text("choose", separator=" / "), reply_markup=LANGUAGE_KEYBOARD)
        return True

    # A question: run the agent while showing "typing" / 一般问题：执行 agent，同时显示「正在输入」
    stop = threading.Event()
    threading.Thread(target=keep_typing, args=(bot, chat_id, stop), daemon=True).start()
    try:
        answer_text, answer, tool_calls = ask(text, state.memory, lang=state.lang)
    except Exception as e:
        answer_text = bot_text("error", state.lang).format(detail=redact(str(e)))
        answer, tool_calls = None, []
    finally:
        stop.set()

    state.export_records.append(conversation_record(text, deepcopy(answer), answer_text))
    state.log.add(text, answer, answer_text)
    if answer is not None:  # Errors are not stored in memory / 出错的不记进记忆
        state.memory.add(text, answer, tool_calls)
    bot.send(chat_id, short_text(answer_text, answer) or bot_text("empty", state.lang))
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
