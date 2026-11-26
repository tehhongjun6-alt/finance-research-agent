"""Bank Negara Malaysia OpenAPI tools. Free, no key needed."""  # Bank Negara Malaysia OpenAPI 工具。免费，不需要 key。
import requests

BNM_BASE = "https://api.bnm.gov.my/public"
BNM_HEADERS = {"Accept": "application/vnd.BNM.API.v1+json"}


def bnm_get(path):
    resp = requests.get(f"{BNM_BASE}{path}", headers=BNM_HEADERS, timeout=20)
    resp.raise_for_status()
    return resp.json()["data"]


# ========== Tool functions / 工具函数 ==========

def get_opr():
    return bnm_get("/opr")


def get_opr_history(year):
    return bnm_get(f"/opr/year/{year}")


def get_exchange_rate(currency_code):
    return bnm_get(f"/exchange-rate/{currency_code.upper()}")


# ========== For code: name -> function / 给代码用：名字 → 函数 ==========

TOOL_FUNCTIONS = {
    "get_opr": get_opr,
    "get_opr_history": get_opr_history,
    "get_exchange_rate": get_exchange_rate,
}


# ========== For the model: tool specs / 给模型看：说明书 ==========

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_opr",
            "description": "获取马来西亚国家银行最新公布的 OPR（隔夜政策利率），包括利率、公布日期和变动幅度。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_opr_history",
            "description": "获取某一年内马来西亚国家银行所有的 OPR 决议记录（每次会议的日期、利率、变动）。用于分析利率走势。",
            "parameters": {
                "type": "object",
                "properties": {
                    "year": {"type": "integer", "description": "年份，例如 2024"},
                },
                "required": ["year"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_exchange_rate",
            "description": "获取令吉 (MYR) 兑某种外币的最新汇率，返回银行买入价和卖出价，单位是每 1 单位外币兑多少令吉。",
            "parameters": {
                "type": "object",
                "properties": {
                    "currency_code": {
                        "type": "string",
                        "description": "ISO 4217 货币代码，例如 USD、SGD、CNY、EUR、JPY",
                    },
                },
                "required": ["currency_code"],
            },
        },
    },
]