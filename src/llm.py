"""和模型通信的唯一入口。换中转站或换模型，只需要改 .env。"""
import requests

from config import BASE_URL, API_KEY, MODEL

def call_model(messages, tools=None, response_format=None):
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
        timeout=120,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"模型调用失败 {resp.status_code}: {resp.text}")
    return resp.json()

if __name__ == "__main__":
    data = call_model([
        {"role": "user", "content": "你好，请用一句话介绍你自己。"}
    ])
    print(data["choices"][0]["message"]["content"])