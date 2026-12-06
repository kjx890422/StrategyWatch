@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m venv .venv
) else (
  python -m venv .venv
)
if errorlevel 1 (
  echo 没有找到 Python。请安装 Python 3.11 或更高版本，安装时勾选 Add python.exe to PATH。
  echo 下载页：https://www.python.org/downloads/windows/
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依赖安装失败。请把上面的报错留存，然后检查网络后重试。
  pause
  exit /b 1
)
if not exist config.yaml copy /Y config.example.yaml config.yaml
echo.
echo 安装完成。
echo 请用记事本打开 config.yaml，把 sec_user_agent 里的邮箱换成你自己的。
echo 然后双击 start.bat。
pause
