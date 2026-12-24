"""Find DAZ Studio, Blender and the Diffeomorphic DAZ Importer, and check their setup.

Used by the compatibility panel ("is Diffeomorphic installed and configured?") and to
stamp verification results with program versions, so results are rechecked after
DAZ Studio, Diffeomorphic or Blender is updated.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys

from . import config, dazmeta
from .render import find_blender


# ------------------------------------------------------------------ DAZ Studio
def _daz_rank(exe: str):
    """Sort key: the DAZ Studio version in the folder name (DAZStudio6 before DAZStudio4),
    release builds before beta / public builds."""
    name = os.path.basename(os.path.dirname(exe)).lower()
    m = re.search(r"(\d+)", name)
    return (int(m.group(1)) if m else 0, 0 if ("beta" in name or "public" in name) else 1)


def find_daz(configured: str = "") -> str | None:
    if configured and os.path.isfile(configured):
        return configured
    cands = []
    if sys.platform.startswith("win"):
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    daz = winreg.OpenKey(hive, r"SOFTWARE\DAZ")
                except OSError:
                    continue
                i = 0
                while True:                      # Studio4, Studio6, "Studio4 Public Build", ...
                    try:
                        sub = winreg.EnumKey(daz, i)
                    except OSError:
                        break
                    i += 1
                    if not sub.lower().startswith("studio"):
                        continue
                    try:
                        path, _t = winreg.QueryValueEx(winreg.OpenKey(daz, sub), "InstallPath")
                        cands.append(os.path.join(path, "DAZStudio.exe"))
                    except OSError:
                        pass
        except ImportError:
            pass
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),):
            cands += glob.glob(os.path.join(base, "DAZ 3D", "DAZStudio*", "DAZStudio.exe"))
        cands = sorted(dict.fromkeys(cands), key=_daz_rank, reverse=True)   # newest first
    elif sys.platform == "darwin":
        cands += glob.glob("/Applications/DAZ 3D/DAZStudio4*/DAZStudio.app/Contents/MacOS/DAZStudio")
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def file_version(path: str) -> str:
    """Windows file version ('4.22.0.16') of an .exe; else size+date as a fingerprint."""
    if not path or not os.path.isfile(path):
        return ""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes
            ver = ctypes.WinDLL("version")
            size = ver.GetFileVersionInfoSizeW(path, None)
            if size:
                buf = ctypes.create_string_buffer(size)
                if ver.GetFileVersionInfoW(path, 0, size, buf):
                    p = ctypes.c_void_p()
                    n = wintypes.UINT()
                    if ver.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(n)):
                        class VS(ctypes.Structure):
                            _fields_ = [("sig", wintypes.DWORD), ("sv", wintypes.DWORD), ("ms", wintypes.DWORD),
                                        ("ls", wintypes.DWORD)]
                        v = ctypes.cast(p, ctypes.POINTER(VS)).contents
                        return "%d.%d.%d.%d" % (v.ms >> 16, v.ms & 0xFFFF, v.ls >> 16, v.ls & 0xFFFF)
        except Exception:
            pass
    st = os.stat(path)
    return "%d-%d" % (st.st_size, int(st.st_mtime))


# ------------------------------------------------------------------ Blender
def blender_config_dirs() -> list[str]:
    """Per-version Blender user folders (…/Blender Foundation/Blender/4.2)."""
    if sys.platform.startswith("win"):
        base = os.path.join(os.environ.get("APPDATA", os.path.expanduser(r"~\AppData\Roaming")),
                            "Blender Foundation", "Blender")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/Blender")
    else:
        base = os.path.expanduser("~/.config/blender")
    out = [d for d in glob.glob(os.path.join(base, "*")) if os.path.isdir(d) and re.match(r"^\d+\.\d+", os.path.basename(d))]
    return sorted(out, key=lambda d: [int(x) for x in re.findall(r"\d+", os.path.basename(d))[:2]], reverse=True)


def blender_version_of(exe: str) -> str:
    """Version from the Blender install folder ('Blender 4.2' -> '4.2'); exe fingerprint otherwise."""
    if not exe:
        return ""
    d = os.path.dirname(exe)
    for name in os.listdir(d) if os.path.isdir(d) else []:
        if re.match(r"^\d+\.\d+$", name) and os.path.isdir(os.path.join(d, name)):
            return name
    m = re.search(r"Blender\s*(\d+\.\d+)", exe)
    return m.group(1) if m else file_version(exe)


def _manifest_version(folder: str) -> str:
    try:
        with open(os.path.join(folder, "blender_manifest.toml"), encoding="utf-8") as fh:
            m = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.M)
            if m:
                return m.group(1)
    except OSError:
        pass
    try:
        with open(os.path.join(folder, "__init__.py"), encoding="utf-8", errors="ignore") as fh:
            m = re.search(r'"version"\s*:\s*\(([^)]*)\)', fh.read(20000))
            if m:
                return ".".join(x.strip() for x in m.group(1).split(",") if x.strip())
    except OSError:
        pass
    return ""


def find_addon(config_dir: str, module: str) -> tuple[str, str, str]:
    """(folder, version, module name Blender knows it by) of an add-on or extension."""
    for p in glob.glob(os.path.join(config_dir, "extensions", "*", module)):
        if os.path.isdir(p):
            repo = os.path.basename(os.path.dirname(p))
            return p, _manifest_version(p), "bl_ext.%s.%s" % (repo, module)
    p = os.path.join(config_dir, "scripts", "addons", module)
    if os.path.isdir(p):
        return p, _manifest_version(p), module
    return "", "", ""


def addon_enabled(config_dir: str, module_name: str) -> bool | None:
    """Blender stores enabled add-on module names inside userpref.blend; a name that
    isn't in there is not enabled. None when there are no saved preferences."""
    pref = os.path.join(config_dir, "config", "userpref.blend")
    try:
        with open(pref, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if data[:2] == b"\x1f\x8b":
        import gzip
        try:
            data = gzip.decompress(data)
        except OSError:
            return None
    elif data[:4] == b"\x28\xb5\x2f\xfd":          # zstd-compressed .blend (Blender 3+)
        try:
            import zstandard
            data = zstandard.ZstdDecompressor().decompressobj().decompress(data)
        except Exception:
            return None
    return module_name.encode() + b"\0" in data


# ------------------------------------------------------------------ Diffeomorphic settings
def diffeo_settings_path() -> str:
    if sys.platform.startswith("win"):
        return os.path.join(os.path.expanduser("~"), "Documents", "DAZ Importer", "import_daz_settings.json")
    return os.path.join(os.path.expanduser("~"), "DAZ Importer", "import_daz_settings.json")


def read_diffeo_settings(path: str | None = None) -> dict | None:
    try:
        with open(path or diffeo_settings_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data.get("daz-settings") if isinstance(data, dict) else None


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath((p or "").replace("/", os.sep))).rstrip("\\/")


def add_dirs_to_diffeo(dirs, path: str | None = None) -> list[str]:
    """Add DAZ content folders to Diffeomorphic's content list (backing the file up first).
    Returns the folders that were added. Diffeomorphic reads it when Blender starts."""
    path = path or diffeo_settings_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {"daz-settings": {}}
    s = data.setdefault("daz-settings", {})
    have = s.get("contentDirs") or []
    have_n = {_norm(x) for x in have}
    added = [d for d in dirs if _norm(d) not in have_n]
    if not added:
        return []
    if os.path.exists(path):
        shutil.copyfile(path, path + ".assetloom-backup")
    s["contentDirs"] = list(have) + [d.replace("\\", "/") for d in added]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)
    return added


