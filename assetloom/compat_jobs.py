"""Talk to DAZ Studio and Blender for the compatibility system.

* ``start_index``      runs ``python -m assetloom.compat index`` as a separate, quiet process
                       (new or changed DAZ files are read; the window never waits for it).
* ``start_daz_probe``  starts DAZ Studio in the background with the Compatibility Probe
                       script: DAZ loads the figure, lists the morphs it attaches, applies
                       presets and reports what changed.
* ``start_blender_verify`` starts a hidden Blender that imports the figure with
                       Diffeomorphic and checks each item really arrives.
* ``queue_apply``      sends one item to the running DAZ Studio or Blender (their queues).
* ``ingest_*``         store what DAZ / Blender reported in the compatibility database.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid

from . import config, dazfile
from .compat_store import CompatStore

COMPAT_DIR = os.path.join(config.HOME, "compat")
_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0


def _popen(args, log_name: str, cwd: str | None = None):
    os.makedirs(os.path.join(config.HOME, "logs"), exist_ok=True)
    log = open(os.path.join(config.HOME, "logs", log_name), "w", encoding="utf-8", errors="replace")
    kw = {"stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL, "cwd": cwd}
    if _NO_WINDOW:
        kw["creationflags"] = _NO_WINDOW
    try:
        p = subprocess.Popen(args, **kw)
    finally:
        log.close()
    return p


def _python() -> str:
    """A Python that can run the indexer without a console window."""
    exe = sys.executable or "python"
    if sys.platform.startswith("win") and exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            return w
    return exe


def start_index(roots, resource_dir: str, db: str | None = None):
    args = [_python(), "-m", "assetloom.compat", "index", *roots]
    if db:
        args += ["--db", db]
    return _popen(args, "compat-index.log", cwd=resource_dir)


def stop_index(store: CompatStore) -> None:
    open(os.path.join(os.path.dirname(store.path), "compat.stop"), "w").close()


def index_running(store: CompatStore) -> bool:
    pid = store.get_env("indexer_pid", 0) or 0
    if not pid:
        return False
    try:
        if sys.platform.startswith("win"):
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return code.value == 259           # STILL_ACTIVE
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, AttributeError):
        return False


# ------------------------------------------------------------------ which file loads the figure
def figure_file(engine, main: dict, selected_path: str = "") -> str:
    """A .duf that loads the figure (the selected item if it does), else the figure .dsf."""
    if selected_path.lower().endswith(".duf"):
        f = engine.store.file(selected_path) or {}
        nodes = f.get("nodes") or []
        if nodes and nodes[0].get("file") == main.get("url"):
            return selected_path
    best = None
    for f in engine.store.files_by_kind("figure", "character"):
        nodes = f.get("nodes") or []
        if nodes and nodes[0].get("file") == main.get("url") and not f.get("modifiers"):
            if best is None or len(f["path"]) < len(best):
                best = f["path"]
    return best or main.get("path", "")


def _mod_of(r: dict, main: dict) -> dict:
    return {"kind": r.get("kind"), "path": r["path"], "id": r.get("id", ""), "label": r.get("label", ""),
            "target": main.get("canon", "")}


# ------------------------------------------------------------------ DAZ Studio
def build_probe_script(resource_dir: str) -> str:
    from . import services
    dest = os.path.join(COMPAT_DIR, "daz_scripts")
    services.build_daz_scripts(os.path.join(resource_dir, "hosts", "daz"), dest)
    return os.path.join(dest, "AssetLoom Compatibility Probe.dsa")


def start_daz_probe(engine, main: dict, results: list[dict], daz_exe: str, resource_dir: str,
                    selected_path: str = "", headless: bool = True, limit: int = 60):
    """Background DAZ Studio check of up to ``limit`` items. Returns (process, job dict)."""
    os.makedirs(COMPAT_DIR, exist_ok=True)
    jid = uuid.uuid4().hex[:8]
    job = {"id": jid, "figure": figure_file(engine, main, selected_path), "node_id": main.get("node_id", ""),
           "target": main.get("canon", ""), "items": [_mod_of(r, main) for r in results[:limit]],
           "out": os.path.join(COMPAT_DIR, "daz_probe_%s_result.json" % jid).replace("\\", "/"), "quit": True,
           "started": time.time()}
    jp = os.path.join(COMPAT_DIR, "daz_probe_%s.json" % jid)
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    script = build_probe_script(resource_dir)
    args = [daz_exe, "-instanceName", "AssetLoomCheck", "-noPrompt", "-noDefaultScene"]
    if headless:
        args.append("-headless")
    args += ["-scriptArg", jp.replace("\\", "/"), script]
    return _popen(args, "compat-daz.log"), job


def ingest_daz(store: CompatStore, job: dict, stamp: str, engine=None) -> dict:
    """Store a probe result: per item ok/failed, and the morph files DAZ attached."""
    try:
        with open(job["out"], encoding="utf-8") as fh:
            res = json.load(fh)
    except (OSError, ValueError):
        return {"ok": False, "message": "DAZ Studio wrote no result (see logs/compat-daz.log and logs/daz.log)."}
    items = [(it["path"], bool(it.get("ok")), it.get("message", "")) for it in res.get("items", [])]
    # every morph DAZ attached to the figure counts as DAZ-confirmed for it
    if engine is not None:
        attached = set()
        for m in res.get("morphs", []):
            f, _frag, _p = dazfile.split_url(m.get("uri", ""))
            if f:
                attached.add(f)
        if attached:
            for r in engine.store.morphs_for([job["target"]]):
                if r["url"] in attached and r["path"] not in {i[0] for i in items}:
                    items.append((r["path"], True, "attached by DAZ Studio when the figure loaded"))
    store.put_verify("daz", job["target"], items, stamp)
    ok = sum(1 for i in items if i[1])
    return {"ok": not res.get("errors"), "message": "DAZ Studio checked %d items: %d worked%s." % (
        len(items), ok, ("; " + res["errors"][0]) if res.get("errors") else ""), "morphs": len(res.get("morphs", []))}


# ------------------------------------------------------------------ Blender
def start_blender_verify(engine, main: dict, results: list[dict], blender_exe: str, resource_dir: str,
                         selected_path: str = "", limit: int = 40):
    os.makedirs(COMPAT_DIR, exist_ok=True)
    jid = uuid.uuid4().hex[:8]
    job = {"id": jid, "figure": figure_file(engine, main, selected_path), "target": main.get("canon", ""),
           "content_dirs": engine.roots, "items": [_mod_of(r, main) for r in results[:limit]
                                                   if r.get("kind") != "wearable"],
           "out": os.path.join(COMPAT_DIR, "blender_verify_%s_result.json" % jid), "started": time.time()}
    jp = os.path.join(COMPAT_DIR, "blender_verify_%s.json" % jid)
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    script = os.path.join(resource_dir, "hosts", "blender", "assetloom_verify.py")
    # -y: Diffeomorphic's morph drivers are Python expressions, which background Blender
    # would otherwise refuse to run (every slider would look dead)
    return _popen([blender_exe, "-b", "-y", "--python", script, "--", jp], "compat-blender.log"), job


def ingest_blender(store: CompatStore, job: dict, stamp: str) -> dict:
    try:
        with open(job["out"], encoding="utf-8") as fh:
            res = json.load(fh)
    except (OSError, ValueError):
        return {"ok": False, "message": "Blender wrote no result (see logs/compat-blender.log)."}
    items = [(it["path"], bool(it.get("ok")), it.get("message", "")) for it in res.get("items", [])]
    if res.get("errors") and not items:
        # the figure itself failed: every item fails with that reason
        msg = res["errors"][0]
        items = [(it["path"], False, "Figure import failed: " + msg) for it in job.get("items", [])]
    store.put_verify("blender", job["target"], items, stamp)
    ok = sum(1 for i in items if i[1])
    return {"ok": not res.get("errors"), "message": "Blender (Diffeomorphic %s) checked %d items: %d arrived intact%s." % (
        res.get("diffeo") or "?", len(items), ok, ("; " + res["errors"][0]) if res.get("errors") else "")}


def ingest_apply_results(store: CompatStore, stamp: str) -> int:
    """Results the Blender add-on wrote after applying items from the panel."""
    rdir = os.path.join(COMPAT_DIR, "results")
    n = 0
    try:
        names = [x for x in os.listdir(rdir) if x.endswith(".json")]
    except OSError:
        return 0
    for name in names:
        p = os.path.join(rdir, name)
        try:
            with open(p, encoding="utf-8") as fh:
                r = json.load(fh)
            if r.get("path") and r.get("target"):
                store.put_verify("blender", r["target"], [(r["path"], bool(r.get("ok")), r.get("message", ""))], stamp)
                n += 1
            os.remove(p)
        except (OSError, ValueError):
            continue
    return n


# ------------------------------------------------------------------ apply in the running app
def queue_apply(host: str, r: dict, main: dict, value: float | None = None, content_dirs=(),
                figure_label: str = "", queue_dir: str | None = None) -> str:
    mod = _mod_of(r, main)
    mod["value"] = value
    mod["figure_label"] = figure_label
    if host == "blender":
        mod["content_dirs"] = list(content_dirs)
    job = {"version": 1, "id": uuid.uuid4().hex, "created": time.time(), "host": host, "action": "apply_mod",
           "mod": mod, "asset": {"name": r.get("label", ""), "type": "daz", "primary": r["path"]}, "options": {}}
    qdir = os.path.join(queue_dir or config.QUEUE_DIR, host)
    os.makedirs(qdir, exist_ok=True)
    path = os.path.join(qdir, "%020d-apply-%s.json" % (time.time_ns(), job["id"][:8]))
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(job, fh, indent=1)
    os.replace(path + ".tmp", path)
    return path
