"""唯一和 Langfuse 打交道的地方。

其他文件只用这里的 observe / update_generation / update_span / flush，
不知道背后是 Langfuse。没设定 Langfuse key（或没安装 langfuse）时，
这些函数全部变成"什么都不做"，agent 照常运作。
"""
import json
import os

import config  # noqa: F401  先 import，确保 .env 已经读进来

from redact import SECRETS as _SECRETS, has_secret, redact


def _mask(*, data, **kwargs):
    """送到 Langfuse 之前，把数据里出现的任何秘密值换成 ***。"""
    if not _SECRETS:
        return data
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    if not has_secret(text):
        return data  # 没有秘密，原样送出，保留原本的结构
    return redact(text)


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

    def current_trace_id():
        """目前这条 trace 的编号（要在 @observe 的函数里面呼叫）。"""
        return _client.get_current_trace_id()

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

    def current_trace_id():
        return None
