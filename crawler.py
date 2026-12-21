"""爬蟲：到每週報告裡每個項目的官方網址抓網頁，存進機器人自己的資料庫。

規則：
- 先讀網站的 robots.txt，不允許就不爬。
- 同一個網站每次間隔至少 CRAWL_DELAY 秒，一次只抓一頁。
- 網址看起來是登入頁就跳過，也不送出任何表單或帳號。
- 只存網頁標題、說明和前 MAX_TEXT 個字，給關鍵字查詢用。
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import aiohttp

import store

USER_AGENT = "weekly-digest-bot/1.0 (personal Discord bot; respects robots.txt)"
CRAWL_DELAY = 3          # 同一個網站兩次請求之間至少幾秒
MAX_TEXT = 3000          # 每頁最多存幾個字
MAX_BYTES = 2_000_000    # 超過就不讀（避免抓到大檔）
LOGIN_HINTS = re.compile(r"login|signin|sign-in|logon|auth|account|member", re.I)
TAIPEI = timezone(timedelta(hours=8))


class _TextParser(HTMLParser):
    """抓 <title>、meta description 和看得到的文字，略過 script/style/nav/footer。"""
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "svg", "form"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.desc, self.parts, self._skip, self._in_title = "", "", [], 0, False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            a = dict(attrs)
            if (a.get("name") or a.get("property") or "").lower() in ("description", "og:description"):
                self.desc = self.desc or (a.get("content") or "").strip()

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.parts.append(data.strip())


def extract(html: str) -> tuple[str, str]:
    """回傳 (網頁標題, 文字節錄)。"""
    p = _TextParser()
    p.feed(html)
    text = re.sub(r"\s+", " ", " ".join(([p.desc] if p.desc else []) + p.parts)).strip()
    return re.sub(r"\s+", " ", p.title).strip(), text[:MAX_TEXT]


def looks_like_login(url: str) -> bool:
    return bool(LOGIN_HINTS.search(urlparse(url).path))


class Crawler:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self.robots: dict[str, RobotFileParser | None] = {}
        self.last_hit: dict[str, float] = {}

    async def _polite_get(self, url: str) -> tuple[int, str]:
        host = urlparse(url).netloc
        wait = self.last_hit.get(host, 0) + CRAWL_DELAY - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self.last_hit[host] = time.monotonic()
        async with self.session.get(url, headers={"User-Agent": USER_AGENT},
                                    timeout=aiohttp.ClientTimeout(total=20)) as resp:
            if resp.content_length and resp.content_length > MAX_BYTES:
                return resp.status, ""
            ctype = resp.headers.get("Content-Type", "")
            if "html" not in ctype and "text" not in ctype:
                return resp.status, ""
            return resp.status, await resp.text(errors="replace")

    async def allowed(self, url: str) -> bool:
        u = urlparse(url)
        base = f"{u.scheme}://{u.netloc}"
        if base not in self.robots:
            rp = RobotFileParser()
            try:
                status, text = await self._polite_get(base + "/robots.txt")
                if status >= 500:
                    self.robots[base] = None          # 讀不到 robots.txt 時保守不爬
                else:
                    rp.parse(text.splitlines() if status == 200 else [])
                    self.robots[base] = rp
            except Exception:
                self.robots[base] = None
        rp = self.robots[base]
        return bool(rp and rp.can_fetch(USER_AGENT, url))

    async def fetch(self, url: str) -> tuple[str, str] | None:
        """回傳 (標題, 文字)；不允許、不是網頁或失敗就回傳 None。"""
        if not url.startswith(("http://", "https://")) or looks_like_login(url):
            return None
        if not await self.allowed(url):
            return None
        status, html = await self._polite_get(url)
        if status != 200 or not html:
            return None
        return extract(html)


async def crawl_report(session: aiohttp.ClientSession, db, report: dict, log=None) -> dict:
    """把一期報告的每個項目存進資料庫，並到官方網址抓網頁內容。回傳統計。"""
    crawler, stats = Crawler(session), {"items": 0, "crawled": 0, "skipped": 0}
    now = datetime.now(TAIPEI).isoformat(timespec="seconds")
    for section in report.get("sections") or []:
        for item in section.get("items") or []:
            if not item.get("url"):
                continue
            stats["items"] += 1
            try:
                got = await crawler.fetch(item["url"])
            except Exception as e:
                got = None
                if log:
                    log.warning("爬取失敗 %s：%s", item["url"], e)
            title, text = got if got else ("", "")
            stats["crawled" if got else "skipped"] += 1
            store.upsert(db, item, section.get("title") or section.get("key", ""),
                         report.get("date", ""), title, text, now if got else "")
    return stats
