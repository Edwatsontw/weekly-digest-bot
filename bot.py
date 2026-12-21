"""每週資訊追蹤 Discord 機器人。

- 啟動時檢查一次 GitHub repo 裡的 reports/index.json，之後每週固定一天（預設星期一 08:00）再檢查，
  有還沒推過的新報告就推到指定頻道。
- 斜線指令：/digest /prep /deadlines /history /check
設定寫在同資料夾的 .env（參考 .env.example）。
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import render
import reminders
import crawler
import store

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(HERE / "bot.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("digest-bot")


def need(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        log.error("設定檔 .env 缺少 %s，請參考 .env.example 填寫。", name)
        sys.exit(1)
    return value


TOKEN = need("DISCORD_TOKEN")
CHANNEL_ID = int(need("CHANNEL_ID"))
REPO = need("GITHUB_REPO")                      # 例如 Edwatsontw/weekly-digest-bot
BRANCH = os.getenv("GITHUB_BRANCH", "main").strip() or "main"
TAIPEI = timezone(timedelta(hours=8))           # 台灣沒有日光節約時間，固定 UTC+8
WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]
PUSH_WEEKDAY = int(os.getenv("PUSH_WEEKDAY", "1"))  # 1=星期一 … 7=星期日
if not 1 <= PUSH_WEEKDAY <= 7:
    log.error("PUSH_WEEKDAY 要填 1～7（1 是星期一）。")
    sys.exit(1)
try:
    _h, _m = (int(x) for x in os.getenv("PUSH_TIME", "08:00").strip().split(":"))
    PUSH_TIME = dtime(hour=_h, minute=_m, tzinfo=TAIPEI)
except ValueError:
    log.error("PUSH_TIME 格式要像 08:00。")
    sys.exit(1)
GUILD_ID = os.getenv("GUILD_ID", "").strip()   # 填了的話，斜線指令會立刻出現
# 截止前提醒：每天這個時間檢查一次，剩 REMIND_DAYS 裡的天數就提醒（預設 7 天和 1 天）
REMIND_DAYS = reminders.parse_days(os.getenv("REMIND_DAYS", "7,1"))
try:
    _rh, _rm = (int(x) for x in os.getenv("REMIND_TIME", "09:00").strip().split(":"))
    REMIND_TIME = dtime(hour=_rh, minute=_rm, tzinfo=TAIPEI)
except ValueError:
    log.error("REMIND_TIME 格式要像 09:00。")
    sys.exit(1)

RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
STATE_FILE = HERE / "state.json"
DB_FILE = HERE / "digest.db"   # 爬蟲建立的資料庫，只在這台電腦上


# ---------- 狀態（記錄推過哪一期） ----------
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- 讀 GitHub ----------
async def fetch_json(session: aiohttp.ClientSession, path: str):
    # 加時間參數，盡量避開 raw.githubusercontent.com 的快取
    url = f"{RAW_BASE}{path}?t={int(time.time())}"
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
        if resp.status == 404:
            return None
        resp.raise_for_status()
        return json.loads(await resp.text(encoding="utf-8"))


async def get_index(session) -> list[dict]:
    data = await fetch_json(session, "reports/index.json")
    reports = (data or {}).get("reports") or []
    return sorted(reports, key=lambda r: r.get("date", ""), reverse=True)


async def get_report(session, entry: dict) -> dict | None:
    return await fetch_json(session, entry["file"])


# ---------- 機器人 ----------
class DigestBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.state = load_state()
        self.db = store.connect(DB_FILE)
        self.building = False

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession()
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("斜線指令已同步到伺服器 %s", GUILD_ID)
        else:
            await self.tree.sync()
            log.info("斜線指令已全域同步（第一次可能要等一段時間才出現）")
        self.weekly_push.start()
        self.daily_remind.start()
        self.loop.create_task(self.startup_check())

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    async def on_ready(self):
        log.info("已登入：%s（每週%s %s 檢查 %s）", self.user,
                 WEEKDAYS[PUSH_WEEKDAY - 1], PUSH_TIME.strftime("%H:%M"), REPO)

    async def latest_report(self) -> dict | None:
        index = await get_index(self.http_session)
        return await get_report(self.http_session, index[0]) if index else None

    async def check_new(self) -> str:
        """有新報告就推送，回傳一句狀態說明。"""
        index = await get_index(self.http_session)
        if not index:
            return "repo 裡還沒有任何報告。"
        latest = index[0]
        if self.state.get("last_posted") == latest["date"]:
            return f"沒有新報告（最新一期 {latest['date']} 已推送過）。"
        report = await get_report(self.http_session, latest)
        if not report:
            return f"找不到 {latest['file']}。"
        channel = self.get_channel(CHANNEL_ID) or await self.fetch_channel(CHANNEL_ID)
        await send_report(channel.send, report)
        self.state["last_posted"] = latest["date"]
        save_state(self.state)
        log.info("已推送 %s 的報告", latest["date"])
        self.loop.create_task(self.safe_build("新報告建資料庫"))
        return f"已推送 {latest['date']} 的報告。"

    async def safe_check(self, reason: str):
        try:
            log.info("%s：%s", reason, await self.check_new())
        except Exception:
            log.exception("%s時發生錯誤", reason)

    async def startup_check(self):
        """啟動時檢查一次（斷線重連不會重跑）。"""
        await self.wait_until_ready()
        await self.safe_check("啟動檢查")
        await self.safe_remind("啟動提醒檢查")
        await self.safe_build("啟動建資料庫")

    @tasks.loop(time=PUSH_TIME)
    async def weekly_push(self):
        # tasks.loop 每天這個時間觸發，只有指定的星期幾才真的檢查
        if datetime.now(TAIPEI).isoweekday() == PUSH_WEEKDAY:
            await self.safe_check("每週推送")

    @weekly_push.before_loop
    async def before_weekly(self):
        await self.wait_until_ready()

    async def send_reminders(self) -> str:
        """最新報告裡剩 REMIND_DAYS 天截止的項目，各提醒一次。"""
        report = await self.latest_report()
        if not report:
            return "repo 裡還沒有任何報告。"
        sent = set(self.state.get("reminded") or [])
        due = reminders.due_reminders(report, datetime.now(TAIPEI).date(), REMIND_DAYS, sent)
        if not due:
            return "今天沒有要提醒的截止日。"
        channel = self.get_channel(CHANNEL_ID) or await self.fetch_channel(CHANNEL_ID)
        for key, item, left in due:
            await channel.send(embed=render.reminder_embed(item, left, str(item.get("deadline"))))
            sent.add(key)
        self.state["reminded"] = sorted(sent)[-300:]   # 只留最近的紀錄，檔案不會越長越大
        save_state(self.state)
        return f"已提醒 {len(due)} 項。"

    async def safe_remind(self, reason: str):
        try:
            log.info("%s：%s", reason, await self.send_reminders())
        except Exception:
            log.exception("%s時發生錯誤", reason)

    async def build_database(self) -> str:
        """把最新一期報告的項目存進資料庫，並爬每個官方網址的網頁內容。"""
        if self.building:
            return "資料庫正在更新中。"
        report = await self.latest_report()
        if not report:
            return "repo 裡還沒有任何報告。"
        self.building = True
        try:
            st = await crawler.crawl_report(self.http_session, self.db, report, log)
        finally:
            self.building = False
        return (f"{report.get('date')} 這期 {st['items']} 項已存進資料庫，"
                f"爬到 {st['crawled']} 個網頁，{st['skipped']} 個跳過；資料庫共 {store.count(self.db)} 項。")

    async def safe_build(self, reason: str):
        try:
            log.info("%s：%s", reason, await self.build_database())
        except Exception:
            log.exception("%s時發生錯誤", reason)

    @tasks.loop(time=REMIND_TIME)
    async def daily_remind(self):
        await self.safe_remind("每日提醒檢查")

    @daily_remind.before_loop
    async def before_remind(self):
        await self.wait_until_ready()


async def send_report(send, report: dict, keys: set[str] | None = None, with_header: bool = True):
    if with_header:
        await send(content=render.header_text(report))
    for batch in render.batch_embeds(render.report_embeds(report, keys)):
        await send(embeds=batch)


bot = DigestBot()


async def with_latest(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    try:
        report = await bot.latest_report()
    except Exception:
        log.exception("讀取報告失敗")
        await interaction.followup.send("讀取 GitHub 上的報告失敗，請稍後再試。")
        return None
    if not report:
        await interaction.followup.send("repo 裡還沒有任何報告。")
    return report


@bot.tree.command(name="digest", description="顯示最新一期的完整每週報告")
async def digest(interaction: discord.Interaction):
    report = await with_latest(interaction)
    if report:
        await send_report(interaction.followup.send, report)


@bot.tree.command(name="prep", description="只看「可提前準備的比賽」")
async def prep(interaction: discord.Interaction):
    report = await with_latest(interaction)
    if report:
        await send_report(interaction.followup.send, report, keys={"prep"}, with_header=False)


@bot.tree.command(name="deadlines", description="列出最新報告中 14 天內截止的項目")
async def deadlines(interaction: discord.Interaction):
    report = await with_latest(interaction)
    if report:
        for batch in render.batch_embeds(render.urgent_embeds(report)):
            await interaction.followup.send(embeds=batch)


@bot.tree.command(name="history", description="列出過去的報告日期")
async def history(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    index = await get_index(bot.http_session)
    if not index:
        await interaction.followup.send("repo 裡還沒有任何報告。")
        return
    lines = [
        f"• {r['date']}　[完整報告](https://github.com/{REPO}/blob/{BRANCH}/{r.get('markdown') or r['file']})"
        for r in index[:15]
    ]
    await interaction.followup.send("**過去的報告**\n" + "\n".join(lines), suppress_embeds=True)


@bot.tree.command(name="check", description="立刻檢查有沒有新報告")
@app_commands.default_permissions(manage_guild=True)
async def check(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True, ephemeral=True)
    try:
        msg = await bot.check_new()
    except Exception as e:
        log.exception("手動檢查失敗")
        msg = f"檢查失敗：{e}"
    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name="search", description="用關鍵字查機器人資料庫裡的比賽和獎學金")
@app_commands.describe(keyword="例如：黑客松、ESP32、AI、獎學金")
async def search(interaction: discord.Interaction, keyword: str):
    keyword = keyword.strip()[:50]
    if not keyword:
        await interaction.response.send_message("請輸入關鍵字。", ephemeral=True)
        return
    rows = store.search(bot.db, keyword)
    if not rows:
        total = store.count(bot.db)
        tip = "資料庫還是空的，等報告推送後會自動建立。" if not total else f"資料庫共 {total} 項，換個關鍵字試試。"
        await interaction.response.send_message(f"找不到「{keyword}」。{tip}")
        return
    await interaction.response.send_message(embed=render.search_embed(keyword, rows))


@bot.tree.command(name="crawl", description="立刻用最新報告重建資料庫（爬官方網頁）")
@app_commands.default_permissions(manage_guild=True)
async def crawl(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True, ephemeral=True)
    try:
        msg = await bot.build_database()
    except Exception as e:
        log.exception("建資料庫失敗")
        msg = f"建資料庫失敗：{e}"
    await interaction.followup.send(msg, ephemeral=True)


if __name__ == "__main__":
    bot.run(TOKEN, log_handler=None)
