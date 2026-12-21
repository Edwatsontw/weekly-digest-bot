# 每週資訊追蹤 Discord 機器人

Claude 的排程任務每週日晚上會整理以下四類資訊，存進這個 repo 的 `reports/`：

- 可提前準備的比賽
- 近期可報名的競賽與黑客松
- 獎學金與補助
- ESP32／嵌入式硬體

這個機器人在**啟動時檢查一次**，之後**每週一 08:00（台北時間）**固定檢查。只要有還沒推過的新報告，就推到指定的 Discord 頻道。推送的星期和時間可以在 `.env` 的 `PUSH_WEEKDAY`、`PUSH_TIME` 修改。

## 截止前提醒

每天 09:00（台北時間）檢查最新一期報告，項目剩 7 天或 1 天截止時，在頻道發一則提醒。同一項只提醒一次，機器人啟動時也會先檢查一次。天數和時間可以在 `.env` 的 `REMIND_DAYS`、`REMIND_TIME` 修改。報告的項目要有 `deadline` 欄位才會提醒（見 `reports/FORMAT.md`）。

## 爬蟲與自己的資料庫

每一期報告推送後（和機器人啟動時），爬蟲會到報告裡每個項目的官方網址抓網頁標題和文字，連同報告欄位存進這台電腦上的 `digest.db`（SQLite，不會上傳）。爬蟲會先看 robots.txt，不允許就不爬；同一個網站每次間隔至少 3 秒；看起來是登入頁的網址會跳過。

在 Discord 打 `/search 關鍵字`（例如 `/search ESP32`），機器人會從資料庫找出名稱、欄位或網頁內容有這個字的項目。管理員可以打 `/crawl` 立刻重建。

## 斜線指令

| 指令 | 作用 |
|---|---|
| `/digest` | 顯示最新一期的完整報告 |
| `/prep` | 只看「可提前準備的比賽」 |
| `/deadlines` | 列出 14 天內截止的項目 |
| `/history` | 列出過去的報告，並附上 GitHub 完整版連結 |
| `/search` | 用關鍵字查資料庫裡的比賽和獎學金 |
| `/crawl` | 立刻用最新報告重建資料庫（只有管理員能用） |
| `/check` | 立刻檢查有沒有新報告（只有具「管理伺服器」權限的人能用） |

## 安裝（Windows）

1. 安裝 Python 3.10 以上版本：https://www.python.org/downloads/ 。安裝時記得勾選「Add python.exe to PATH」。
2. 把這個 repo 下載到電腦上：用 `git clone`，或在 GitHub 按 Code → Download ZIP 後解壓縮。
3. 把 `.env.example` 複製一份並改名為 `.env`，用記事本打開，填入：
   - `DISCORD_TOKEN`：Discord 開發者後台 → Bot → Reset Token
   - `CHANNEL_ID`：要推送的頻道 ID
   - `GUILD_ID`（建議填）：伺服器 ID。填了之後斜線指令會立刻出現
4. 雙擊 `start_bot.bat`。第一次執行會自動建立環境並安裝套件，看到「已登入」就代表機器人已經上線。

### 開機自動啟動

1. 按 `Win + R`，輸入 `shell:startup` 後按 Enter，會打開「啟動」資料夾。
2. 對 `start_bot.bat` 按右鍵 → 建立捷徑，把捷徑拖進「啟動」資料夾。

`start_bot.bat` 在機器人當掉時，會在 30 秒後自動重新啟動。

### 更新機器人

在資料夾裡執行 `git pull`，或重新下載 ZIP，然後重新啟動 `start_bot.bat`。注意：重新下載 ZIP 時，`.env` 要記得保留下來。

## 檔案說明

| 檔案 | 用途 |
|---|---|
| `bot.py` | 機器人主程式 |
| `render.py` | 把報告轉成 Discord 訊息格式 |
| `reminders.py` | 找出快截止、要提醒的項目 |
| `crawler.py` | 爬報告裡的官方網頁 |
| `store.py` | 機器人自己的資料庫（SQLite）和關鍵字查詢 |
| `digest.db` | 資料庫檔，會自動產生 |
| `reports/FORMAT.md` | 報告 JSON 格式說明（排程任務照這個格式寫） |
| `state.json` | 記錄已推送到哪一期，會自動產生 |
| `bot.log` | 執行紀錄，出問題時先看這裡 |

離線測試排版：`python tests/test_render.py`；測試提醒：`python tests/test_reminders.py`；測試爬蟲和查詢：`python tests/test_crawler.py`