# ------------------------------------------------------------------ the whole picture
def detect(settings: dict | None = None, daz_roots=()) -> dict:
    """Everything the bridge needs to know, with plain-language problems and fixes."""
    s = settings or config.load()
    info: dict = {"issues": [], "ok": []}
    daz = find_daz(s.get("daz_exe", ""))
    info["daz_exe"] = daz or ""
    info["daz_version"] = file_version(daz) if daz else ""
    if daz:
        info["ok"].append("DAZ Studio %s found." % info["daz_version"])
    else:
        info["issues"].append("DAZ Studio not found. Set its DAZStudio.exe in Settings to let AssetLoom "
                              "check items inside DAZ Studio.")
    blender = find_blender(s.get("blender_exe", ""))
    info["blender_exe"] = blender or ""
    info["blender_version"] = blender_version_of(blender) if blender else ""
    if blender:
        info["ok"].append("Blender %s found." % info["blender_version"])
    else:
        info["issues"].append("Blender not found. Set blender.exe in Settings.")
    cfgs = blender_config_dirs()
    # prefer the config folder of the Blender version that was found
    if info["blender_version"]:
        cfgs.sort(key=lambda d: 0 if os.path.basename(d) == info["blender_version"] else 1)
    info["diffeo_dir"] = info["diffeo_version"] = info["diffeo_module"] = ""
    info["bridge_addon"] = ""
    for c in cfgs:
        folder, ver, mod = find_addon(c, "import_daz")
        if folder and not info["diffeo_dir"]:
            info.update(diffeo_dir=folder, diffeo_version=ver, diffeo_module=mod, blender_config=c)
            info["diffeo_enabled"] = addon_enabled(c, mod)
        bfolder, bver, bmod = find_addon(c, "assetloom_bridge")
        if bfolder and not info["bridge_addon"]:
            info["bridge_addon"] = bfolder
            info["bridge_version"] = bver
            info["bridge_enabled"] = addon_enabled(c, bmod)
    if info["diffeo_dir"]:
        info["ok"].append("Diffeomorphic DAZ Importer %s installed (Blender %s)." % (
            info["diffeo_version"] or "?", os.path.basename(info.get("blender_config", ""))))
        if info.get("diffeo_enabled") is False:
            info["issues"].append("Diffeomorphic is installed but not enabled: Blender > Edit > Preferences > "
                                  "Add-ons, tick 'DAZ Importer', then save preferences.")
        exp = os.path.join(info["diffeo_dir"], "to_daz_studio", "Scripts", "Diffeomorphic", "export_to_blender.dsa")
        info["diffeo_export_script"] = exp if os.path.isfile(exp) else ""
        major = re.match(r"(\d+)", info["diffeo_version"] or "")
        if major and int(major.group(1)) < 4:
            info["issues"].append("Diffeomorphic %s is old; version 4 or newer is needed for scripted import." %
                                  info["diffeo_version"])
    else:
        info["issues"].append("Diffeomorphic DAZ Importer is not installed in Blender. Get it from "
                              "github.com/Diffeomorphic/import_daz (Blender 4.2+: install as extension).")
    if not info["bridge_addon"]:
        info["issues"].append("The AssetLoom Blender add-on isn't installed (Tools > Blender > Install Blender add-on).")
    elif _older(info.get("bridge_version", ""), "0.4.0"):
        info["issues"].append("The AssetLoom Blender add-on is version %s; reinstall it (Tools > Blender > Install Blender "
                              "add-on) to apply and check DAZ items in Blender." % (info.get("bridge_version") or "?"))
    elif info.get("bridge_enabled") is False:
        info["issues"].append("The AssetLoom Blender add-on is installed but not enabled in Blender's preferences.")
    ds = read_diffeo_settings()
    info["diffeo_settings"] = diffeo_settings_path() if ds is not None else ""
    if info["diffeo_dir"]:
        if ds is None:
            info["issues"].append("Diffeomorphic has no saved settings yet, so it uses its default DAZ folders. "
                                  "Use 'Add my DAZ libraries to Diffeomorphic' below.")
            info["diffeo_missing_dirs"] = list(daz_roots)
        else:
            have = {_norm(x) for x in (ds.get("contentDirs") or [])}
            missing = [r for r in daz_roots if _norm(r) not in have]
            info["diffeo_missing_dirs"] = missing
            if missing:
                info["issues"].append("Diffeomorphic doesn't know %d of your DAZ libraries (%s), so imports "
                                      "can't find their files." % (len(missing), ", ".join(missing[:2])))
            else:
                info["ok"].append("Diffeomorphic knows all your DAZ libraries.")
    info["daz_dirs_registered"] = dazmeta.registry_content_dirs()
    return info


def _older(v: str, than: str) -> bool:
    def parts(x):
        return [int(p) for p in re.findall(r"\d+", x or "")[:3]] or [0]
    return parts(v) < parts(than)


def env_stamp(info: dict) -> str:
    """Changes when DAZ Studio, Diffeomorphic or Blender is updated."""
    return "daz=%s|diffeo=%s|blender=%s" % (info.get("daz_version", ""), info.get("diffeo_version", ""),
                                            info.get("blender_version", ""))
