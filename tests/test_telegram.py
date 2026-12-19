"""Offline tests for the Telegram bot: fake bot and fake agent, no network, no model. / Telegram 机器人的离线测试：假的 bot、假的 agent，不上网、不调用模型。

Usage (from the project root): python tests\\test_telegram.py / 用法（在项目根目录）：python tests\\test_telegram.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import requests  # noqa: E402

import config  # noqa: E402
import telegram_bot as tb  # noqa: E402
from log import ConversationLog  # noqa: E402

ME = 111
TOKEN = "123456789:AAH-fake-token-for-tests-0123456789abc"
config.TELEGRAM_BOT_TOKEN = TOKEN
import redact  # noqa: E402

redact.SECRETS.append(TOKEN)  # redact read the real .env at import; teach it the fake token / redact 在 import 时读的是真的 .env，这里让它也认得假 token


class FakeBot:
    def __init__(self):
        self.sent = []

    def send(self, chat_id, text):
        self.sent.append((chat_id, text))

    def typing(self, chat_id):
        pass


def update(text, user=ME, chat=ME, chat_type="private", uid=1):
    return {"update_id": uid, "message": {"chat": {"id": chat, "type": chat_type}, "from": {"id": user}, "text": text}}


ANSWER = {"reply": "OPR 现在是 2.75%。", "answer": "OPR 2.75%", "data": [], "explanation": [], "limitations": []}
asked = []


def fake_ask(question, memory):
    asked.append((question, len(memory)))
    return "完整内容：OPR 2.75%\n📊 数据", ANSWER, [{"name": "get_opr", "args": {}, "error": None}]


def new_states():
    s = tb.ChatState()
    s.log = ConversationLog(Path(tempfile.mkdtemp()))  # Logs go to a temp folder, not logs/ / 记录写进临时文件夹，不碰 logs/
    return {ME: s}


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

# ========== 2. Memory and logs / 记忆和记录 ==========
print("\n=== 2. 记忆和记录 ===")
bot, states, asked[:] = FakeBot(), new_states(), []
tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("为什么？"), bot, states, fake_ask, allowed={ME})
assert asked == [("OPR 多少？", 0), ("为什么？", 1)], asked
assert states[ME].memory.turns[0]["tools"][0]["name"] == "get_opr"
assert states[ME].log.path is not None and states[ME].log.path.exists()
print("  ✓ 第二题看得到第一题的记忆；工具记录也存进记忆；完整答案写进 logs")

other = {ME: states[ME]}
tb.handle_update(update("你好", user=222, chat=222), bot, other, fake_ask, allowed={ME, 222})
assert len(other[222].memory) == 1 and len(other[ME].memory) == 2
print("  ✓ 不同聊天的记忆互相独立")


def failing_ask(question, memory):
    raise RuntimeError(f"boom {TOKEN}")


bot, states = FakeBot(), new_states()
tb.handle_update(update("会出错"), bot, states, failing_ask, allowed={ME})
assert bot.sent[0][1].startswith("出错了") and TOKEN not in bot.sent[0][1], bot.sent
assert len(states[ME].memory) == 0
print("  ✓ agent 出错：回一句出错了（不带 token），不记进记忆，机器人不会当掉")

# ========== 3. Commands / 指令 ==========
print("\n=== 3. 指令 ===")
bot, states = FakeBot(), new_states()
tb.handle_update(update("/detail"), bot, states, fake_ask, allowed={ME})
assert bot.sent[-1][1] == "还没有问过问题。"
tb.handle_update(update("OPR 多少？"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/detail"), bot, states, fake_ask, allowed={ME})
assert bot.sent[-1][1].startswith("完整内容：OPR 2.75%")
print("  ✓ /detail：先说还没问过；问过之后给完整内容")
states[ME].memory.pinned = "以后用令吉"
tb.handle_update(update("/new@finance_research_agent_bot"), bot, states, fake_ask, allowed={ME})
m = states[ME].memory
assert len(m) == 0 and m.pinned == "" and states[ME].last_full is None and "清空记忆" in bot.sent[-1][1]
print("  ✓ /new（包括 /new@机器人名）：记忆三区全清")
asked[:] = []
tb.handle_update(update("/help"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/start"), bot, states, fake_ask, allowed={ME})
tb.handle_update(update("/nope"), bot, states, fake_ask, allowed={ME})
assert asked == [] and "/new" in bot.sent[-3][1] and "不认识" in bot.sent[-1][1]
print("  ✓ /help、/start 给说明；不认识的指令不会当成问题送给模型")
msg = update("x")
del msg["message"]["text"]
tb.handle_update(msg, bot, states, fake_ask, allowed={ME})
assert "文字" in bot.sent[-1][1] and asked == []
print("  ✓ 图片、语音等不是文字：礼貌说明，不送给模型")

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
calls = []
tb.requests.post = lambda url, **k: calls.append(k["json"]) or Resp(200, {"ok": True, "result": []})
tb.TelegramBot(TOKEN).get_updates(offset=7)
assert calls[0]["offset"] == 7 and calls[0]["allowed_updates"] == ["message"]
print("  ✓ getUpdates 带上 offset，只收新消息")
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


def flaky_ask(question, memory):
    if question == "会出错":
        raise RuntimeError("boom")
    return fake_ask(question, memory)


rounds = {"n": 0}


def stop_after_3():
    rounds["n"] += 1
    return rounds["n"] > 3


config.TELEGRAM_ALLOWED_IDS = {ME}
tb.run(loop_bot, states=new_states(), ask=flaky_ask, should_stop=stop_after_3)
assert loop_bot.offsets == [None, None, 12], loop_bot.offsets
assert [t for _, t in loop_bot.sent][0].startswith("出错了") and loop_bot.sent[1][1] == "OPR 现在是 2.75%。"
print("  ✓ 网络出错：等一下再试；某一则出错：回出错了，继续处理下一则；offset 往前走不会重复")

print("\n全部通过 ✅")
