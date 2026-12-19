"""Offline tests for the Telegram bot: fake bot and fake agent, no network, no model. / Telegram 机器人的离线测试：假的 bot、假的 agent，不上网、不调用模型。

Usage (from the project root): python tests\\test_telegram.py / 用法（在项目根目录）：python tests\\test_telegram.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import requests  # noqa: E402

import config  # noqa: E402
import export_language  # noqa: E402
import report  # noqa: E402
import slides  # noqa: E402
import telegram_bot as tb  # noqa: E402
from log import LOG_DIR, ConversationLog  # noqa: E402
from pptx import Presentation  # noqa: E402

ME = 111
TOKEN = "123456789:AAH-fake-token-for-tests-0123456789abc"
config.TELEGRAM_BOT_TOKEN = TOKEN
import redact  # noqa: E402

redact.SECRETS.append(TOKEN)  # Teach redaction the fake token / 让遮蔽逻辑认得假 token


class FakeBot:
    def __init__(self):
        self.sent = []
        self.markups = []
        self.callbacks = []
        self.documents = []

    def send(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text))
        self.markups.append(reply_markup)

    def send_document(self, chat_id, path):
        self.documents.append((chat_id, path, path.read_bytes()))

    def answer_callback(self, callback_id):
        self.callbacks.append(callback_id)

    def typing(self, chat_id):
        pass


def update(text, user=ME, chat=ME, chat_type="private", uid=1):
    return {"update_id": uid, "message": {"chat": {"id": chat, "type": chat_type}, "from": {"id": user}, "text": text}}


def callback(data, user=ME, chat=ME, chat_type="private"):
    return {"callback_query": {
        "id": "callback-id", "data": data, "from": {"id": user},
        "message": {"chat": {"id": chat, "type": chat_type}},
    }}


ANSWER = {"reply": "OPR 现在是 2.75%。", "answer": "OPR 2.75%", "data": [], "explanation": [], "limitations": []}
asked = []


def fake_ask(question, memory, lang):
    asked.append((question, len(memory), lang))
    return "完整内容：OPR 2.75%\n📊 数据", ANSWER, [{"name": "get_opr", "args": {}, "error": None}]


def new_states(user=ME, lang="zh"):
    s = tb.ChatState()
    s.lang = lang
    s.log = ConversationLog(Path(tempfile.mkdtemp()))  # Write logs to a temp folder / 把记录写到临时文件夹
    return {user: s}


# ========== 1. Who may use it / 谁能用 ==========
print("=== 1. 只有名单里的人能用 ===")
bot, states = FakeBot(), new_states()
assert tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME}) is True
assert bot.sent == [(ME, "OPR 现在是 2.75%。")], bot.sent
print("  ✓ 名单里的人：照常回答，屏幕上只发聊天版回答")

bot, asked[:] = FakeBot(), []
assert tb.handle_update(update("OPR 多少？", user=999, chat=999), bot, {}, fake_ask, allowed={ME}) is False
assert bot.sent == [] and asked == []
print("  ✓ 不在名单里的人：不回、不调用模型（不花钱）")
assert tb.handle_update(update("hi", chat_type="group"), bot, {}, fake_ask, allowed={ME}) is False
assert tb.handle_update({"update_id": 2, "edited_message": {}}, bot, {}, fake_ask, allowed={ME}) is False
assert bot.sent == [] and asked == []
print("  ✓ 群组、不是新消息的更新：忽略")
assert tb.handle_update(update("hi"), bot, {}, fake_ask, allowed=set()) is False
print("  ✓ 名单是空的：没有人能用")

bot, states = FakeBot(), {}
assert tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME}) is True
assert states[ME].lang is None and asked == []
assert bot.sent == [(ME, "请选择语言 / Please choose a language")]
assert bot.markups == [tb.LANGUAGE_KEYBOARD]
assert len(states[ME].memory) == 0 and not states[ME].export_records
print("  ✓ 尚未选语言：发双语提示和按钮，不问模型")

bot, states = FakeBot(), {}
assert not tb.handle_update(callback("lang:en", user=999), bot, states, fake_ask, allowed={ME})
assert not tb.handle_update(callback("lang:en", chat_type="group"), bot, states, fake_ask, allowed={ME})
assert not tb.handle_update(callback("lang:xx"), bot, states, fake_ask, allowed={ME})
assert not states and not bot.callbacks and not bot.sent and not asked

for action, lang, confirmation in (
    ("lang:en", "en", "English selected."),
    ("lang:zh", "zh", "已选择中文。"),
):
    assert tb.handle_update(callback(action), bot, states, fake_ask, allowed={ME})
    assert states[ME].lang == lang and bot.sent[-1] == (ME, confirmation)
assert bot.callbacks == ["callback-id", "callback-id"] and not asked
print("  ✓ 两个按钮都能设置语言；拒绝未授权点击、群聊和无效按钮")

bot, states = FakeBot(), {}
with patch.object(bot, "answer_callback", side_effect=RuntimeError(
    "Bad Request: query is too old and response timeout expired or query ID is invalid"
)) as answer_callback:
    for action, lang, message in (
        ("lang:en", "en", "English selected."),
        ("lang:zh", "zh", "已选择中文。"),
    ):
        assert tb.handle_update(callback(action), bot, states, fake_ask, allowed={ME})
        assert states[ME].lang == lang and bot.sent[-1] == (ME, message)
    assert answer_callback.call_count == 2 and not asked
print("  ✓ Telegram 按钮确认过期时，语言仍切换并正常发送确认消息")

bot, states = FakeBot(), {}
assert not tb.handle_update(update("English", user=999), bot, states, fake_ask, allowed={ME})
assert not states and not bot.sent
assert tb.handle_update(update(" english "), bot, states, fake_ask, allowed={ME})
assert states[ME].lang == "en" and bot.sent[-1][1] == "English selected."
assert tb.handle_update(update("中文"), bot, states, fake_ask, allowed={ME})
assert states[ME].lang == "zh" and bot.sent[-1][1] == "已选择中文。"
assert tb.handle_update(update("English"), bot, states, fake_ask, allowed={ME})
assert states[ME].lang == "en" and not asked and not states[ME].export_records
print("  ✓ 输入 English 或中文也能切换语言，无需调用模型或添加聊天记录")

# ========== 2. Memory and logs / 记忆和记录 ==========
print("\n=== 2. 记忆和记录 ===")
bot, states, asked[:] = FakeBot(), new_states(), []
tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("为什么？"), bot, states, fake_ask, allowed={ME})
assert asked == [("OPR 多少？", 0, "zh"), ("为什么？", 1, "zh")], asked
assert states[ME].memory.turns[0]["tools"][0]["name"] == "get_opr"
assert states[ME].log.path is not None and states[ME].log.path.exists()
print("  ✓ 第二题看得到第一题的记忆；工具记录也存进记忆；完整答案写进 logs")

other = {ME: states[ME], **new_states(user=222)}
tb.handle_update(update("你好", user=222, chat=222), bot, other, fake_ask, allowed={ME, 222})
assert len(other[222].memory) == 1 and len(other[ME].memory) == 2
assert [turn["question"] for turn in other[222].export_records] == ["你好"]
assert [turn["question"] for turn in other[ME].export_records] == ["OPR 多少？", "为什么？"]
print("  ✓ 不同聊天的记忆互相独立")


def failing_ask(question, memory, lang):
    raise RuntimeError(f"boom {TOKEN}")


bot, states = FakeBot(), new_states()
tb.handle_update(update("会出错"), bot, states, failing_ask, allowed={ME})
assert bot.sent[0][1].startswith("出错了") and TOKEN not in bot.sent[0][1], bot.sent
assert len(states[ME].memory) == 0
print("  ✓ agent 出错：回一句出错了（不带 token），不记进记忆，机器人不会当掉")

with tempfile.TemporaryDirectory() as directory:
    paused = tb.ChatState()
    paused.lang = "zh"
    paused.log.log_dir = Path(directory) / "paused"
    bot = FakeBot()
    assert tb.handle_update(update("OPR 多少？"), bot, {ME: paused}, fake_ask, allowed={ME})
    assert bot.sent[-1][1] == ANSWER["reply"] and len(paused.memory) == 1
    assert paused.log.path is None and not paused.log.log_dir.exists()
    full = dict(ANSWER, explanation=["政策利率的背景说明。"], limitations=["只包含已公布的数据。"])

    def ask_for_export(question, memory, lang):
        return "完整研究内容", full, []

    assert tb.handle_update(update("为什么？"), bot, {ME: paused}, ask_for_export, allowed={ME})
    assert [turn["question"] for turn in paused.export_records] == ["OPR 多少？", "为什么？"]
    first, second = paused.export_records
    assert first["time"] and second["time"] and second["display"] == "完整研究内容"
    assert second["answer"] == full
    full["explanation"].clear()
    assert second["answer"]["explanation"] == ["政策利率的背景说明。"]
    assert tb.handle_update(update("/new"), bot, {ME: paused}, fake_ask, allowed={ME})
    assert not paused.export_records and len(paused.memory) == 0 and paused.lang == "zh"
    assert paused.log.path is None and not paused.log.log_dir.exists()
print("  ✓ 当前聊天的完整问答仅保存在内存，/new 清空导出记录")

# ========== 3. Commands / 指令 ==========
print("\n=== 3. 指令 ===")
bot, states = FakeBot(), new_states()
tb.handle_update(update("/detail"), bot, states, fake_ask, allowed={ME})
assert bot.sent[-1][1] == "还没有问过问题。"
tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/detail"), bot, states, fake_ask, allowed={ME})
assert "答案：OPR 2.75%" in bot.sent[-1][1]
print("  ✓ /detail：先说还没问过；问过之后给完整内容")
states[ME].memory.pinned = "以后用令吉"
tb.handle_update(update("/new@finance_research_agent_bot"), bot, states, fake_ask, allowed={ME})
m = states[ME].memory
assert len(m) == 0 and m.pinned == "" and not states[ME].export_records
assert states[ME].lang == "zh" and "清空记忆" in bot.sent[-1][1]
print("  ✓ /new（包括 /new@机器人名）：记忆三区全清")
asked[:] = []
tb.handle_update(update("/help"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/start"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/nope"), bot, states, fake_ask, allowed={ME})
assert asked == [] and "/new" in bot.sent[-3][1] and "不认识" in bot.sent[-1][1]
assert "你好" in bot.sent[-2][1] and "Hi!" in bot.sent[-2][1]
assert bot.markups[-2] == tb.LANGUAGE_KEYBOARD
tb.handle_update(update("/language"), bot, states, fake_ask, allowed={ME})
assert bot.sent[-1] == (ME, "请选择语言")
assert bot.markups[-1] == tb.LANGUAGE_KEYBOARD and states[ME].lang == "zh"
print("  ✓ /start 双语问候，/language 可以重新选语言，指令不会送给模型")
msg = update("x")
del msg["message"]["text"]
tb.handle_update(msg, bot, states, fake_ask, allowed={ME})
assert "文字" in bot.sent[-1][1] and asked == []
print("  ✓ 图片、语音等不是文字：礼貌说明，不送给模型")

assert all(set(translations) == {"zh", "en"} and all(translations.values())
           for translations in tb.BOT_TEXT.values())
bot, states = FakeBot(), new_states(lang="en")
states[ME].memory.pinned = "Keep key points in memory"
states[ME].export_records.append({"question": "Previous question", "answer": ANSWER})
for incoming, expected in (
    ("/help", "Hi!"),
    (None, "I can only read text"),
    ("/unknown", "Unknown command."),
    ("/new", "Memory cleared"),
    ("/detail", "You haven’t asked a question yet."),
    ("/language", "Please choose a language"),
):
    assert tb.handle_update(update(incoming), bot, states, fake_ask, allowed={ME})
    assert bot.sent[-1][1].startswith(expected) and states[ME].lang == "en"
assert not states[ME].memory.pinned and not states[ME].export_records and not asked
assert tb.handle_update(update("throw"), bot, states, failing_ask, allowed={ME})
assert bot.sent[-1][1] == "Something went wrong. Please try again."
assert tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME})
assert asked[-1] == ("OPR 多少？", 0, "en")
calls_to_agent = []
original_agent = tb.run_agent
tb.run_agent = lambda question, memory, lang: calls_to_agent.append((question, len(memory), lang))
try:
    tb.ask_agent("再问一次", states[ME].memory, "en")
finally:
    tb.run_agent = original_agent
assert calls_to_agent == [("再问一次", 1, "en")]
other_chat = 222
assert tb.handle_update(callback("lang:zh", user=other_chat, chat=other_chat),
                        bot, states, fake_ask, allowed={ME, other_chat})
assert states[ME].lang == "en" and states[other_chat].lang == "zh"
assert tb.handle_update(callback("lang:zh"), bot, states, fake_ask, allowed={ME})
assert states[ME].lang == "zh" and bot.sent[-1][1] == "已选择中文。"
print("  ✓ 固定文字随语言切换；/new 保留语言；/language 可重新选择")

# ========== Exports / 导出 ==========
bot, states = FakeBot(), new_states(lang="en")
state = states[ME]
export_calls = []


def fake_export(records, path, *, lang):
    export_calls.append((records, path, lang))
    path.write_bytes(b"fake export")
    return path


def no_questions(*args, **kwargs):
    raise AssertionError("导出指令不应当作为问题交给 Agent")


test_exports = {command: (fake_export, filename) for command, (_, filename) in tb.EXPORT_COMMANDS.items()}
with patch.dict(tb.EXPORT_COMMANDS, test_exports, clear=True):
    assert tb.handle_update(update("/ppt"), bot, states, no_questions, allowed={ME})
    assert bot.sent[-1][1] == tb.BOT_TEXT["export_empty"]["en"] and not export_calls
    state.export_records.extend([
        {"question": "What is the policy rate?", "answer": dict(ANSWER, reply="The rate is 2.75%.")},
        {"question": "Failed question", "answer": None},
    ])
    assert not tb.handle_update(update("/ppt", user=999), bot, states, no_questions, allowed={ME})
    assert not export_calls and not bot.documents
    for command, expected in (("/summary", "summary.md"), ("/slides", "slides.html"), ("/ppt", "slides.pptx")):
        assert tb.handle_update(update(command), bot, states, no_questions, allowed={ME})
        chat, path, payload = bot.documents[-1]
        assert (chat, path.name, payload) == (ME, expected, b"fake export")
        assert bot.sent[-1][1] == tb.BOT_TEXT["export_wait"]["en"]
        assert not path.parent.exists()
    assert len(export_calls) == 3 and all(records == state.export_records[:1] and lang == "en" for records, _, lang in export_calls)

    failed_paths = []

    def failed_generation(records, path, *, lang):
        path.write_bytes(b"incomplete")
        failed_paths.append(path)
        raise RuntimeError("generation failed")

    def failed_upload(chat, path):
        assert path.is_file()
        failed_paths.append(path)
        raise RuntimeError("upload failed")

    with contextlib.redirect_stdout(io.StringIO()), patch.dict(tb.EXPORT_COMMANDS, {
        "/ppt": (failed_generation, "slides.pptx"),
    }):
        tb.handle_update(update("/ppt"), bot, states, no_questions, allowed={ME})
    assert bot.sent[-1][1] == tb.BOT_TEXT["export_failed"]["en"]
    with contextlib.redirect_stdout(io.StringIO()), patch.object(bot, "send_document", failed_upload):
        tb.handle_update(update("/ppt"), bot, states, no_questions, allowed={ME})
    assert bot.sent[-1][1] == tb.BOT_TEXT["upload_failed"]["en"]
    assert len(failed_paths) == 2 and all(not path.parent.exists() for path in failed_paths)
print("  ✓ 三种导出只发给当前聊天；空记录、权限拒绝和失败都已覆盖，临时文件会清理")

# ========== 4. Long messages / 长文字 ==========
print("\n=== 4. 长文字 ===")
assert tb.split_message("短") == ["短"] and tb.split_message("") == ["（没有内容）"]
long_text = "\n".join(f"第 {i} 行" + "字" * 90 for i in range(100))
parts = tb.split_message(long_text)
assert len(parts) > 1 and all(len(p) <= 4096 for p in parts)
assert "".join(parts).replace("\n", "") == long_text.replace("\n", "")
assert all(not p.endswith("第") for p in parts)
print(f"  ✓ {len(long_text)} 字切成 {len(parts)} 段，每段不超过 4096 字，内容不丢")
assert all(len(p) <= 4096 for p in tb.split_message("字" * 10000))
print("  ✓ 没有换行的超长文字也能切")

# ========== 5. Telegram API errors never leak the token / Telegram 出错不泄露 token ==========
print("\n=== 5. token 不外泄 ===")
real_post = tb.requests.post


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def boom(url, **k):
    raise requests.ConnectionError(f"cannot reach {url}")


tb.requests.post = boom
try:
    tb.TelegramBot(TOKEN).call("getMe")
    raise AssertionError("应该出错")
except RuntimeError as e:
    assert TOKEN not in str(e) and TOKEN not in repr(e.__cause__) and e.__cause__ is None, str(e)
print("  ✓ 连不上：错误信息和原始错误都不带 token")
tb.requests.post = lambda url, **k: Resp(401, {"ok": False, "description": f"Unauthorized {TOKEN}"})
try:
    tb.TelegramBot(TOKEN).call("getMe")
    raise AssertionError("应该出错")
except RuntimeError as e:
    assert TOKEN not in str(e) and "401" in str(e), str(e)
print("  ✓ Telegram 回错误（401）：说明状态，不带 token")
calls, methods = [], []


def record_request(url, **kwargs):
    methods.append(url.rsplit("/", 1)[-1])
    calls.append(kwargs["json"])
    return Resp(200, {"ok": True, "result": []})


tb.requests.post = record_request
tb.TelegramBot(TOKEN).get_updates(offset=7)
assert methods[-1] == "getUpdates"
assert calls[-1]["offset"] == 7 and calls[-1]["allowed_updates"] == ["message", "callback_query"]
tb.TelegramBot(TOKEN).answer_callback("callback-id")
assert methods[-1] == "answerCallbackQuery" and calls[-1] == {"callback_query_id": "callback-id"}
print("  ✓ getUpdates 收新消息和按钮点击，answerCallbackQuery 确认收到点击")
calls.clear()
tb.TelegramBot(TOKEN).send(ME, tb.bot_text("start"), reply_markup=tb.LANGUAGE_KEYBOARD)
assert calls == [{"chat_id": ME, "text": tb.bot_text("start"), "reply_markup": {
    "inline_keyboard": [[
        {"text": "中文", "callback_data": "lang:zh"},
        {"text": "English", "callback_data": "lang:en"},
    ]]
}}]
print("  ✓ sendMessage 发送 Telegram 内嵌按钮格式")
def document_request(url, **kwargs):
    assert url.endswith("/sendDocument")
    assert kwargs["data"] == {"chat_id": ME} and "json" not in kwargs
    filename, document = kwargs["files"]["document"]
    assert filename == "summary.md" and document.read() == b"markdown"
    return Resp(200, {"ok": True, "result": {}})


with tempfile.TemporaryDirectory() as directory:
    document_path = Path(directory) / "summary.md"
    document_path.write_bytes(b"markdown")
    with patch.object(tb.requests, "post", document_request):
        tb.TelegramBot(TOKEN).send_document(ME, document_path)
print("  ✓ sendDocument 用 multipart 上传文件并附上当前 chat_id")
tb.requests.post = real_post

# ========== 6. The main loop / 主循环 ==========
print("\n=== 6. 主循环 ===")


class LoopBot(FakeBot):
    def __init__(self, batches):
        super().__init__()
        self.batches, self.offsets = list(batches), []

    def get_updates(self, offset=None):
        self.offsets.append(offset)
        item = self.batches.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


tb.time.sleep = lambda s: None
loop_bot = LoopBot([RuntimeError("Telegram 连不上（ConnectionError）"),
                    [update("会出错", uid=10), update("OPR 多少？", uid=11)], []])


def flaky_ask(question, memory, lang):
    if question == "会出错":
        raise RuntimeError("boom")
    return fake_ask(question, memory, lang)


rounds = {"n": 0}


def stop_after_3():
    rounds["n"] += 1
    return rounds["n"] > 3


config.TELEGRAM_ALLOWED_IDS = {ME}
tb.run(loop_bot, states=new_states(), ask=flaky_ask, should_stop=stop_after_3)
assert loop_bot.offsets == [None, None, 12], loop_bot.offsets
assert [t for _, t in loop_bot.sent][0].startswith("出错了") and loop_bot.sent[1][1] == "OPR 现在是 2.75%。"
print("  ✓ 网络出错：等一下再试；某一则出错：回出错了，继续处理下一则；offset 往前走不会重复")

# ========== 7. Export integration / 导出整合测试 ==========
def fake_research(question, memory, lang):
    return "完整研究回答", dict(
        ANSWER,
        data=[{"item": "政策利率", "value": "2.75%", "date": "2026-12-19", "source": "BNM",
               "url": "https://example.test/policy"}],
        explanation=["演示用研究背景。"],
        limitations=["演示用数据限制。"],
    ), []


def fake_export_model(messages, **kwargs):
    prompt = messages[0]["content"]
    if report.EXPORT_LANGUAGE_RULE["en"] in prompt:
        title, point = "Interest Rate Research", "The policy rate is 2.75%."
    else:
        assert report.EXPORT_LANGUAGE_RULE["zh"] in prompt
        title, point = "利率研究", "政策利率是 2.75%。"
    return {"choices": [{"message": {"content": json.dumps({
        "title": title, "points": [point],
        "highlights": [], "chart": None, "events": [],
    }, ensure_ascii=False)}}]}


attachments, chat_messages = [], []


def fake_telegram_request(url, **kwargs):
    method = url.rsplit("/", 1)[-1]
    if method == "sendDocument":
        filename, document = kwargs["files"]["document"]
        attachments.append((kwargs["data"]["chat_id"], filename, document.read()))
    elif method == "sendMessage":
        chat_messages.append(kwargs["json"])
    else:
        assert method in ("answerCallbackQuery", "sendChatAction"), method
    return Resp(200, {"ok": True, "result": {}})


logs_before = set(LOG_DIR.iterdir()) if LOG_DIR.exists() else set()
bot = tb.TelegramBot(TOKEN)
states = {}
other_user = 222
first_question = "马来西亚的政策利率是多少？"
second_question = "这个政策利率有什么影响？"
other_question = "What are recent U.S. mortgage rates?"
english_first = "What is the policy rate in Malaysia?"
english_second = "How does this policy rate affect borrowers?"
translated = {
    first_question: english_first, second_question: english_second,
    other_question: "美国房贷利率最近如何？",
    ANSWER["reply"]: "The OPR is 2.75%.", "政策利率": "Policy rate",
    "演示用研究背景。": "Example research context.", "演示用数据限制。": "Example data limitation.",
}
translation_batches = []


def fake_translation_model(messages, **kwargs):
    inputs = json.loads(messages[0]["content"].split("\n\n", 1)[1])
    translation_batches.append(inputs)
    return {"choices": [{"message": {"content": json.dumps({
        "translations": [translated[value] for value in inputs],
    }, ensure_ascii=False)}}]}
with tempfile.TemporaryDirectory() as directory, (
    patch.object(tb.requests, "post", fake_telegram_request)
), patch.object(report, "call_model", fake_export_model), (
    patch.object(slides, "call_model", fake_export_model)
), patch.object(export_language, "call_model", fake_translation_model), patch.object(tb, "TemporaryDirectory", lambda **kwargs: tempfile.TemporaryDirectory(dir=directory, **kwargs)):
    allowed = {ME, other_user}
    for user, question in ((ME, first_question), (ME, second_question), (other_user, other_question)):
        if user not in states:
            assert tb.handle_update(callback("lang:zh", user=user, chat=user), bot, states, fake_research, allowed)
        assert tb.handle_update(update(question, user=user, chat=user), bot, states, fake_research, allowed)
    assert tb.handle_update(callback("lang:en"), bot, states, fake_research, allowed)
    assert tb.handle_update(update("/detail"), bot, states, fake_research, allowed)
    assert "Answer: OPR 2.75%" in chat_messages[-1]["text"]
    assert "Example data limitation." in chat_messages[-1]["text"]
    for command in ("/summary", "/slides", "/ppt"):
        assert tb.handle_update(update(command), bot, states, fake_research, allowed)
    assert [(chat, name) for chat, name, _ in attachments] == [
        (ME, "summary.md"), (ME, "slides.html"), (ME, "slides.pptx"),
    ]
    markdown = attachments[0][2].decode("utf-8")
    html = attachments[1][2].decode("utf-8")
    deck = Presentation(io.BytesIO(attachments[2][2]))
    deck_text = " ".join(shape.text_frame.text for slide in deck.slides for shape in slide.shapes
                         if shape.has_text_frame)
    for content in (markdown, html, deck_text):
        assert english_first in content and english_second in content and other_question not in content
        assert first_question not in content and second_question not in content
        assert "政策利率" not in content and "演示用" not in content
        assert "https://example.test/policy" in content and "2.75%" in content and "2026-12-19" in content
    assert len(translation_batches) == 2
    assert "# Interest Rate Research" in markdown and "## Questions asked" in markdown
    assert '<html lang="en">' in html and "Key takeaways" in html and "← → Navigate" in html
    assert "Interest Rate Research" in deck_text and "Financial Research Agent" in deck_text
    for content in (markdown, html, deck_text):
        assert "The policy rate is 2.75%." in content and "Data limitations" in content
    assert "## 数据限制" not in markdown
    assert "<h3>数据限制</h3>" not in html
    assert "来源与限制" not in deck_text
    assert "Example data limitation." in markdown and "Example data limitation." in deck_text
    assert not list(Path(directory).iterdir())

    assert tb.handle_update(update("/new"), bot, states, fake_research, allowed)
    for command in ("/summary", "/slides", "/ppt"):
        assert tb.handle_update(update(command), bot, states, fake_research, allowed)
        assert chat_messages[-1]["text"] == tb.BOT_TEXT["export_empty"]["en"]
    assert len(attachments) == 3 and states[ME].lang == "en" and not states[ME].export_translations
    for command in ("/summary", "/slides", "/ppt"):
        assert tb.handle_update(update(command, user=other_user, chat=other_user), bot, states,
                                fake_research, allowed)
    assert [(chat, name) for chat, name, _ in attachments[-3:]] == [
        (other_user, "summary.md"), (other_user, "slides.html"), (other_user, "slides.pptx"),
    ]
    md_zh = attachments[-3][2].decode("utf-8")
    html_zh = attachments[-2][2].decode("utf-8")
    deck_zh = Presentation(io.BytesIO(attachments[-1][2]))
    deck_text_zh = " ".join(shape.text_frame.text for slide in deck_zh.slides for shape in slide.shapes
                            if shape.has_text_frame)
    for content in (md_zh, html_zh, deck_text_zh):
        assert translated[other_question] in content and other_question not in content
        assert english_first not in content and "https://example.test/policy" in content
    assert "# 利率研究" in md_zh and "## 问过的问题" in md_zh
    assert '<html lang="zh">' in html_zh and "这次聊了什么" in html_zh
    assert "金融研究 Agent" in deck_text_zh and "这次聊了什么" in deck_text_zh
    assert not list(Path(directory).iterdir())
with patch.object(export_language, "call_model", return_value={"choices": [
    {"message": {"content": '{"translations":["The rate is 9.75%."]}'}}]
}):
    cache = {}
    try:
        export_language.localized_records([{"answer": "利率是 2.75%。"}], "en", cache)
    except ValueError:
        assert not cache
    else:
        raise AssertionError("翻译改动原始数字时必须拒绝")
assert logs_before == (set(LOG_DIR.iterdir()) if LOG_DIR.exists() else set())
print("  ✓ 从 Telegram 问答到三种附件的完整离线路径通过；聊天隔离、/new、清理和暂停日志都已验证")

print("\n全部通过 ✅")
