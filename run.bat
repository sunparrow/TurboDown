@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv" (
  echo [TurboDown] 首次运行：创建虚拟环境…
  py -3 -m venv .venv
  if errorlevel 1 (
    echo 未找到 Python 3，请先安装: https://www.python.org/downloads/
    pause
    exit /b 1
  )
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt

echo.
echo   TurboDown · 极速下载器 已启动
echo   浏览器打开: http://127.0.0.1:8866
echo   按 Ctrl+C 停止
echo.
python server.py
