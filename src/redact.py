"""Redact secrets: any text leaving the program (terminal, model, logs, Langfuse) / 遮蔽秘密值：任何要离开程序的文字（印到终端、交给模型、写进 logs、送去 Langfuse），
has its keys replaced with *** first. / 先把 key 换成 ***。

This is the "exit safeguard": tools should keep keys out of their error messages themselves, / 这是"出口保险"：工具自己应该不让 key 出现在错误信息里，
and if one slips (e.g. a tool added later), this catches it in one place. / 万一哪里漏了（例如以后新加的工具），这里统一挡住。
"""
import config

# Values to redact: every key, plus the SEC User-Agent that contains an email / 要遮掉的值：所有 key，和带邮箱的 SEC User-Agent
SECRETS = [
    v for v in (
        config.API_KEY,
        config.FRED_API_KEY,
        config.TWELVE_DATA_API_KEY,
        config.SEC_USER_AGENT,
        config.TELEGRAM_BOT_TOKEN,  # The token sits in every Telegram URL / token 在每个 Telegram 网址里
    ) if v
]


def redact(text):
    """Replace secret values in text with ***. Non-text is returned unchanged."""  # 把文字里的秘密值换成 ***。不是文字就原样返回。
    if not isinstance(text, str):
        return text
    for s in SECRETS:
        text = text.replace(s, "***")
    return text


def has_secret(text):
    return isinstance(text, str) and any(s in text for s in SECRETS)
