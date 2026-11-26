"""Test read_filing on its own (no agent, no model). / 单独测试 read_filing（不经过 agent、不用模型）。

Usage (from the project root): python notes\test_read_filing.py / 用法（在项目根目录）：python notes\test_read_filing.py
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tools.sec_reader import read_filing  # noqa: E402

# NVIDIA 8-K of 2026-11-12 (5.02 officer or director change) / 英伟达 2026-11-12 的 8-K（5.02 高管或董事变动）
URL_502 = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000082/nvda-20261111.htm"
# NVIDIA 8-K of 2026-11-17 (2.02 results; content is in the exhibit, main document should be short) / 英伟达 2026-11-17 的 8-K（2.02 公布业绩，内容在附件，主文件应该很短）
URL_202 = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/nvda-20261117.htm"


print("========== A. 读 5.02 高管变动 ==========")
r = read_filing(URL_502)
print(f"全文 {r['total_chars']} 字，这次回传 {r['returned_chars']} 字，还有下一段: {r['has_more']}")
print("-" * 40)
print(r["text"])

print("\n========== B. 读 2.02 业绩公告的主文件 ==========")
r = read_filing(URL_202)
print(f"全文 {r['total_chars']} 字，这次回传 {r['returned_chars']} 字")
print("-" * 40)
print(r["text"][:1500])

print("\n========== C. 分页：每次只读 1000 字 ==========")
r1 = read_filing(URL_502, max_chars=1000)
print(f"第 1 段: offset={r1['offset']} 回传 {r1['returned_chars']} 字, has_more={r1['has_more']}, next_offset={r1['next_offset']}")
if r1["has_more"]:
    r2 = read_filing(URL_502, max_chars=1000, offset=r1["next_offset"])
    print(f"第 2 段: offset={r2['offset']} 回传 {r2['returned_chars']} 字, has_more={r2['has_more']}")
    whole = read_filing(URL_502, max_chars=20000)["text"]
    print("两段接起来和全文开头一样:", r1["text"] + r2["text"] == whole[:r2["offset"] + r2["returned_chars"]])

print("\n========== D. 不是 SEC 的网址会被拒绝 ==========")
for bad in ["https://example.com/a.htm", "http://www.sec.gov/Archives/edgar/data/1/a.htm",
            "https://www.sec.gov/files/company_tickers.json"]:
    try:
        read_filing(bad)
        print("  ✗ 没有拒绝:", bad)
    except ValueError as e:
        print("  ✓ 拒绝:", e)
