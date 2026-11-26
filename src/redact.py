"""遮蔽秘密值：任何要离开程序的文字（印到终端、交给模型、写进 logs、送去 Langfuse），
先把 key 换成 ***。

这是"出口保险"：工具自己应该不让 key 出现在错误信息里，
万一哪里漏了（例如以后新加的工具），这里统一挡住。
"""
import config

# 要遮掉的值：所有 key，和带邮箱的 SEC User-Agent
SECRETS = [
    v for v in (
        config.API_KEY,
        config.FRED_API_KEY,
        config.TWELVE_DATA_API_KEY,
        config.SEC_USER_AGENT,
    ) if v
]


def redact(text):
    """把文字里的秘密值换成 ***。不是文字就原样返回。"""
    if not isinstance(text, str):
        return text
    for s in SECRETS:
        text = text.replace(s, "***")
    return text


def has_secret(text):
    return isinstance(text, str) and any(s in text for s in SECRETS)
