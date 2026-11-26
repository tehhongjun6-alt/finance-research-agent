"""和模型通信的唯一入口。换中转站或换模型，只需要改 .env。"""
import requests

from config import BASE_URL, API_KEY, MODEL
import recorder
from tracing import observe, update_generation

# as_type="generation"：Langfuse 会当作模型调用，显示 model 和 token 用量
# 不自动记录输入：tools 说明书每次都一样又很长，只记 messages
@observe(as_type="generation", capture_input=False, capture_output=False)
def call_model(messages, tools=None, response_format=None):
    update_generation(input=messages, model=MODEL)
    body = {"model": MODEL, "messages": messages}
    if tools:
        body["tools"] = tools
    if response_format:
        body["response_format"] = response_format

    resp = requests.post(
        f"{BASE_URL}/chat/completions",
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
        json=body,
        timeout=300,
    )
    if resp.status_code != 200:
        update_generation(level="ERROR", status_message=f"HTTP {resp.status_code}")
        raise RuntimeError(f"模型调用失败 {resp.status_code}: {resp.text}")

    data = resp.json()
    # 用 requests 调用，Langfuse 不会自己知道 token 用量，要手动交给它
    usage = data.get("usage") or {}
    recorder.model_call(usage)  # 给 eval 用；平常没开，不做任何事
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
