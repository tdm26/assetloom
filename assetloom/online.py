"""Online libraries: Poly Haven and ambientCG (official public APIs), Poliigon (website).

* Poly Haven - api.polyhaven.com. Free for any use. Its terms ask every client to
  send a unique User-Agent and to credit "Powered by Poly Haven" in the UI.
  Assets are CC0.
* ambientCG - ambientcg.com/api/v2/full_json. Assets are CC0.
* Poliigon has no public API for third-party apps, so AssetLoom does not scrape
  it. Instead it opens poliigon.com searches in your browser, and indexes the
  folder your Poliigon downloads go to (the scanner understands Poliigon naming).

Downloads land in ``<downloads>/<Source>/<asset id>/`` with a small
``assetloom-source.json`` (source, URL, licence) so you always know where an asset
came from. The folder is then rescanned and the asset appears in the library.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field

from . import __version__, config

USER_AGENT = "AssetLoom/%s (desktop asset library; +https://github.com/)" % __version__
CACHE_DIR = os.path.join(config.HOME, "online-cache")
CACHE_TTL = 12 * 3600


@dataclass
class OnlineAsset:
    source: str
    id: str
    name: str
    type: str                       # material | model | hdri
    thumb_url: str = ""
    tags: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    resolutions: list[str] = field(default_factory=list)
    page_url: str = ""
    license: str = "CC0"
    extra: dict = field(default_factory=dict)


class OnlineError(Exception):
    pass


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception as exc:
        raise OnlineError("%s: %s" % (urllib.parse.urlparse(url).netloc, exc))


def http_json(url: str, cache_key: str | None = None, ttl: int = CACHE_TTL):
    if cache_key:
        p = os.path.join(CACHE_DIR, cache_key + ".json")
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < ttl:
            try:
                with open(p, encoding="utf-8") as fh:
                    return json.load(fh)
            except (OSError, ValueError):       # cut off while it was written: ask again
                pass
    try:
        data = json.loads(http_get(url))
    except ValueError as exc:
        raise OnlineError("%s sent an answer that can't be read. Try again later." % (
            urllib.parse.urlparse(url).netloc)) from exc
    if cache_key:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = "%s.%d.tmp" % (p, threading.get_ident())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, p)
    return data


def download_file(url: str, dest: str, progress=None, cancelled=None) -> str:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise OnlineError("Cancelled")
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        # a lost connection looks like the end of the file; packed answers are longer than they say
        if total and done < total:
            raise OnlineError("The connection was lost after %d%% of %s. Try again." % (
                100 * done // total, os.path.basename(dest)))
        os.replace(tmp, dest)
    except Exception as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        if isinstance(exc, OnlineError):
            raise
        raise OnlineError(str(exc)) from exc
    return dest


def thumb_cache_path(asset: OnlineAsset) -> str:
    safe = "".join(c if c.isalnum() else "_" for c in asset.id)
    return os.path.join(CACHE_DIR, "thumbs", asset.source, safe + ".img")


def fetch_thumb(asset: OnlineAsset) -> str | None:
    if not asset.thumb_url:
        return None
    p = thumb_cache_path(asset)
    if not os.path.exists(p):
        download_file(asset.thumb_url, p)
    return p


def _write_source(folder: str, asset: OnlineAsset, files: list[str]):
    info = {"source": asset.source, "id": asset.id, "name": asset.name, "url": asset.page_url,
            "license": asset.license, "downloaded": time.time(),
            "files": [os.path.relpath(f, folder) for f in files]}
    with open(os.path.join(folder, "assetloom-source.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1)


def _safe_extract(zf: zipfile.ZipFile, dest: str) -> list[str]:
    dest = os.path.abspath(dest)
    out = []
    for info in zf.infolist():
        if info.is_dir():
            continue
        target = os.path.abspath(os.path.join(dest, info.filename))
        if not target.startswith(dest + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as fh:
            shutil.copyfileobj(src, fh)
        out.append(target)
    return out


# ------------------------------------------------------------------ Poly Haven
class PolyHaven:
    name = "Poly Haven"
    key = "polyhaven"
    credit = "Powered by Poly Haven"
    api = "https://api.polyhaven.com"
    types = {"material": "textures", "model": "models", "hdri": "hdris"}
    # Poly Haven map names -> file label AssetLoom's scanner recognises
    MAP_LABELS = {"diffuse": "diff", "diff": "diff", "albedo": "diff", "col": "diff",
                  "nor_gl": "nor_gl", "normal": "nor_gl", "rough": "rough", "roughness": "rough",
                  "ao": "ao", "displacement": "disp", "disp": "disp", "metal": "metal",
                  "metallic": "metal", "arm": "arm", "opacity": "alpha", "alpha": "alpha",
                  "emission": "emission", "specular": "spec", "translucent": "translucency"}

    def search(self, query: str = "", type_: str = "material", category: str = "",
               offset: int = 0, limit: int = 60) -> list[OnlineAsset]:
        t = self.types[type_]
        url = "%s/assets?type=%s" % (self.api, t)
        if category:
            url += "&categories=" + urllib.parse.quote(category)
        data = http_json(url, "polyhaven_%s_%s" % (t, category or "all"))
        return self.parse_assets(data, type_, query)[offset:offset + limit]

    def parse_assets(self, data: dict, type_: str, query: str = "") -> list[OnlineAsset]:
        words = [w for w in query.lower().split() if w]
        out = []
        for aid, a in data.items():
            hay = " ".join([aid, a.get("name", "")] + list(a.get("tags", []))
                           + list(a.get("categories", []))).lower()
            if words and not all(w in hay for w in words):
                continue
            mx = a.get("max_resolution") or []
            top = max(mx) if mx else 0
            res = [r for r in ("1k", "2k", "4k", "8k", "16k") if int(r[:-1]) * 1024 <= max(top, 1024)]
            out.append(OnlineAsset(
                source=self.key, id=aid, name=a.get("name", aid), type=type_,
                thumb_url=a.get("thumbnail_url") or "https://cdn.polyhaven.com/asset_img/thumbs/%s.png?width=256" % aid,
                tags=list(a.get("tags", [])), categories=list(a.get("categories", [])),
                resolutions=res or ["1k", "2k", "4k"],
                page_url="https://polyhaven.com/a/%s" % aid,
                extra={"downloads": a.get("download_count", 0)}))
        out.sort(key=lambda x: -x.extra.get("downloads", 0))
        return out

    def plan_files(self, files: dict, asset: OnlineAsset, res: str) -> list[tuple[str, str]]:
        """[(url, relative path)] to download for one asset at a resolution."""
        plan = []

        def pick(by_res: dict, prefer=("jpg", "png", "exr")):
            node = by_res.get(res) or by_res.get(sorted(by_res)[0]) if by_res else None
            if not node:
                return None, None
            for fmt in prefer:
                if fmt in node and isinstance(node[fmt], dict) and "url" in node[fmt]:
                    return node[fmt], fmt
            return None, None

        if asset.type == "hdri":
            f, fmt = pick(files.get("hdri", {}), ("hdr", "exr"))
            if f:
                plan.append((f["url"], "%s_%s.%s" % (asset.id, res, fmt)))
            tm = files.get("tonemapped")
            if isinstance(tm, dict) and tm.get("url"):
                plan.append((tm["url"], "%s_%s_preview.jpg" % (asset.id, res)))
            return plan
        if asset.type == "model":
            node = files.get("gltf", {}).get(res) or next(iter(files.get("gltf", {}).values()), {})
            g = node.get("gltf") if isinstance(node, dict) else None
            if g and g.get("url"):
                plan.append((g["url"], os.path.basename(urllib.parse.urlparse(g["url"]).path)))
                for rel, inc in (g.get("include") or {}).items():
                    if isinstance(inc, dict) and inc.get("url"):
                        plan.append((inc["url"], rel))
            return plan
        for map_name, by_res in files.items():
            label = self.MAP_LABELS.get(map_name.lower())
            if not label or not isinstance(by_res, dict):
                continue
            prefer = ("exr", "png", "jpg") if label == "disp" and False else ("jpg", "png", "exr")
            f, fmt = pick(by_res, prefer)
            if f:
                plan.append((f["url"], "%s_%s_%s.%s" % (asset.id, label, res, fmt)))
        return plan

    def download(self, asset: OnlineAsset, res: str, dest_root: str, progress=None,
                 cancelled=None) -> str:
        files = http_json("%s/files/%s" % (self.api, urllib.parse.quote(asset.id)))
        plan = self.plan_files(files, asset, res)
        if not plan:
            raise OnlineError("No downloadable files at %s" % res)
        folder = os.path.join(dest_root, "Poly Haven", asset.id)
        done = []
        for i, (url, rel) in enumerate(plan):
            dest = os.path.normpath(os.path.join(folder, rel))
            if not dest.startswith(os.path.abspath(folder)):
                continue
            download_file(url, dest, (lambda d, t, i=i: progress and progress(i, len(plan), d, t)),
                          cancelled)
            done.append(dest)
        _write_source(folder, asset, done)
        return folder


# ------------------------------------------------------------------ ambientCG
class AmbientCG:
    name = "ambientCG"
    key = "ambientcg"
    credit = "Assets from ambientCG.com (CC0)"
    api = "https://ambientcg.com/api/v2/full_json"
    types = {"material": "Material", "model": "3DModel", "hdri": "HDRI"}

    def search(self, query: str = "", type_: str = "material", category: str = "",
               offset: int = 0, limit: int = 60) -> list[OnlineAsset]:
        params = {"type": self.types[type_], "limit": str(limit), "offset": str(offset),
                  "sort": "Popular", "include": "downloadData,previewData,tagData,displayData"}
        if query:
            params["q"] = query
        if category:
            params["category"] = category
        url = self.api + "?" + urllib.parse.urlencode(params)
        key = "ambientcg_" + "_".join("%s-%s" % kv for kv in sorted(params.items()) if kv[0] != "include")
        key = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)[:150]
        return self.parse_assets(http_json(url, key), type_)

    @staticmethod
    def _downloads(node) -> list[dict]:
        """Find every download entry (dicts with an attribute and a link) anywhere inside."""
        found = []
        if isinstance(node, dict):
            link = node.get("fullDownloadPath") or node.get("downloadLink") or node.get("rawLink")
            if link and node.get("attribute"):
                found.append({"url": link, "attribute": node["attribute"],
                              "size": node.get("size") or node.get("filesize") or 0,
                              "type": node.get("filetype") or node.get("fileType") or ""})
            for v in node.values():
                found += AmbientCG._downloads(v)
        elif isinstance(node, list):
            for v in node:
                found += AmbientCG._downloads(v)
        return found

    def parse_assets(self, data: dict, type_: str) -> list[OnlineAsset]:
        out = []
        for a in data.get("foundAssets", []) or []:
            aid = a.get("assetId") or a.get("id")
            if not aid:
                continue
            prev = a.get("previewImage") or {}
            thumb = ""
            for k in ("256-PNG", "256-JPG-242424", "256-JPG-FFFFFF", "512-PNG", "128-PNG"):
                if prev.get(k):
                    thumb = prev[k]
                    break
            if not thumb and prev:
                thumb = next(iter(prev.values()))
            dls = self._downloads(a.get("downloadFolders") or a)
            res = sorted({d["attribute"] for d in dls}, key=_attr_sort)
            out.append(OnlineAsset(
                source=self.key, id=aid, name=a.get("displayName") or aid, type=type_,
                thumb_url=thumb, tags=list(a.get("tags") or []),
                categories=[a.get("displayCategory") or a.get("category") or ""],
                resolutions=res, page_url=a.get("shortLink") or "https://ambientcg.com/view?id=%s" % aid,
                extra={"downloads": dls}))
        return out

    def download(self, asset: OnlineAsset, res: str, dest_root: str, progress=None,
                 cancelled=None) -> str:
        dls = asset.extra.get("downloads") or []
        pick = next((d for d in dls if d["attribute"] == res), None)
        if pick is None:
            raise OnlineError("%s is not available in %s" % (asset.name, res))
        folder = os.path.join(dest_root, "ambientCG", asset.id)
        os.makedirs(folder, exist_ok=True)
        name = os.path.basename(urllib.parse.urlparse(pick["url"]).path) or (asset.id + ".zip")
        if "file=" in pick["url"]:
            name = urllib.parse.parse_qs(urllib.parse.urlparse(pick["url"]).query).get("file", [name])[0]
        target = os.path.join(folder, name)
        download_file(pick["url"], target, (lambda d, t: progress and progress(0, 1, d, t)), cancelled)
        files = [target]
        if zipfile.is_zipfile(target):
            with zipfile.ZipFile(target) as z:
                files = _safe_extract(z, folder)
            os.remove(target)
        _write_source(folder, asset, files)
        return folder


def _attr_sort(attr: str):
    num = "".join(c for c in attr.split("-")[0] if c.isdigit())
    return (int(num) if num else 999, attr)


# ------------------------------------------------------------------ Poliigon (website only)
class Poliigon:
    name = "Poliigon"
    key = "poliigon"
    credit = "Poliigon assets are downloaded on poliigon.com with your own account"

    @staticmethod
    def search_url(query: str, type_: str) -> str:
        path = {"material": "textures", "model": "models", "hdri": "hdrs"}.get(type_, "search")
        q = urllib.parse.quote(query) if query else ""
        return "https://www.poliigon.com/%s%s" % (path, ("?search=" + q) if q else "")


SOURCES = {PolyHaven.key: PolyHaven(), AmbientCG.key: AmbientCG()}


def load_thumb_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def is_image_bytes(b: bytes) -> bool:
    try:
        from PIL import Image
        Image.open(io.BytesIO(b)).verify()
        return True
    except Exception:
        return False
