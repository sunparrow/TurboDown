# -*- coding: utf-8 -*-
"""TurboDown · 极速下载器 —— 本地 Web 服务。

启动：python server.py  （默认 http://127.0.0.1:8866）
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import aiohttp

from engine.downloader import Manager
from engine import sources

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("turbo")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 数据目录：App 通过 TURBODOWN_DATA_DIR 指定（存到 ~/Library/Application Support），
# 命令行直跑时默认放在项目 data/ 目录
DATA_DIR = os.environ.get("TURBODOWN_DATA_DIR") or os.path.join(BASE_DIR, "data")
PORT = int(os.environ.get("TURBODOWN_PORT", "8866"))

app = FastAPI(title="TurboDown")
mgr = Manager(DATA_DIR)


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    """本地静态资源禁用缓存，保证前端更新即时生效。"""
    resp = await call_next(request)
    if request.url.path in ("/", "/index.html", "/app.js", "/style.css") or request.url.path.startswith(("/api/", "/events")):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


# ---------------- 生命周期 ----------------
@app.on_event("startup")
async def startup():
    await mgr.start()
    _spawn_parent_watchdog()
    # 自动探测 HF 主站 / 镜像站可达性
    mgr.hf_base_detected = await _detect_hf_base()
    log.info("TurboDown started on http://127.0.0.1:%d  (hf_base=%s)", PORT, mgr.hf_base_detected)


def _spawn_parent_watchdog():
    """App 托管的看门狗：父进程消失且没有新的 TurboDown 实例时自动退出。

    防止 App 被强制退出 / 崩溃后残留 python 后端进程。
    """
    parent = os.environ.get("TURBODOWN_PARENT_PID") or ""
    if not parent.isdigit():
        return
    pid = int(parent)

    def loop():
        import subprocess
        import time
        while True:
            time.sleep(2)
            try:
                os.kill(pid, 0)
                continue  # 父进程存活
            except (ProcessLookupError, PermissionError):
                pass
            except Exception:
                continue
            # 父进程已消失：若没有新的 TurboDown 实例在接管，则退出
            # 注意用 -x 精确匹配进程名，避免误匹配 shell/命令行文本
            try:
                out = subprocess.run(
                    ["pgrep", "-x", "TurboDown"],
                    capture_output=True, text=True, timeout=5)
                if out.returncode != 0:
                    os._exit(0)
            except Exception:
                os._exit(0)

    threading.Thread(target=loop, daemon=True).start()


@app.on_event("shutdown")
async def shutdown():
    await mgr.stop()


async def _detect_hf_base() -> str:
    """优先配置的镜像；否则探测 huggingface.co，不通则用 hf-mirror.com。"""
    configured = (mgr.settings.get("hf_base") or "").strip().rstrip("/")
    if configured:
        return configured
    try:
        async with mgr.session.get("https://huggingface.co/api/models/gpt2",
                                    timeout=aiohttp.ClientTimeout(total=8)) as r:
            if r.status == 200:
                return "https://huggingface.co"
    except Exception:
        pass
    return "https://hf-mirror.com"


def _public_state() -> dict:
    return {
        "tasks": [t.to_dict() for t in mgr.tasks.values()],
        "settings": mgr.public_settings(),
        "hf_base": getattr(mgr, "hf_base_detected", "") or mgr.settings.get("hf_base", ""),
    }


def _ok(data=None):
    return JSONResponse({"ok": True, **(data or {})})


# ---------------- API ----------------
@app.get("/api/state")
async def api_state():
    return _ok(_public_state())


@app.get("/api/events")
async def api_events(request: Request):
    async def gen():
        while True:
            try:
                if await request.is_disconnected():
                    break
                yield "data: {}\n\n".format(json.dumps(_public_state(), ensure_ascii=False))
            except Exception:
                break
            await asyncio.sleep(0.25)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no",
                                      "Connection": "keep-alive"})


@app.post("/api/tasks")
async def api_create_task(request: Request):
    try:
        spec = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "请求体不是合法 JSON"}, status_code=400)
    url = (spec.get("url") or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return JSONResponse({"ok": False, "error": "URL 必须以 http:// 或 https:// 开头"}, status_code=400)
    # 去重：同一 URL + 目录 + 未完成的已有任务
    for t in mgr.tasks.values():
        if t.url == url and t.dest_dir == (spec.get("dest_dir") or mgr.settings["default_dir"]) \
                and t.state not in ("completed", "error", "canceled"):
            return JSONResponse({"ok": False, "error": "该任务已在队列中", "task": t.to_dict()}, status_code=409)
    t = mgr.create_task(spec)
    t.start()
    await mgr.persist()
    return _ok({"task": t.to_dict()})


@app.post("/api/tasks/{tid}/{action}")
async def api_task_action(tid: str, action: str):
    t = mgr.tasks.get(tid)
    if not t:
        return JSONResponse({"ok": False, "error": "任务不存在"}, status_code=404)
    if action == "pause":
        t.pause()
    elif action == "resume":
        if t.state == "paused":
            t.state = "waiting"
            t.start()
    elif action == "cancel":
        t.cancel()
        if t._run_task is None or t._run_task.done():
            t._cleanup_parts()
            mgr.remove_task(tid)
            await mgr.persist()
    elif action == "retry":
        t.retry()
    elif action == "remove":
        if t.state in ("downloading", "waiting"):
            t.cancel()
        t._cleanup_parts()
        mgr.remove_task(tid)
        await mgr.persist()
    elif action == "reveal":
        mgr.reveal(tid)
    else:
        return JSONResponse({"ok": False, "error": "未知操作"}, status_code=400)
    await mgr.persist()
    return _ok()


@app.post("/api/tasks/clear")
async def api_clear_tasks(request: Request):
    body = await request.json()
    state = (body or {}).get("state")
    removed = 0
    for tid in list(mgr.tasks.keys()):
        t = mgr.tasks[tid]
        if t.state == state and state in ("completed", "error", "canceled"):
            mgr.remove_task(tid)
            removed += 1
    await mgr.persist()
    return _ok({"removed": removed})


# ---------------- 数据源 ----------------
@app.post("/api/sources/hf/list")
async def api_hf_list(request: Request):
    body = await request.json()
    base = sources.hf_base_url(mgr)
    try:
        files = await sources.hf_list_files(
            mgr.session,
            repo=body.get("repo", ""),
            revision=body.get("revision") or "main",
            repo_type=body.get("repo_type") or "models",
            token=body.get("token") or None,
            hf_base=base,
        )
        return _ok({"files": files, "base": base})
    except sources.SourceError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as e:
        log.exception("hf list failed")
        return JSONResponse({"ok": False, "error": "获取文件列表失败：{}".format(e)}, status_code=500)


@app.post("/api/sources/geo/list")
async def api_geo_list(request: Request):
    body = await request.json()
    try:
        data = await sources.geo_list_files(mgr.session, body.get("gse", ""))
        return _ok(data)
    except sources.SourceError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"ok": False, "error": "获取 GEO 文件失败：{}".format(e)}, status_code=500)


@app.post("/api/sources/gdc/manifest")
async def api_gdc_manifest(request: Request):
    body = await request.json()
    try:
        files = sources.gdc_parse_manifest(body.get("text") or "")
        if not files:
            return JSONResponse({"ok": False, "error": "未解析出任何文件，请检查清单内容"}, status_code=400)
        return _ok({"files": files})
    except Exception as e:
        return JSONResponse({"ok": False, "error": "解析清单失败：{}".format(e)}, status_code=500)


# ---------------- 设置 ----------------
@app.get("/api/settings")
async def api_get_settings():
    return _ok({"settings": mgr.public_settings()})


@app.post("/api/settings")
async def api_save_settings(request: Request):
    body = await request.json()
    patch = {}
    for k in ("default_dir", "segments", "max_connections", "speed_limit", "max_retries", "hf_base", "theme"):
        if k in body:
            v = body[k]
            if k in ("segments", "max_connections", "max_retries", "speed_limit"):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    continue
            if k == "default_dir":
                v = os.path.expanduser(str(v).strip())
                if not os.path.isdir(v):
                    os.makedirs(v, exist_ok=True)
            if k == "theme":
                v = str(v).strip()[:40] or "ocean"
            patch[k] = v
    settings = mgr.save_settings(patch)
    return _ok({"settings": settings})


@app.post("/api/settings/tokens")
async def api_set_tokens(request: Request):
    body = await request.json()
    patch = {}
    for k in ("hf_token", "gdc_token"):
        if k in body:
            patch[k] = (body.get(k) or "").strip()
    settings = mgr.save_settings(patch)
    return _ok({"settings": settings})


@app.post("/api/reveal/dir")
async def api_reveal_dir(request: Request):
    body = await request.json()
    path = os.path.expanduser((body or {}).get("dir") or mgr.settings["default_dir"])
    mgr.reveal_dir(path)
    return _ok()


# ---------------- 静态页面 ----------------
app.mount("/", StaticFiles(directory=os.path.join(BASE_DIR, "web"), html=True), name="web")


if __name__ == "__main__":
    import uvicorn
    print("=" * 60)
    print("  TurboDown · 极速下载器")
    print("  请在浏览器打开: http://127.0.0.1:{}".format(PORT))
    print("=" * 60)
    sys.stdout.flush()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
