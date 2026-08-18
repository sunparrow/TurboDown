#!/usr/bin/env bash
# 构建 TurboDown.app —— 原生 macOS 应用
# 用法: ./macOS/build_app.sh   (在项目根目录执行)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
APP="${1:-$HOME/Desktop/TurboDown.app}"

echo "==> 构建目标: $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 1. 编译 Swift 原生壳
echo "==> 编译 Swift 应用壳…"
swiftc -O -swift-version 5 "$ROOT/macOS/main.swift" -o "$APP/Contents/MacOS/TurboDown"

# 2. 内置 Python 后端（全新 venv，保证路径正确）
echo "==> 内置后端环境…"
RES="$APP/Contents/Resources/server"
mkdir -p "$RES"
cp "$ROOT/server.py" "$ROOT/requirements.txt" "$RES/"
cp -R "$ROOT/engine" "$RES/engine"
cp -R "$ROOT/web" "$RES/web"
python3 -m venv "$RES/.venv"
"$RES/.venv/bin/pip" install -q -r "$RES/requirements.txt"

# 3. 图标
echo "==> 生成图标…"
if [ ! -d "$ROOT/macOS/icon.iconset" ]; then
  python3 "$ROOT/macOS/make_icon.py"
fi
iconutil -c icns "$ROOT/macOS/icon.iconset" -o "$APP/Contents/Resources/icon.icns"

# 4. Info.plist
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>TurboDown</string>
  <key>CFBundleDisplayName</key><string>TurboDown 极速下载器</string>
  <key>CFBundleIdentifier</key><string>com.turbodown.app</string>
  <key>CFBundleExecutable</key><string>TurboDown</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.1.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>TDGitHubRepo</key><string>sunparrow/TurboDown</string>
  <key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
</dict>
</plist>
PLIST

# 5. Ad-hoc 签名（本地运行必需）
codesign --force --deep --sign - "$APP" 2>/dev/null || true

echo ""
echo "==> 构建完成: $APP"
echo "    双击即可启动，或: open \"$APP\""
