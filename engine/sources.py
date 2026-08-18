# -*- coding: utf-8 -*-
"""数据源辅助：HuggingFace / GEO / GDC(TCGA) 文件列表解析。"""
from __future__ import annotations

import re
import urllib.parse
from typing import List, Optional

import aiohttp


class SourceError(Exception):
    """数据源解析错误（带中文提示）。"""


# ---------------- HuggingFace ----------------

def hf_base_url(mgr) -> str:
    """返回 HF 基础地址；settings 里配了镜像就用镜像，否则自动探测。"""
    base = (mgr.settings.get("hf_base") or "").strip().rstrip("/")
    if base:
        return base
    return mgr.hf_base_detected or "https://huggingface.co"


async def hf_list_files(session, repo: str, revision: str = "main",
                        repo_type: str = "models", token: Optional[str] = None,
                        hf_base: str = "https://huggingface.co") -> List[dict]:
    """列出仓库内所有文件。models 用 blobs 接口（一次返回全部），datasets 用 tree 接口。"""
    headers = {"Authorization": "Bearer {}".format(token)} if token else {}
    repo = repo.strip()
    if not repo or "/" not in repo:
        raise SourceError("仓库 ID 格式应为 用户名/仓库名，例如 Qwen/Qwen2.5-7B-Instruct")
    revision = urllib.parse.quote(revision or "main")

    files: List[dict] = []
    if repo_type == "models":
        url = "{}/api/models/{}?blobs=true".format(hf_base, repo)
        async with session.get(url, headers=headers,
                               timeout=aiohttp.ClientTimeout(total=180)) as r:
            if r.status == 401:
                raise SourceError("需要 Token：该仓库受访问控制（gated），请在设置中填入 HuggingFace Token")
            if r.status == 404:
                raise SourceError("仓库不存在或已改名：{}".format(repo))
            if r.status == 429:
                raise SourceError("请求过于频繁 (429)，请稍后再试")
            if r.status >= 500:
                raise SourceError("服务器错误 ({})，镜像站可能不可用，请换一个镜像".format(r.status))
            if r.status != 200:
                raise SourceError("HuggingFace 返回 {}".format(r.status))
            data = await r.json()
        for s in data.get("siblings", []):
            lfs = s.get("lfs") or {}
            files.append({
                "name": s.get("rfilename", ""),
                "size": int(s.get("size") or 0),
                "lfs": bool(s.get("lfs")),
                "sha256": (lfs.get("sha256") or lfs.get("oid") or "").strip() or None,
            })
    else:
        # datasets：tree 接口，支持分页
        cursor = None
        for _ in range(500):
            u = "{}/api/datasets/{}/tree/{}?recursive=true&expand[]=lfs".format(
                hf_base, repo, revision)
            if cursor:
                u += "&cursor=" + urllib.parse.quote(str(cursor))
            async with session.get(u, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=180)) as r:
                if r.status == 401:
                    raise SourceError("需要 Token：该数据集受访问控制（gated）")
                if r.status == 404:
                    raise SourceError("数据集不存在或已改名：{}".format(repo))
                if r.status == 429:
                    raise SourceError("请求过于频繁 (429)，请稍后再试")
                if r.status >= 500:
                    raise SourceError("服务器错误 ({})，镜像站可能不可用".format(r.status))
                if r.status != 200:
                    raise SourceError("HuggingFace 返回 {}".format(r.status))
                data = await r.json()
            for item in data:
                if item.get("type") == "file":
                    lfs = item.get("lfs") or {}
                    files.append({
                        "name": item.get("path", ""),
                        "size": int(item.get("size") or 0),
                        "lfs": bool(item.get("lfs")),
                        "sha256": (lfs.get("sha256") or lfs.get("oid") or "").strip() or None,
                    })
            nxt = None
            if data and isinstance(data[-1], dict):
                nxt = data[-1].get("nextCursor") or data[-1].get("cursor")
            if not nxt:
                nxt = r.headers.get("X-Next-Cursor") or r.headers.get("Link")
            if not nxt:
                break
            cursor = nxt
    files.sort(key=lambda f: (-f["size"], f["name"]))
    return files


def hf_resolve_url(base: str, repo: str, revision: str, path: str) -> str:
    return "{}/{}/resolve/{}/{}".format(
        base.rstrip("/"), repo, urllib.parse.quote(revision),
        "/".join(urllib.parse.quote(p) for p in path.split("/")))


# ---------------- GEO ----------------

def geo_series_dir(gse: str) -> str:
    num = gse[3:]
    if not num.isdigit():
        raise SourceError("无效的 GSE 编号：{}（示例：GSE1000）".format(gse))
    return "GSE" + num.zfill(3)[:3]


async def geo_list_files(session, gse: str) -> dict:
    """返回 GSE 的 series matrix 与 supplementary 文件列表。"""
    gse = gse.strip().upper()
    d = geo_series_dir(gse)
    base = "https://ftp.ncbi.nlm.nih.gov/geo/series/{}/{}".format(d, gse)
    matrix = "{}/matrix/{}_series_matrix.txt.gz".format(base, gse)
    family_soft = "{}/{}_family.soft.gz".format(base, gse)

    files: List[dict] = [
        {"name": "{}_series_matrix.txt.gz".format(gse), "url": matrix, "kind": "series matrix"},
        {"name": "{}_family.soft.gz".format(gse), "url": family_soft, "kind": "family soft"},
    ]
    suppl = "{}/suppl/".format(base)
    try:
        async with session.get(suppl, timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 200:
                html = await r.text()
                for m in re.finditer(r'href="([^"]+)"', html):
                    href = m.group(1)
                    if href.endswith("/") or href.startswith("?") or ".." in href:
                        continue
                    if href.lower().startswith("gse") and not href.lower().startswith("gse_"):
                        files.append({"name": href, "url": suppl + href, "kind": "supplementary"})
    except Exception:
        pass
    return {"gse": gse, "base": base, "files": files}


# ---------------- GDC / TCGA ----------------

def gdc_parse_manifest(text: str) -> List[dict]:
    """解析 gdc_manifest.txt：file_id / file_name / md5 / size / state"""
    files: List[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("file_id"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        fid = parts[0].strip()
        fname = parts[1].strip()
        md5 = parts[2].strip().lower() if len(parts) > 2 else ""
        size = parts[3].strip() if len(parts) > 3 else ""
        files.append({
            "file_id": fid,
            "name": fname,
            "url": "https://api.gdc.cancer.gov/data/{}".format(fid),
            "md5": md5,
            "size": int(size) if size.isdigit() else None,
        })
    return files


def gdc_file_url(file_id: str) -> str:
    return "https://api.gdc.cancer.gov/data/{}".format(file_id.strip())
