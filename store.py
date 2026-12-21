"""機器人自己的資料庫（SQLite）：存爬到的比賽資料，用關鍵字查詢。

資料庫檔 digest.db 只在你的電腦上，不會上傳到 GitHub。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    url        TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    section    TEXT,
    deadline   TEXT,
    fields     TEXT,          -- 報告裡的欄位（JSON）
    page_title TEXT,          -- 爬蟲抓到的網頁標題
    page_text  TEXT,          -- 爬蟲抓到的網頁文字（節錄）
    report     TEXT,          -- 來自哪一期報告
    crawled_at TEXT
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    db = sqlite3.connect(str(path))
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def upsert(db: sqlite3.Connection, item: dict, section: str, report_date: str,
           page_title: str = "", page_text: str = "", crawled_at: str = "") -> None:
    """同一個網址只留一筆，新的一期會蓋掉舊資料；這次沒爬到就保留舊的網頁內容。"""
    db.execute(
        """INSERT INTO items (url, name, section, deadline, fields, page_title, page_text, report, crawled_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(url) DO UPDATE SET
             name=excluded.name, section=excluded.section, deadline=excluded.deadline,
             fields=excluded.fields, report=excluded.report,
             page_title=CASE WHEN excluded.page_text != '' THEN excluded.page_title ELSE items.page_title END,
             page_text=CASE WHEN excluded.page_text != '' THEN excluded.page_text ELSE items.page_text END,
             crawled_at=CASE WHEN excluded.page_text != '' THEN excluded.crawled_at ELSE items.crawled_at END""",
        (item["url"], item.get("name") or "（未命名）", section, item.get("deadline") or "",
         json.dumps(item.get("fields") or {}, ensure_ascii=False), page_title, page_text, report_date, crawled_at),
    )
    db.commit()


def search(db: sqlite3.Connection, keyword: str, limit: int = 8) -> list[sqlite3.Row]:
    """名稱、欄位、網頁標題和網頁文字裡有關鍵字的項目；名稱命中的排前面，再依截止日。"""
    kw = f"%{keyword.strip()}%"
    return db.execute(
        """SELECT *, (name LIKE ?) AS in_name FROM items
           WHERE name LIKE ? OR fields LIKE ? OR page_title LIKE ? OR page_text LIKE ?
           ORDER BY in_name DESC, CASE WHEN deadline = '' THEN 1 ELSE 0 END, deadline
           LIMIT ?""",
        (kw, kw, kw, kw, kw, limit),
    ).fetchall()


def count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
