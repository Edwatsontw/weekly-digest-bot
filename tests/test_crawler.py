"""離線測試爬蟲解析、資料庫和 /search 卡片（不連網、不用 token）：python tests/test_crawler.py"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import crawler  # noqa: E402
import render  # noqa: E402
import store  # noqa: E402

html = (ROOT / "tests/samples/contest.html").read_text(encoding="utf-8")
title, text = crawler.extract(html)
assert title == "測試用比賽頁面", title
assert "ESP32" in text and "2027-03-15" in text
assert "不該被存下來" not in text and "版權所有" not in text and "登入" not in text  # 略過 script、nav、footer
assert text.startswith("這是離線測試用的假頁面")                                   # meta 說明放最前面

assert crawler.looks_like_login("https://example.com/member/login")
assert not crawler.looks_like_login("https://example.com/contest/2027")

# 假資料，只用來測資料庫和查詢
db = store.connect(":memory:")
item = {"name": "測試競賽 A", "url": "https://example.com/a", "deadline": "2027-03-15", "fields": {"類型": "硬體"}}
store.upsert(db, item, "可提前準備的比賽", "2027-01-01", title, text, "2027-01-01T20:00:00+08:00")
store.upsert(db, {"name": "測試獎學金 B", "url": "https://example.com/b", "fields": {"對象": "大學生"}},
             "獎學金與補助", "2027-01-01")
store.upsert(db, item, "可提前準備的比賽", "2027-01-08")      # 這次沒爬到，保留舊的網頁內容
assert store.count(db) == 2
rows = store.search(db, "esp32")                              # 只出現在爬到的網頁文字裡
assert [r["name"] for r in rows] == ["測試競賽 A"] and rows[0]["report"] == "2027-01-08"
assert [r["name"] for r in store.search(db, "獎學金")] == ["測試獎學金 B"]
assert store.search(db, "不存在的字") == []
e = render.search_embed("ESP32", rows)
assert "網頁內容" in e.fields[0].value and len(e) <= render.EMBED_TOTAL_MAX


# robots.txt 不允許就不爬（用假的連線，不連網）
class FakeResp:
    def __init__(self, status, body):
        self.status, self._b, self.content_length = status, body, len(body)
        self.headers = {"Content-Type": "text/html; charset=utf-8"}
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def text(self, errors=None): return self._b


class FakeSession:
    def __init__(self): self.hits = []
    def get(self, url, **kw):
        self.hits.append(url)
        if url.endswith("/robots.txt"):
            return FakeResp(200, "User-agent: *\nDisallow: /private/\n")
        return FakeResp(200, html)


crawler.CRAWL_DELAY = 0
s = FakeSession()
c = crawler.Crawler(s)
assert asyncio.run(c.fetch("https://example.com/private/x")) is None
assert asyncio.run(c.fetch("https://example.com/contest"))[0] == "測試用比賽頁面"
assert s.hits.count("https://example.com/robots.txt") == 1                     # robots.txt 只讀一次
assert "https://example.com/private/x" not in s.hits
print(f"OK：解析、robots.txt、資料庫和 /search 都通過（共 {store.count(db)} 筆假資料）")
