import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()

URL = "https://api.stlouisfed.org/fred/series/observations"
KEY = os.environ["FRED_API_KEY"]


def show(title, params):
    params = {**params, "api_key": KEY, "file_type": "json"}
    resp = requests.get(URL, params=params, timeout=20)
    print(f"\n========== {title} ==========")
    for o in resp.json()["observations"]:
        print(o["date"], o["value"])


# Test A: raw CPI values (an index, not the inflation rate) / 测试 A：CPI 原始数值（指数，不是通胀率）
show("A. CPI 原始数值", {
    "series_id": "CPIAUCSL",
    "sort_order": "desc",
    "limit": 3,
})

# Test B: same CPI with units=pc1 (year-over-year -> inflation rate) / 测试 B：同一个 CPI，加上 units=pc1（和去年同期比 → 通胀率）
show("B. CPI 加上 units=pc1（通胀率 %）", {
    "series_id": "CPIAUCSL",
    "units": "pc1",
    "sort_order": "desc",
    "limit": 3,
})

# Test C: unemployment rate for 2020 only / 测试 C：只要 2020 年的失业率
show("C. 2020 年失业率", {
    "series_id": "UNRATE",
    "observation_start": "2020-01-01",
    "observation_end": "2020-12-31",
    "sort_order": "asc",
})