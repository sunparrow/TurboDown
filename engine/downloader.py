# -*- coding: utf-8 -*-
"""TurboDown 下载引擎：多连接分段下载 + 断点续传 + 自动重试 + 完整性校验。

设计要点
-------
- 每个文件按 Range 请求切成 N 段并发下载，各段写入独立 part 文件；
- 暂停 / 中断 / 重启后，根据 part 文件大小自动续传（断点续传）；
- 网络抖动 / 5xx / 429 自动重试，指数退避；
- 合并后校验文件大小，可选 SHA256 / MD5 校验；
- 全局限速（默认不限速）。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import time
import uuid
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlsplit

import aiohttp

log = logging.getLogger("turbo")

CHUNK = 256 * 1024  # 每块 256 KB


class TaskError(Exception):
    """不可自动恢复的错误（401 / 404 等），直接失败。"""


class RetryableError(Exception):
    """可重试的瞬时错误（网络抖动、5xx、429）。"""


class TaskPaused(Exception):
    """用户暂停 / 取消。"""


def safe_name(name: str) -> str:
    name = (name or "").strip().replace("\\", "_").replace("/", "_")
    name = "".join(c for c in name if c not in '<>:"|?*')
    return name or "download"


class Throttle:
    """全局限速令牌桶，rate=0 表示不限速。"""

    def __init__(self) -> None:
        self.rate: int = 0
        self._tokens = 0.0
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self, n: int) -> None:
        if self.rate <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            if self._last:
                self._tokens = min(float(self.rate),
                                   self._tokens + (now - self._last) * self.rate)
            self._last = now
            if self._tokens >= n:
                self._tokens -= n
                return
            need = n - self._tokens
            self._tokens = 0.0
            delay = need / self.rate
        if delay > 0:
            await asyncio.sleep(delay)


class Segment:
    """一个字节区间 [start, end)。end 为 None 表示总大小未知（流式下载）。"""

    __slots__ = ("index", "start", "end", "done", "eof", "path")

    def __init__(self, index: int, start: int, end: Optional[int], path: str) -> None:
        self.index = index
        self.start = start
        self.end = end
        self.done = 0
        self.eof = False
        self.path = path

    @property
    def size(self) -> Optional[int]:
        return None if self.end is None else self.end - self.start

    @property
    def finished(self) -> bool:
        if self.eof:
            return True
        return self.size is not None and self.done >= self.size


class DownloadTask:
    def __init__(self, spec: dict, mgr) -> None:
        self.mgr = mgr
        self.id: str = spec.get("id") or uuid.uuid4().hex[:12]
        self.url: str = spec["url"].strip()
        self.name: str = safe_name(
            spec.get("name") or os.path.basename(urlsplit(self.url).path) or "download"
        )
        self.dest_dir: str = spec.get("dest_dir") or mgr.settings.get("default_dir") \
            or os.path.expanduser("~/Downloads")
        os.makedirs(self.dest_dir, exist_ok=True)
        self.segments: int = max(1, int(spec.get("segments") or mgr.settings.get("segments") or 8))
        self.headers: Dict[str, str] = dict(spec.get("headers") or {})
        self.kind: str = spec.get("kind") or "url"
        self.sha256: Optional[str] = (spec.get("sha256") or "").strip().lower() or None
        self.md5: Optional[str] = (spec.get("md5") or "").strip().lower() or None

        # 运行状态（持久化时保存原始状态，重启后恢复）
        self.state = spec.get("state") or "waiting"   # waiting|downloading|paused|completed|error|canceled
        self.total: Optional[int] = spec.get("total")
        self._stored_total: Optional[int] = self.total
        self.downloaded: int = int(spec.get("downloaded") or 0)
        self.speed: float = 0.0
        self.eta: Optional[int] = None
        self.percent: float = float(spec.get("percent") or 0.0)
        self.error: Optional[str] = spec.get("error")
        self.created_at: float = spec.get("created_at") or time.time()
        self.finished_at: Optional[float] = spec.get("finished_at")
        self.file_path: Optional[str] = spec.get("file_path")
        # 由 App 退出时自动暂停（重启后应自动续传）；用户手动暂停则保持暂停
        self.auto_paused: bool = bool(spec.get("auto_paused"))
        self.range_ok: bool = False

        self._cancel = asyncio.Event()
        self._stopping: Optional[str] = None      # None | "pause" | "cancel"
        self._run_task: Optional[asyncio.Task] = None
        self._segs: List[Segment] = []
        self._hash = None
        self._tick_task: Optional[asyncio.Task] = None

    # ---------------- 序列化 ----------------
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "url": self.url,
            "name": self.name,
            "dest": self.dest_dir,
            "kind": self.kind,
            "state": self.state,
            "total": self.total,
            "downloaded": int(self.downloaded),
            "percent": round(self.percent, 1),
            "speed": round(self.speed, 1),
            "eta": self.eta,
            "error": self.error,
            "segments": self.segments,
            "sha256": self.sha256,
            "md5": self.md5,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "file_path": self.file_path,
            "auto_paused": self.auto_paused,
        }

    def persist_dict(self) -> dict:
        """持久化时保留原始状态：'downloading' 的任务在重启后会自动续传。"""
        return self.to_dict()

    # ---------------- 控制 ----------------
    def start(self) -> None:
        if self._run_task is None or self._run_task.done():
            self._run_task = asyncio.create_task(self.run())

    def pause(self) -> None:
        if self.state in ("downloading", "waiting"):
            self._stopping = "pause"
            self._cancel.set()
            self.state = "paused"

    def cancel(self) -> None:
        self._stopping = "cancel"
        self._cancel.set()
        self.state = "canceled"

    def retry(self) -> None:
        self.error = None
        self.state = "waiting"
        self.start()

    def _cleanup_parts(self) -> None:
        for seg in self._segs:
            try:
                os.remove(seg.path)
            except OSError:
                pass

    # ---------------- 主流程 ----------------
    async def run(self) -> None:
        self.auto_paused = False
        self._cancel.clear()
        self._stopping = None
        self.error = None
        self.speed = 0.0
        self.state = "downloading"
        self._hash = hashlib.sha256() if self.sha256 else (hashlib.md5() if self.md5 else None)
        try:
            await self._probe()

            final = os.path.join(self.dest_dir, self.name)
            # 目标文件已完整存在 -> 直接完成
            if self.total and os.path.exists(final) and os.path.getsize(final) == self.total:
                if self._verify_hash(final):
                    self.downloaded = self.total
                    self.percent = 100.0
                    self.file_path = final
                    self.state = "completed"
                    self.finished_at = time.time()
                    await self.mgr.persist()
                    return

            self._tick_task = asyncio.create_task(self._ticker())
            await self._download_segmented()
            await self._finalize()
            self.downloaded = self.total if self.total is not None else sum(s.done for s in self._segs)
            self.state = "completed"
            self.finished_at = time.time()
            self.percent = 100.0
            self.eta = None
        except TaskPaused:
            self.speed = 0.0
            self.eta = None
            if self._stopping == "cancel":
                self._cleanup_parts()
                self.mgr.remove_task(self.id)
                await self.mgr.persist()
                return
            self.state = "paused"
        except TaskError as e:
            self.state = "error"
            self.error = str(e)
        except asyncio.CancelledError:
            self.state = "paused"
        except Exception as e:  # 兜底
            log.exception("task %s crashed", self.id)
            self.state = "error"
            self.error = "{}: {}".format(type(e).__name__, e)
        finally:
            self.speed = 0.0
            self.eta = None
            if self._tick_task:
                self._tick_task.cancel()
                self._tick_task = None
            await self.mgr.persist()

    async def _probe(self) -> None:
        """探测总大小与 Range 支持。

        手动跟随重定向，以 GET Range=0-0 的结果为准：
        - 某些代理（如 hf-mirror 的 resolve-cache）HEAD 返回错误大小，
          但会在跳转响应里附带 Content-Range 通告真实大小；
        - 最终响应为 206 才认为支持分段（Range 可用）。
        """
        url = self.url
        total_from_hop: Optional[int] = None
        timeout = aiohttp.ClientTimeout(total=30, sock_connect=20, sock_read=20)
        try:
            for _hop in range(12):
                async with self.mgr.session.get(
                    url, headers={**self.headers, "Range": "bytes=0-0"},
                    allow_redirects=False, timeout=timeout,
                ) as r:
                    status = r.status
                    if status in (301, 302, 303, 307, 308):
                        cr = r.headers.get("Content-Range") or ""
                        if cr.startswith("bytes") and "/" in cr:
                            total = cr.rsplit("/", 1)[-1].strip()
                            if total.isdigit():
                                total_from_hop = int(total)
                        loc = r.headers.get("Location")
                        if not loc:
                            raise TaskError("重定向地址缺失")
                        url = urljoin(url, loc)
                        continue
                    if status == 206:
                        cr = r.headers.get("Content-Range") or ""
                        total = cr.rsplit("/", 1)[-1].strip() if cr else ""
                        self.total = int(total) if total.isdigit() else None
                        self.range_ok = True
                    elif status == 200:
                        cl = self._int_header(r.headers.get("Content-Length"))
                        self.total = cl if cl is not None else total_from_hop
                        self.range_ok = False
                    elif status in (401, 403):
                        raise TaskError("访问被拒绝（401/403），可能需要 Token")
                    elif status == 404:
                        raise TaskError("文件不存在 (404)，请检查链接")
                    elif status == 429:
                        raise TaskError("请求过于频繁 (429)，请稍后重试")
                    elif status == 416:
                        # 服务器不接受 bytes=0-0：退化为流式下载
                        self.total = total_from_hop
                        self.range_ok = False
                    else:
                        raise TaskError("无法探测文件：HTTP {}".format(status))
                    break
        except TaskError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise TaskError("无法连接服务器：{}".format(e))

    @staticmethod
    def _int_header(v: Optional[str]) -> Optional[int]:
        if v and v.strip().isdigit():
            return int(v.strip())
        return None

    # ---------------- 分段下载 ----------------
    def _build_segments(self) -> List[Segment]:
        base = os.path.join(self.dest_dir, ".{}".format(self.name))
        if self.total and self.range_ok:
            # 每段至少 2MB，避免小文件分段过多
            n = max(1, min(self.segments, math.ceil(self.total / (2 * 1024 * 1024))))
            seg_size = self.total // n
            segs = []
            for i in range(n):
                start = i * seg_size
                end = self.total if i == n - 1 else start + seg_size
                segs.append(Segment(i, start, end, "{}.tdp{}".format(base, i)))
            return segs
        return [Segment(0, 0, None, "{}.tdp0".format(base))]

    async def _download_segmented(self) -> None:
        self._segs = self._build_segments()

        # 服务器上文件已变化（总大小不同）-> 清空旧 part 重新下载
        if self._stored_total and self.total and self._stored_total != self.total:
            for seg in self._segs:
                try:
                    os.remove(seg.path)
                except OSError:
                    pass

        # 断点续传：根据 part 文件现有大小恢复
        for seg in self._segs:
            if os.path.exists(seg.path):
                try:
                    sz = os.path.getsize(seg.path)
                    if seg.size is not None:
                        if sz > seg.size:
                            with open(seg.path, "r+b") as f:
                                f.truncate(seg.size)
                            sz = seg.size
                        seg.done = sz
                    else:
                        seg.done = sz
                except OSError:
                    pass

        tasks = [asyncio.create_task(self._download_segment(s)) for s in self._segs]
        await asyncio.gather(*tasks)
        for s in self._segs:
            if not s.finished:
                raise TaskError("有分段未下载完成")

    async def _download_segment(self, seg: Segment) -> None:
        retries = 0
        max_retries = int(self.mgr.settings.get("max_retries") or 10)
        while True:
            if self._cancel.is_set():
                raise TaskPaused()
            start = seg.start + seg.done
            if seg.size is not None and start >= seg.end:
                return
            headers = dict(self.headers)
            if seg.size is not None:
                headers["Range"] = "bytes={}-{}".format(start, seg.end - 1)
            elif start > 0 and self.range_ok:
                headers["Range"] = "bytes={}-".format(start)
            try:
                async with self.mgr.conn_sem:
                    async with self.mgr.session.get(
                        self.url, headers=headers, allow_redirects=True,
                        timeout=aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=20),
                    ) as resp:
                        status = resp.status
                        if status == 206:
                            # 流式续传时尝试从 Content-Range 获知总大小
                            if seg.size is None:
                                cr = resp.headers.get("Content-Range") or ""
                                total = cr.rsplit("/", 1)[-1] if cr else ""
                                if total.isdigit():
                                    self.total = int(total)
                                    seg.end = self.total
                            await self._stream(seg, resp)
                            return
                        elif status == 200:
                            # 服务器忽略 Range：从头下载
                            if seg.done > 0:
                                seg.done = 0
                                try:
                                    with open(seg.path, "wb"):
                                        pass
                                except OSError:
                                    pass
                            await self._stream(seg, resp)
                            return
                        elif status == 416:
                            cr = resp.headers.get("Content-Range") or ""
                            total = cr.rsplit("/", 1)[-1] if cr else ""
                            if total.isdigit() and self.total and int(total) == self.total:
                                seg.done = seg.size or 0
                                return
                            if seg.size is not None and seg.done >= seg.size:
                                return
                            raise TaskError("服务器不支持续传 (416)")
                        elif status == 401:
                            raise TaskError("需要登录 / Token (401)")
                        elif status == 403:
                            raise TaskError("禁止访问 (403)，请检查 Token 或文件权限")
                        elif status == 404:
                            raise TaskError("文件不存在 (404)")
                        elif status == 429 or status >= 500:
                            raise RetryableError("服务器返回 {}".format(status))
                        else:
                            raise TaskError("HTTP {}".format(status))
            except TaskPaused:
                raise
            except TaskError:
                raise
            except RetryableError:
                pass
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError, OSError):
                if self._cancel.is_set():
                    raise TaskPaused()
            except Exception:
                if self._cancel.is_set():
                    raise TaskPaused()
            retries += 1
            if retries > max_retries:
                raise TaskError("重试 {} 次后仍然失败".format(max_retries))
            backoff = min(30.0, 1.5 * (2 ** min(retries, 6)))
            await asyncio.sleep(backoff)

    async def _stream(self, seg: Segment, resp) -> None:
        mode = "ab" if seg.done > 0 else "wb"
        with open(seg.path, mode) as f:
            while True:
                if self._cancel.is_set():
                    raise TaskPaused()
                try:
                    chunk = await asyncio.wait_for(resp.content.read(CHUNK), timeout=15)
                except asyncio.TimeoutError:
                    if self._cancel.is_set():
                        raise TaskPaused()
                    raise RetryableError("读取超时")
                if not chunk:
                    seg.eof = True
                    return
                f.write(chunk)
                seg.done += len(chunk)
                await self.mgr.throttle.wait(len(chunk))

    # ---------------- 合并与校验 ----------------
    async def _finalize(self) -> None:
        if self.total is not None:
            got = sum(s.done for s in self._segs)
            if got != self.total:
                raise TaskError("下载不完整：{}/{} 字节".format(got, self.total))

        final = os.path.join(self.dest_dir, self.name)
        tmp = final + ".tdtmp"
        with open(tmp, "wb") as out:
            for seg in self._segs:
                with open(seg.path, "rb") as f:
                    while True:
                        chunk = f.read(CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
                        if self._hash:
                            self._hash.update(chunk)
        os.replace(tmp, final)
        self.file_path = final
        self._cleanup_parts()

        if self.total is not None:
            size = os.path.getsize(final)
            if size != self.total:
                raise TaskError("文件大小不符：期望 {}，实际 {}".format(self.total, size))
        if self._hash and self.sha256:
            if self._hash.hexdigest() != self.sha256:
                raise TaskError("SHA256 校验失败，文件可能已损坏")
        if self._hash and self.md5 and not self.sha256:
            if self._hash.hexdigest() != self.md5:
                raise TaskError("MD5 校验失败，文件可能已损坏")

    def _verify_hash(self, path: str) -> bool:
        """校验已存在文件的哈希（无哈希要求时直接通过）。"""
        if not (self.sha256 or self.md5):
            return True
        h = hashlib.sha256() if self.sha256 else hashlib.md5()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest() == (self.sha256 or self.md5)
        except OSError:
            return False

    # ---------------- 速率统计 ----------------
    def _computed_downloaded(self) -> int:
        return sum(s.done for s in self._segs)

    async def _ticker(self) -> None:
        last = time.monotonic()
        last_bytes = 0
        while True:
            await asyncio.sleep(0.25)
            if self._cancel.is_set():
                return
            now = time.monotonic()
            cur = self._computed_downloaded()
            inst = (cur - last_bytes) / max(0.001, now - last)
            self.speed = inst if self.speed == 0 else self.speed * 0.6 + inst * 0.4
            last_bytes = cur
            last = now
            self.downloaded = cur
            if self.total:
                self.percent = min(100.0, cur / self.total * 100.0)
                self.eta = max(0, int((self.total - cur) / self.speed)) if self.speed > 0.5 else None
            else:
                self.percent = 0.0


class Manager:
    """任务管理器：负责设置、任务持久化、并发控制与全局限速。"""

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.settings: dict = {}
        self.tasks: Dict[str, DownloadTask] = {}
        self.session: Optional[aiohttp.ClientSession] = None
        self.conn_sem: Optional[asyncio.Semaphore] = None
        self.throttle = Throttle()
        self._persist_lock = asyncio.Lock()

    # ---------------- 生命周期 ----------------
    async def start(self) -> None:
        self.settings = self._load_settings()
        self.conn_sem = asyncio.Semaphore(int(self.settings.get("max_connections") or 48))
        self.throttle.rate = int(self.settings.get("speed_limit") or 0)
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=0, enable_cleanup_closed=True),
            timeout=aiohttp.ClientTimeout(total=None),
        )
        self._load_tasks()
        for t in self.tasks.values():
            if t.state in ("downloading", "waiting"):
                t.state = "waiting"
            elif t.state == "paused" and t.auto_paused:
                # App 退出时自动暂停的任务 → 重启后自动续传
                t.state = "waiting"
        asyncio.create_task(self._pump())
        asyncio.create_task(self._persist_loop())

    async def stop(self) -> None:
        for t in self.tasks.values():
            if t.state == "downloading":
                t.auto_paused = True   # 标记：重启后应自动续传
                t.pause()
        if self.session:
            await self.session.close()
        await self.persist()

    async def _pump(self) -> None:
        while True:
            try:
                for t in list(self.tasks.values()):
                    if t.state == "waiting" and (t._run_task is None or t._run_task.done()):
                        t.start()
            except Exception:
                log.exception("pump error")
            await asyncio.sleep(0.5)

    async def _persist_loop(self) -> None:
        while True:
            await asyncio.sleep(3)
            await self.persist()

    # ---------------- 任务 CRUD ----------------
    def create_task(self, spec: dict) -> DownloadTask:
        headers = dict(spec.get("headers") or {})
        if spec.get("kind") == "hf" and self.settings.get("hf_token"):
            headers.setdefault("Authorization", "Bearer {}".format(self.settings["hf_token"]))
        if spec.get("kind") == "gdc" and self.settings.get("gdc_token"):
            headers.setdefault("X-Auth-Token", self.settings["gdc_token"])
        spec = dict(spec)
        spec["headers"] = headers
        t = DownloadTask(spec, self)
        self.tasks[t.id] = t
        return t

    def remove_task(self, tid: str) -> None:
        self.tasks.pop(tid, None)

    def reveal(self, tid: str) -> Optional[str]:
        import subprocess
        import sys
        t = self.tasks.get(tid)
        if not t:
            return None
        path = t.file_path or t.dest_dir
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if t.file_path else ["open", path])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", path] if t.file_path else ["explorer", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path) if t.file_path else path])
        return path

    def reveal_dir(self, path: str) -> None:
        import subprocess
        import sys
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif os.name == "nt":
            subprocess.Popen(["explorer", path])
        else:
            subprocess.Popen(["xdg-open", path])

    # ---------------- 持久化 ----------------
    def _load_settings(self) -> dict:
        path = os.path.join(self.data_dir, "settings.json")
        defaults = {
            "default_dir": os.path.expanduser("~/Downloads/TurboDown"),
            "segments": 8,
            "max_connections": 48,
            "speed_limit": 0,      # 0 = 不限速（字节/秒）
            "max_retries": 10,
            "hf_base": "",         # 留空 = 自动检测
            "theme": "ocean",      # 皮肤：预设 id 或 custom:色相
            "hf_token": "",
            "gdc_token": "",
        }
        try:
            with open(path, "r", encoding="utf-8") as f:
                import json
                data = json.load(f)
            defaults.update({k: v for k, v in data.items() if k in defaults})
        except (OSError, ValueError):
            pass
        os.makedirs(defaults["default_dir"], exist_ok=True)
        return defaults

    def save_settings(self, patch: dict) -> dict:
        for k in ("default_dir", "segments", "max_connections", "speed_limit",
                  "max_retries", "hf_base", "theme", "hf_token", "gdc_token"):
            if k in patch:
                self.settings[k] = patch[k]
        os.makedirs(self.settings["default_dir"], exist_ok=True)
        self.throttle.rate = int(self.settings.get("speed_limit") or 0)
        self.conn_sem = asyncio.Semaphore(int(self.settings.get("max_connections") or 48))
        self._write_settings()
        return self.public_settings()

    def _write_settings(self) -> None:
        import json
        path = os.path.join(self.data_dir, "settings.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def public_settings(self) -> dict:
        s = dict(self.settings)
        s["has_hf_token"] = bool(s.get("hf_token"))
        s["has_gdc_token"] = bool(s.get("gdc_token"))
        s.pop("hf_token", None)
        s.pop("gdc_token", None)
        return s

    def _load_tasks(self) -> None:
        import json
        path = os.path.join(self.data_dir, "state.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for spec in data.get("tasks", []):
                if spec.get("id") and spec.get("url"):
                    spec = dict(spec)
                    # 兼容历史/前端字段：dest -> dest_dir
                    spec.setdefault("dest_dir", spec.get("dest"))
                    self.create_task(spec)
        except (OSError, ValueError):
            pass

    async def persist(self) -> None:
        import json
        async with self._persist_lock:
            data = {
                "tasks": [t.persist_dict() for t in self.tasks.values()],
            }
            path = os.path.join(self.data_dir, "state.json")
            tmp = path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            except OSError:
                pass
