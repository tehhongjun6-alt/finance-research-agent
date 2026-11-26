"""The only place that talks to Langfuse. / 唯一和 Langfuse 打交道的地方。

Other files only use observe / update_generation / update_span / flush from here, / 其他文件只用这里的 observe / update_generation / update_span / flush，
without knowing Langfuse is behind them. With no Langfuse keys (or langfuse not installed), / 不知道背后是 Langfuse。没设定 Langfuse key（或没安装 langfuse）时，
all of these become no-ops and the agent works as usual. / 这些函数全部变成"什么都不做"，agent 照常运作。
"""
import json
import os

import config  # noqa: F401  import first so .env is loaded / 先 import，确保 .env 已经读进来

from redact import SECRETS as _SECRETS, has_secret, redact


def _mask(*, data, **kwargs):
    """Replace any secret values in the data with *** before sending it to Langfuse."""  # 送到 Langfuse 之前，把数据里出现的任何秘密值换成 ***。
    if not _SECRETS:
        return data
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    if not has_secret(text):
        return data  # No secrets: send as-is, keeping the original structure / 没有秘密，原样送出，保留原本的结构
    return redact(text)


ENABLED = (
    bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
    and os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() != "false"
)

if ENABLED:
    try:
        from langfuse import Langfuse, observe as _observe

        # Create the client with the mask function first; @observe then uses this client automatically / 先用遮蔽函数建立 client，之后 @observe 会自动用这个 client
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
        """ID of the current trace (call inside an @observe function)."""  # 目前这条 trace 的编号（要在 @observe 的函数里面呼叫）。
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
