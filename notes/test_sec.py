import os
import requests
from dotenv import load_dotenv

load_dotenv()

HEADERS = {"User-Agent": os.environ["SEC_USER_AGENT"]}


# ========== Test A: ticker -> CIK / 测试 A：股票代码 → CIK ==========
print("========== A. 找公司 ==========")
resp = requests.get("https://www.sec.gov/files/company_tickers.json", headers=HEADERS, timeout=30)
companies = resp.json()
print("总共几家公司:", len(companies))

for c in companies.values():
    if c["ticker"] == "AAPL":
        print("找到:", c)
        cik = str(c["cik_str"]).zfill(10)   # Zero-pad to 10 digits / 补零到 10 位
        print("补零后的 CIK:", cik)


# ========== Test B: list filings by CIK / 测试 B：用 CIK 查文件清单 ==========
print("\n========== B. 苹果最近交的文件 ==========")
resp = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=HEADERS, timeout=30)
data = resp.json()
print("公司名:", data["name"])

recent = data["filings"]["recent"]
for i in range(10):
    print(recent["form"][i], recent["filingDate"][i], recent["primaryDocument"][i])
