"""離線測試 render.py（不用 token、不連網）：python tests/test_render.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render  # noqa: E402

# 測試用的假資料，只用來檢查格式與長度切割，內容不是真的比賽。
long_text = "測試文字" * 200
fake = {
    "date": "2000-01-01",
    "summary": "測試摘要",
    "sections": [
        {
            "key": "prep",
            "title": "可提前準備的比賽",
            "items": [
                {"name": f"測試項目 {i}", "url": "https://example.com", "urgent": i % 7 == 0,
                 "fields": {"主辦單位": "測試", "建議準備時程": long_text if i == 3 else "短"}}
                for i in range(40)
            ],
        },
        {"key": "esp32", "title": "ESP32／嵌入式硬體", "items": [], "note": "本週無新消息"},
    ],
}

embeds = render.report_embeds(fake)
for e in embeds:
    assert len(e.fields) <= render.FIELDS_PER_EMBED
    assert len(e) <= render.EMBED_TOTAL_MAX
    for f in e.fields:
        assert len(f.value) <= render.FIELD_VALUE_MAX and f.value.endswith("(https://example.com)")
batches = render.batch_embeds(embeds)
for b in batches:
    assert len(b) <= render.EMBEDS_PER_MESSAGE and sum(len(e) for e in b) <= render.EMBED_TOTAL_MAX
urgent = render.urgent_embeds(fake)
assert sum(len(e.fields) for e in urgent) == len([i for i in range(40) if i % 7 == 0])
assert len(render.header_text(fake)) <= render.CONTENT_MAX
print(f"OK：{len(embeds)} 個 embed，分成 {len(batches)} 則訊息；即將截止 {sum(len(e.fields) for e in urgent)} 項")
