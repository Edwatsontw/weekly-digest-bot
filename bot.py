"""每週資訊追蹤 Discord 機器人。

- 每隔幾分鐘檢查 GitHub repo 裡的 reports/index.json，有新報告就推到指定頻道。
- 斜線指令：/digest /prep /deadlines /history /check
設定寫在同資料夾的 .env（參考 .env.example）。
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import render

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
POLL_MINUTES = max(2, int(os.getenv("POLL_MINUTES", "10")))
GUILD_ID = os.getenv("GUILD_ID", "").strip()   # 填了的話，斜線指令會立刻出現

RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
STATE_FILE = HERE / "state.json"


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
        self.poll.start()

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    async def on_ready(self):
        log.info("已登入：%s（每 %d 分鐘檢查一次 %s）", self.user, POLL_MINUTES, REPO)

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
        return f"已推送 {latest['date']} 的報告。"

    @tasks.loop(minutes=POLL_MINUTES)
    async def poll(self):
        try:
            await self.check_new()
        except Exception:
            log.exception("檢查新報告時發生錯誤，下一輪再試")

    @poll.before_loop
    async def before_poll(self):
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


if __name__ == "__main__":
    bot.run(TOKEN, log_handler=None)
