@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 还没有安装。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" run.pyw --remove-autostart
pause
