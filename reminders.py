"""截止前提醒：找出報告裡「剩 N 天截止」的項目。

不連網、不需要 token，可以單獨測試（tests/test_reminders.py）。
項目要有 deadline 欄位（YYYY-MM-DD，台北時間的日期）才會提醒，格式見 reports/FORMAT.md。
"""
from __future__ import annotations

from datetime import date


def parse_days(text: str) -> list[int]:
    """把 "7,1" 變成 [7, 1]，忽略空白和不合法的值。"""
    days = []
    for part in (text or "").split(","):
        part = part.strip()
        if part.isdigit() and int(part) >= 0:
            days.append(int(part))
    return sorted(set(days), reverse=True) or [7, 1]


def parse_date(text) -> date | None:
    try:
        return date.fromisoformat(str(text).strip())
    except (TypeError, ValueError):
        return None


def due_reminders(report: dict, today: date, days: list[int], sent: set[str]) -> list[tuple[str, dict, int]]:
    """回傳 (提醒代號, 項目, 剩幾天)。已經提醒過的代號會跳過，同一個比賽在不同區塊出現只算一次。"""
    out, seen = [], set()
    for section in report.get("sections") or []:
        for item in section.get("items") or []:
            deadline = parse_date(item.get("deadline"))
            if not deadline:
                continue
            left = (deadline - today).days
            if left not in days:
                continue
            key = f"{item.get('name', '')}|{deadline.isoformat()}|{left}"
            if key in sent or key in seen:
                continue
            seen.add(key)
            out.append((key, item, left))
    return out
