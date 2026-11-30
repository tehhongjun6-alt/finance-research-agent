"""The only entry point for talking to the model. Switching relay or model only needs .env changes."""  # 和模型通信的唯一入口。换中转站或换模型，只需要改 .env。
import time

import requests

from config import BASE_URL, API_KEY, MODEL, require_model_config
import recorder
from tracing import observe, update_generation

# When the relay hiccups (rate limit, 502, timeout), wait and retry. Each number is the wait in seconds before a retry
# 中转站偶尔出错（限速、502、超时）时，等一下再试。每个数字是重试前等几秒
RETRY_WAITS = [3, 10]
# These status codes mean a transient problem worth retrying; 400/401 mean the request itself is wrong, so retrying won't help
# 这些状态码代表"暂时的问题"，值得重试；400、401 这类是请求本身有错，重试也没用
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def post_with_retry(body):
    """Send the request; on a transient problem wait and retry, at most len(RETRY_WAITS) times."""  # 送出请求；遇到暂时的问题就等一下重试，最多重试 len(RETRY_WAITS) 次。
    for attempt in range(len(RETRY_WAITS) + 1):
        last_try = attempt == len(RETRY_WAITS)
        try:
            resp = requests.post(
                f"{BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {API_KEY}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=300,
            )
        except (requests.Timeout, requests.ConnectionError) as e:
            if last_try:
                raise RuntimeError(f"连不上中转站（已重试 {attempt} 次）：{type(e).__name__}") from None
            problem = type(e).__name__
        else:
            if resp.status_code not in RETRYABLE_STATUS or last_try:
                return resp
            problem = f"HTTP {resp.status_code}"
        wait = RETRY_WAITS[attempt]
        print(f"  ↻ 模型调用遇到 {problem}，{wait} 秒后重试（第 {attempt + 1} 次）")
        time.sleep(wait)


# as_type="generation": Langfuse treats it as a model call and shows the model and token usage
# as_type="generation"：Langfuse 会当作模型调用，显示 model 和 token 用量
# Don't record inputs automatically: the tool specs are identical and long every time, so only messages are recorded
# 不自动记录输入：tools 说明书每次都一样又很长，只记 messages
@observe(as_type="generation", capture_input=False, capture_output=False)
def call_model(messages, tools=None, response_format=None):
    require_model_config()  # No .env: clear message instead of a request to a blank URL / 没有 .env：清楚提示，而不是送请求到空白网址
    update_generation(input=messages, model=MODEL)
    body = {"model": MODEL, "messages": messages}
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format

    resp = post_with_retry(body)
    if resp.status_code != 200:
        update_generation(level="ERROR", status_message=f"HTTP {resp.status_code}")
        raise RuntimeError(f"模型调用失败 {resp.status_code}: {resp.text}")

    data = resp.json()
    if not data.get("choices"):
        raise RuntimeError(f"中转站的回复里没有 choices：{str(data)[:300]}")
    # Called via requests, so Langfuse can't see token usage on its own; pass it in manually / 用 requests 调用，Langfuse 不会自己知道 token 用量，要手动交给它
    usage = data.get("usage") or {}
    recorder.model_call(usage)  # For eval; off normally, does nothing / 给 eval 用；平常没开，不做任何事
    update_generation(
        output=data["choices"][0]["message"],
        usage_details={
            "input": usage.get("prompt_tokens", 0),
            "output": usage.get("completion_tokens", 0),
        },
    )
    return data

if __name__ == "__main__":
    data = call_model([
        {"role": "user", "content": "你好，请用一句话介绍你自己。"}
    ])
    print(data["choices"][0]["message"]["content"])
