#!/usr/bin/env bash
# TurboDown 启动脚本（macOS）
# 优先启动原生 App（TurboDown.app）；未构建时退回命令行服务模式
set -e
cd "$(dirname "$0")"

APP="$HOME/Desktop/TurboDown.app"
if [ -d "$APP" ]; then
  echo "启动 TurboDown.app …"
  open "$APP"
  exit 0
fi

# —— 命令行模式（备用）——
if [ ! -d ".venv" ]; then
  echo "[TurboDown] 首次运行：创建虚拟环境…"
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
echo
echo "  TurboDown · 极速下载器 已启动"
echo "  浏览器打开: http://127.0.0.1:8866"
echo "  按 Ctrl+C 停止"
echo
python server.py
