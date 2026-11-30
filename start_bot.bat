@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

if not exist ".env" (
  echo 找不到 .env，請先把 .env.example 複製成 .env 並填好設定。
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo 第一次執行，正在建立環境並安裝套件...
  py -3 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

:run
".venv\Scripts\python.exe" bot.py
echo 機器人停止了，30 秒後自動重新啟動（要結束請直接關閉這個視窗）...
timeout /t 30 >nul
goto run
