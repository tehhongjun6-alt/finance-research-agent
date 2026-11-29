"""read_filing's section jump: find the real section, not the table of contents. / read_filing 的跳章节：找到真正的章节，不是目录。

Fake filing, no network, no cost. / 假的文件，不上网、不花钱。
Usage (from the project root): python tests\\test_sec_sections.py / 用法（在项目根目录）：python tests\\test_sec_sections.py
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tools import sec_reader  # noqa: E402

URL = "https://www.sec.gov/Archives/edgar/data/1/000000000000000001/x-10k.htm"
risk_body = "Risk paragraph. " * 2000  # About 32,000 characters / 约 32,000 字
html = (
    "<p>Table of Contents</p>"
    "<p>Item 1.</p><p>Business</p><p>Item 1A.</p><p>Risk Factors</p><p>Item 7.</p><p>MD&amp;A</p>"
    "<p>Item 1. Business</p><p>We make things.</p>"
    f"<p>Item 1A. Risk Factors</p><p>{risk_body}</p>"
    "<p>Item 7. Management's Discussion</p><p>Sales went up.</p>"
)
sec_reader.fetch_text = lambda url: html

r = sec_reader.read_filing(URL, max_chars=15000, section="Item 1a.")
assert r["text"].startswith("Item 1A. Risk Factors"), r["text"][:80]
assert r["section"]["item"] == "1A" and r["section"]["chars_left_in_section"] > 0
print("  ✓ 跳过目录，直接到真正的 Item 1A；写法 Item 1a. 也认得")

r2 = sec_reader.read_filing(URL, max_chars=15000, section="1A", offset=r["next_offset"])
assert r2["offset"] == r["next_offset"]
print("  ✓ 读下一页：带 section 和 next_offset，从上次停的地方接着读")

r = sec_reader.read_filing(URL, max_chars=15000, section="7")
assert r["section"]["chars_left_in_section"] == 0 and "Sales went up." in r["text"]
assert "Risk paragraph" not in r["text"]
print("  ✓ 短章节一次读完，标明这一章已读完")

try:
    sec_reader.read_filing(URL, section="5.02")
    raise AssertionError("应该出错")
except ValueError as e:
    assert "5.02" in str(e) and "1A" in str(e), e
print("  ✓ 找不到的章节：清楚说明，并列出找得到的章节")

r = sec_reader.read_filing(URL, max_chars=2000)
assert r["offset"] == 0 and "section" not in r
print("  ✓ 不给 section：和以前一样从头读")

print("\n全部通过 ✅")
