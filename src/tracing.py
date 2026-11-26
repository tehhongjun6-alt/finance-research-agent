"""唯一和 Langfuse 打交道的地方。

其他文件只用这里的 observe / update_generation / update_span / flush，
不知道背后是 Langfuse。没设定 Langfuse key（或没安装 langfuse）时，
这些函数全部变成"什么都不做"，agent 照常运作。
"""
import json
import os

import config  # noqa: F401  先 import，确保 .env 已经读进来

# 送到 Langfuse 之前要遮掉的值：所有 key，和带邮箱的 SEC User-Agent
_SECRETS = [
    v for v in (
        config.API_KEY,
        config.FRED_API_KEY,
        config.TWELVE_DATA_API_KEY,
        config.SEC_USER_AGENT,
    ) if v
]


def _mask(*, data, **kwargs):
    """把数据里出现的任何秘密值换成 ***。"""
    if not _SECRETS:
        return data
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    if not any(s in text for s in _SECRETS):
        return data  # 没有秘密，原样送出，保留原本的结构
    for s in _SECRETS:
        text = text.replace(s, "***")
    return text


ENABLED = (
    bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
    and os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() != "false"
)

if ENABLED:
    try:
        from langfuse import Langfuse, observe as _observe

        # 先用遮蔽函数建立 client，之后 @observe 会自动用这个 client
        _client = Langfuse(mask=_mask)
    except ImportError:
        print("⚠ 没有安装 langfuse，tracing 已关闭（pip install langfuse）")
        ENABLED = False

if ENABLED:
    def observe(**kwargs):
        return _observe(**kwargs)

    def update_generation(**kwargs):
        _client.update_current_generation(**kwargs)

    def update_span(**kwargs):
        _client.update_current_span(**kwargs)

    def flush():
        _client.flush()

else:
    def observe(**kwargs):
        def decorator(fn):
            return fn
        return decorator

    def update_generation(**kwargs):
        pass

    def update_span(**kwargs):
        pass

    def flush():
        pass
