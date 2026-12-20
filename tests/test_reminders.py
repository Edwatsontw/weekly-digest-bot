"""離線測試 reminders.py 和提醒卡片（不用 token、不連網）：python tests/test_reminders.py"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reminders  # noqa: E402
import render  # noqa: E402

# 測試用的假資料，只用來檢查天數計算，內容不是真的比賽。
fake = {"sections": [
    {"key": "prep", "items": [
        {"name": "七天後", "url": "https://example.com", "deadline": "2027-01-08"},
        {"name": "明天", "url": "https://example.com", "deadline": "2027-01-02"},
        {"name": "三天後", "url": "https://example.com", "deadline": "2027-01-04"},
        {"name": "沒有日期", "url": "https://example.com"},
        {"name": "日期寫錯", "url": "https://example.com", "deadline": "1/8"},
    ]},
    {"key": "competitions", "items": [
        {"name": "明天", "url": "https://example.com", "deadline": "2027-01-02"},  # 重複出現只提醒一次
    ]},
]}
today = date(2027, 1, 1)
assert reminders.parse_days("7, 1") == [7, 1]
assert reminders.parse_days("abc") == [7, 1]
due = reminders.due_reminders(fake, today, [7, 1], set())
assert [(i["name"], d) for _, i, d in due] == [("七天後", 7), ("明天", 1)], due
sent = {k for k, _, _ in due}
assert reminders.due_reminders(fake, today, [7, 1], sent) == []  # 提醒過不再提醒
e = render.reminder_embed(due[1][1], 1, "2027-01-02")
assert "明天截止" in e.title and len(e) <= render.EMBED_TOTAL_MAX
print(f"OK：找到 {len(due)} 個要提醒的項目，重複和已提醒的都有跳過")
