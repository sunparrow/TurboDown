@echo off
chcp 65001 >nul
rem ============================================================
rem  TurboDown Windows 原生版打包脚本
rem  在 Windows 机器上运行（需 Python 3.9+），产出 dist\TurboDown.exe
rem ============================================================
cd /d "%~dp0\.."

if not exist "winbuild\.venv" (
  echo [1/4] 创建虚拟环境…
  py -3 -m venv winbuild\.venv
  if errorlevel 1 (
    echo 未找到 Python 3，请先安装: https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

call winbuild\.venv\Scripts\activate.bat

echo [2/4] 安装依赖…
pip install -q -r requirements.txt pywebview pyinstaller

echo [3/4] 打包 TurboDown.exe…
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name TurboDown ^
  --add-data "server.py;." ^
  --add-data "requirements.txt;." ^
  --add-data "engine;engine" ^
  --add-data "web;web" ^
  --hidden-import uvicorn.logging ^
  --hidden-import uvicorn.loops.auto ^
  --hidden-import uvicorn.protocols.http.auto ^
  --hidden-import uvicorn.protocols.websockets.auto ^
  --hidden-import uvicorn.lifespan.on ^
  windows\win_app.py

if errorlevel 1 (
  echo 打包失败，请查看上方错误信息
  pause
  exit /b 1
)

echo.
echo [4/4] 构建完成: dist\TurboDown.exe （双击即可运行）
pause
