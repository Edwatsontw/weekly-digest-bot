"""把每週報告 JSON 轉成 Discord Embed。

這個檔案不連網、不需要 token，可以單獨測試。
報告格式說明見 reports/FORMAT.md。
"""
from __future__ import annotations

import discord

# Discord 的長度上限
FIELD_NAME_MAX = 256
FIELD_VALUE_MAX = 1024
FIELDS_PER_EMBED = 25
EMBED_TOTAL_MAX = 6000
EMBEDS_PER_MESSAGE = 10
CONTENT_MAX = 2000
# 每個 embed 預留一點空間給標題與頁尾，避免剛好卡在上限
EMBED_SOFT_MAX = 5500

SECTION_COLORS = {
    "prep": 0x2ECC71,        # 可提前準備的比賽：綠
    "competitions": 0x3498DB,  # 近期競賽：藍
    "scholarships": 0xF1C40F,  # 獎學金：黃
    "esp32": 0xE67E22,       # ESP32：橘
}
DEFAULT_COLOR = 0x95A5A6
EMPTY_TEXT = "本週無新消息"


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render_item(item: dict) -> tuple[str, str]:
    """回傳 (欄位名稱, 欄位內容)。來源連結一定保留在最後。"""
    name = item.get("name") or "（未命名）"
    if item.get("urgent"):
        name = "⚠️ " + name
    lines = [f"**{k}**：{v}" for k, v in (item.get("fields") or {}).items() if str(v).strip()]
    url = (item.get("url") or "").strip()
    link = f"🔗 [來源]({url})" if url else "🔗 來源：未附"
    body_limit = FIELD_VALUE_MAX - len(link) - 1
    body = _cut("\n".join(lines), body_limit) if lines else ""
    value = f"{body}\n{link}" if body else link
    return _cut(name, FIELD_NAME_MAX), value


def section_embeds(section: dict, date: str) -> list[discord.Embed]:
    """一個區塊可能太長，會拆成好幾個 embed。"""
    title = section.get("title") or "未命名區塊"
    color = SECTION_COLORS.get(section.get("key", ""), DEFAULT_COLOR)
    items = section.get("items") or []
    footer = f"每週資訊追蹤｜{date}"

    def new_embed(part: int) -> discord.Embed:
        e = discord.Embed(title=title if part == 1 else f"{title}（續 {part}）", color=color)
        e.set_footer(text=footer)
        return e

    if not items:
        e = new_embed(1)
        e.description = _cut(section.get("note") or EMPTY_TEXT, 4096)
        return [e]

    embeds = [new_embed(1)]
    note = (section.get("note") or "").strip()
    if note:
        embeds[0].description = _cut(note, 1000)
    for item in items:
        name, value = render_item(item)
        cur = embeds[-1]
        if len(cur.fields) >= FIELDS_PER_EMBED or len(cur) + len(name) + len(value) > EMBED_SOFT_MAX:
            cur = new_embed(len(embeds) + 1)
            embeds.append(cur)
        cur.add_field(name=name, value=value, inline=False)
    return embeds


def header_text(report: dict) -> str:
    date = report.get("date", "")
    summary = (report.get("summary") or "").strip()
    text = f"📬 **每週資訊追蹤｜{date}**"
    if summary:
        text += f"\n\n**本週重點**\n{summary}"
    return _cut(text, CONTENT_MAX)


def report_embeds(report: dict, keys: set[str] | None = None) -> list[discord.Embed]:
    date = report.get("date", "")
    out: list[discord.Embed] = []
    for section in report.get("sections") or []:
        if keys is None or section.get("key") in keys:
            out.extend(section_embeds(section, date))
    return out


def urgent_embeds(report: dict) -> list[discord.Embed]:
    """把所有區塊中標了 urgent 的項目集中成一個（或多個）embed。"""
    items = []
    for section in report.get("sections") or []:
        for item in section.get("items") or []:
            if item.get("urgent"):
                tagged = dict(item)
                tagged["fields"] = {"分類": section.get("title", ""), **(item.get("fields") or {})}
                items.append(tagged)
    pseudo = {
        "key": "urgent",
        "title": "⚠️ 即將截止",
        "note": "" if items else "目前報告裡沒有 14 天內截止的項目。",
        "items": items,
    }
    embeds = section_embeds(pseudo, report.get("date", ""))
    for e in embeds:
        e.color = 0xE74C3C
    return embeds


def batch_embeds(embeds: list[discord.Embed]) -> list[list[discord.Embed]]:
    """依 Discord 單則訊息上限（10 個 embed、合計 6000 字）分批。"""
    batches: list[list[discord.Embed]] = []
    cur: list[discord.Embed] = []
    size = 0
    for e in embeds:
        n = len(e)
        if cur and (len(cur) >= EMBEDS_PER_MESSAGE or size + n > EMBED_TOTAL_MAX):
            batches.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        batches.append(cur)
    return batches


def reminder_embed(item: dict, days_left: int, deadline: str) -> discord.Embed:
    """截止前提醒用的卡片。"""
    when = "明天截止" if days_left == 1 else ("今天截止" if days_left == 0 else f"剩 {days_left} 天截止")
    name, value = render_item(item)
    e = discord.Embed(title=_cut(f"⏰ {when}：{item.get('name') or '（未命名）'}", 256),
                      description=_cut(f"截止日：{deadline}\n{value}", 4000), color=0xE74C3C)
    e.set_footer(text="每週資訊追蹤｜截止前提醒")
    return e


def _snippet(text: str, keyword: str, width: int = 60) -> str:
    """關鍵字前後各一小段，讓人知道為什麼找到這項。"""
    i = (text or "").lower().find(keyword.lower())
    if i < 0:
        return ""
    start = max(0, i - width)
    return ("…" if start else "") + text[start:i + len(keyword) + width].strip() + "…"


def search_embed(keyword: str, rows) -> discord.Embed:
    """/search 的結果卡片。rows 是 store.search 的結果。"""
    e = discord.Embed(title=_cut(f"🔍「{keyword}」找到 {len(rows)} 項", 256), color=0x9B59B6)
    for r in rows[:FIELDS_PER_EMBED]:
        lines = []
        if r["deadline"]:
            lines.append(f"**截止**：{r['deadline']}")
        if r["section"]:
            lines.append(f"**分類**：{r['section']}")
        hit = _snippet(r["page_text"] or "", keyword) if not r["in_name"] else ""
        if hit:
            lines.append(f"**網頁內容**：{hit}")
        lines.append(f"🔗 [來源]({r['url']})")
        e.add_field(name=_cut(r["name"], FIELD_NAME_MAX), value=_cut("\n".join(lines), FIELD_VALUE_MAX), inline=False)
    e.set_footer(text="資料來自每週報告和爬蟲抓的官方網頁")
    return e
