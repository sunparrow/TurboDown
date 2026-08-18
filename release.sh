#!/usr/bin/env bash
# TurboDown 一键发布：macOS DMG（定制背景）+ Windows 构建源码包
# 用法: ./release.sh    →  产物在 dist/ 并复制到桌面
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
VERSION="1.1.0"
OUT="$ROOT/dist"
mkdir -p "$OUT"

echo "=============================================="
echo " TurboDown v$VERSION 发布"
echo "=============================================="

# ---------- 1. 干净重建 macOS App ----------
echo ""
echo "==> [1/3] 构建 macOS App…"
"$ROOT/macOS/build_app.sh" "$OUT/TurboDown.app"

# ---------- 2. 打包 DMG（定制背景 + Applications 快捷方式） ----------
echo ""
echo "==> [2/3] 打包 DMG（定制背景）…"
STAGE="$OUT/.dmg-stage"
TMP="$OUT/.dmg-tmp.dmg"
DMG="$OUT/TurboDown-$VERSION-macOS.dmg"
rm -rf "$STAGE"; rm -f "$TMP" "$DMG"; mkdir -p "$STAGE/.background"

# 2a. 生成背景图（Swift 绘制）
if [ ! -x "$OUT/.make_dmg_bg" ]; then
  swiftc -O "$ROOT/macOS/make_dmg_bg.swift" -o "$OUT/.make_dmg_bg"
fi
"$OUT/.make_dmg_bg" "$STAGE/.background/background.png" "$VERSION"

# 2b. 组装内容
cp -R "$OUT/TurboDown.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"

# 2c. 创建可写 DMG 并设置 Finder 布局
hdiutil create -volname "TurboDown" -srcfolder "$STAGE" -format UDRW -ov "$TMP" >/dev/null
MP=$(hdiutil attach "$TMP" | grep -o '/Volumes/.*' | head -1)
echo "    已挂载: $MP"
sleep 1
osascript <<EOF 2>/dev/null || true
tell application "Finder"
  set theFolder to POSIX file "$MP" as alias
  open theFolder
  delay 1.5
  tell window "TurboDown"
    set current view to icon view
    set toolbar visible to false
    set statusbar visible to false
    set bounds to {100, 100, 760, 540}
  end tell
  tell icon view options of window "TurboDown"
    set icon size to 110
    set arrangement to not arranged
    try
      set background picture to file ".background:background.png" of folder "TurboDown"
    end try
  end tell
  try
    set position of item "TurboDown.app" of folder "TurboDown" to {115, 235}
  end try
  try
    set position of item "Applications" of folder "TurboDown" to {545, 235}
  end try
  close window "TurboDown"
end tell
EOF
sleep 1
hdiutil detach "$MP" >/dev/null 2>&1 || hdiutil detach -force "$MP" >/dev/null 2>&1 || true
hdiutil convert "$TMP" -format UDZO -o "$DMG" >/dev/null
rm -f "$TMP"; rm -rf "$STAGE"

# ---------- 3. Windows 构建源码包 ----------
echo ""
echo "==> [3/3] 打包 Windows 构建源码包…"
WSTAGE="$OUT/.win-stage"
rm -rf "$WSTAGE"; mkdir -p "$WSTAGE"
cp "$ROOT/server.py" "$ROOT/requirements.txt" "$ROOT/run.bat" "$WSTAGE/"
cp -R "$ROOT/engine" "$ROOT/web" "$ROOT/windows" "$WSTAGE/"
cat > "$WSTAGE/Windows-README.txt" <<'EOF'
============================================================
 TurboDown v1.1.0 - Windows 版构建说明 (Windows Build)
============================================================

[方式一：原生窗口版（推荐，体验同 Mac 版）]
1. 安装 Python 3.9+：https://www.python.org/downloads/
   （安装时务必勾选 "Add Python to PATH"）
2. 双击 windows\build_win.bat
   - 首次运行自动创建虚拟环境并下载依赖（需联网，约 1-2 分钟）
   - 完成后产出: dist\TurboDown.exe
3. 双击 TurboDown.exe 即用（绿色单文件，免安装）

[方式二：浏览器版（最快）]
双击 run.bat，浏览器打开 http://127.0.0.1:8866

[功能]
- 多连接分段下载 + 断点续传 + 自动重试 + SHA256/MD5 校验
- HuggingFace（自动优选镜像）/ GEO / TCGA·GDC / 任意 URL
- 复制链接自动弹下载气泡、拖拽链接下载、主题皮肤
- 数据目录: %LOCALAPPDATA%\TurboDown

[常见问题]
- 打包报错缺 Visual C++：
  装 https://aka.ms/vs/17/release/vc_redist.x64.exe
- 杀毒软件误报：PyInstaller 单文件常见，添加信任即可
- 打包很慢/失败：检查网络，或先运行 run.bat 用浏览器版
============================================================
EOF
ZIP="$OUT/TurboDown-$VERSION-Windows-build.zip"
rm -f "$ZIP"
(cd "$WSTAGE" && zip -qr "$ZIP" .)
rm -rf "$WSTAGE"

# ---------- 4. 复制到桌面（显眼位置） ----------
cp -f "$DMG" "$ZIP" "$HOME/Desktop/"

echo ""
echo "=============================================="
echo " 发布完成！产物："
ls -lh "$OUT" | grep -E "TurboDown" | awk '{print "   dist/"$9, "("$5")"}'
echo "   桌面: $HOME/Desktop/$(basename "$DMG")"
echo "   桌面: $HOME/Desktop/$(basename "$ZIP")"
echo "=============================================="
