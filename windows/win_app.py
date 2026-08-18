# -*- coding: utf-8 -*-
"""TurboDown · Windows 原生壳（pywebview）

原生窗口加载本地引擎的 Web UI，支持：
- 剪贴板监听（复制链接自动弹下载气泡）
- 拖拽 URL 到窗口
- 进程内下载引擎（退出即停，无残留进程）

打包（在 Windows 机器上）: windows\\build_win.bat  →  dist\\TurboDown.exe
"""
import os
import re
import sys
import json
import time
import threading

PORT = int(os.environ.get("TURBODOWN_PORT", "8866"))
BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_last_url = [""]


def _server_up():
    import urllib.request
    try:
        urllib.request.urlopen("http://127.0.0.1:{}/api/state".format(PORT), timeout=1)
        return True
    except Exception:
        return False


def start_backend():
    """后台线程启动下载引擎（进程内，退出即停）。"""
    if _server_up():
        return  # 复用已运行的服务
    data_dir = os.environ.get(
        "TURBODOWN_DATA_DIR",
        os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "TurboDown"),
    )
    os.environ["TURBODOWN_DATA_DIR"] = data_dir

    def run():
        try:
            import uvicorn
            from server import app
            uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                          log_level="warning")).run()
        except Exception as e:
            sys.stderr.write("[TurboDown] 后端启动失败: {}\n".format(e))

    threading.Thread(target=run, daemon=True).start()
    for _ in range(80):  # 最多等 40 秒
        if _server_up():
            return
        time.sleep(0.5)
    sys.stderr.write("[TurboDown] 后端启动超时\n")


# ---------------- 剪贴板 ----------------
def read_clipboard():
    if sys.platform == "win32":
        return _win_clipboard_text()
    try:
        import subprocess
        out = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2)
        return out.stdout or ""
    except Exception:
        return ""


def _win_clipboard_text():
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        CF_UNICODETEXT = 13
        if not user32.OpenClipboard(None):
            return ""
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return ""
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return ""
            p = ctypes.c_wchar_p(kernel32.GlobalLock(h))
            if not p:
                return ""
            try:
                return p.value or ""
            finally:
                kernel32.GlobalUnlock(h)
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


def clipboard_watch(win):
    last = read_clipboard()
    while True:
        time.sleep(0.8)
        try:
            text = read_clipboard()
        except Exception:
            continue
        if not text or text == last:
            continue
        last = text
        m = re.search(r"https?://[^\s\"<>'）)】]+", text)
        if m and m.group(0) != _last_url[0]:
            _last_url[0] = m.group(0)
            js = "window.__tdClipboard && window.__tdClipboard({})".format(json.dumps(m.group(0)))
            try:
                win.evaluate_js(js)
            except Exception:
                pass


def main():
    import ctypes  # noqa: F401  (Windows 剪贴板用)
    start_backend()
    import webview

    win = webview.create_window(
        "TurboDown · 极速下载器",
        "http://127.0.0.1:{}/".format(PORT),
        width=1200, height=780, min_size=(940, 600),
        background_color="#070b16",
    )

    def on_ready():
        try:
            win.evaluate_js(
                "window.__tdNative = true; document.body.classList.add('native');")
        except Exception:
            pass
        threading.Thread(target=clipboard_watch, args=(win,), daemon=True).start()
        # 测试模式：TURBODOWN_TEST_AUTOCLOSE=秒数 自动关闭
        auto = os.environ.get("TURBODOWN_TEST_AUTOCLOSE")
        if auto:
            threading.Timer(int(auto), lambda: (win.destroy(), os._exit(0))).start()

    webview.start(on_ready)


if __name__ == "__main__":
    main()
