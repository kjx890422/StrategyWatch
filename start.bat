@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo 还没有安装。请先双击 install.bat。
  pause
  exit /b 1
)
if not exist config.yaml copy /Y config.example.yaml config.yaml
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0run.pyw"
echo 已在后台启动。图标在任务栏右下角，可能收在箭头里面。
echo 退出请右键图标选「退出」，或双击 stop.bat。
timeout /t 4 >nul
