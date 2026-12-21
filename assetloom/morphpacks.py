"""Morph packs: park the ones you are not using, and bring them back when needed.

DAZ Studio reads every morph installed for a figure each time that figure loads, so a
figure with thousands of morph files loads slowly. Parking a pack moves its folder out of
the content library into a vault folder; restoring moves it back. Nothing is ever deleted.

The vault has the same layout and journal as TDM's Smart Morph Loader, so both tools see
the same parked packs:

    <vault>/<Figure>/Library_001/data/DAZ 3D/Genesis 9/Base/Morphs/<vendor>/<product>/...
    <vault>/Transactions/txn-<id>.smlj
"""
from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field

VAULT_NAME = "SmartMorphLoader_Disabled"
PROTECTED_VENDORS = {"daz 3d"}          # a figure's own base morphs: never parked


@dataclass
class Pack:
    library: str            # content library root
    rel: str                # data/DAZ 3D/Genesis 9/Base/Morphs/<vendor>/<product>, with /
    figure: str             # "Genesis 9 Base"
    vendor: str
    product: str
    parked: bool = False
    files: int = -1         # -1: not counted yet
    size: int = -1
    paths: list = field(default_factory=list, repr=False)

    @property
    def key(self) -> str:
        return self.rel.lower()

    @property
    def protected(self) -> bool:
        return self.vendor.lower() in PROTECTED_VENDORS

    @property
    def product_id(self) -> str:
        # as Smart Morph Loader names it: "01_DazWraps" / "Demon's Souls Remake" ->
        # folder-01-dazwraps-demon-s-souls-remake
        return "folder-%s-%s" % (_slug(self.vendor), _slug(self.product))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def figure_tag(rel: str) -> str:
    """'data/DAZ 3D/Genesis 9/Base/Morphs/..' -> 'Genesis9' (the vault's top folder)."""
    parts = rel.split("/")
    return parts[2].replace(" ", "") if len(parts) > 2 else "Other"


def default_vault(library: str) -> str:
    """The vault sits beside the library, so parking is a quick move on the same drive."""
    return os.path.join(os.path.dirname(os.path.normpath(library)), VAULT_NAME)


def vault_root(vault: str, rel: str) -> str:
    return os.path.join(vault, figure_tag(rel), "Library_001")


def _dirs(path: str) -> list[str]:
    try:
        return sorted((e.name for e in os.scandir(path) if e.is_dir()), key=str.lower)
    except OSError:
        return []


def _morph_roots(base: str):
    """(figure label, rel of its Morphs folder) under one data root (a library or a vault root)."""
    top = os.path.join(base, "data", "DAZ 3D")
    real = {n.lower(): n for n in _dirs(os.path.join(base, "data"))}.get("daz 3d")
    if real is None:
        return
    top = os.path.join(base, "data", real)
    for gen in _dirs(top):
        if not gen.lower().startswith("genesis"):
            continue
        for sub in _dirs(os.path.join(top, gen)):
            morphs = {n.lower(): n for n in _dirs(os.path.join(top, gen, sub))}.get("morphs")
            if morphs:
                yield "%s %s" % (gen, sub), "/".join(("data", real, gen, sub, morphs))


def _packs_in(base: str, library: str, parked: bool) -> list[Pack]:
    out = []
    for figure, mrel in _morph_roots(base):
        mdir = os.path.join(base, *mrel.split("/"))
        for vendor in _dirs(mdir):
            for product in _dirs(os.path.join(mdir, vendor)):
                out.append(Pack(library, "%s/%s/%s" % (mrel, vendor, product), figure,
                                vendor, product, parked))
    return out


def vault_bases(vault: str) -> list[str]:
    """Every <vault>/<Figure>/Library_NNN folder."""
    out = []
    for fig in _dirs(vault):
        if fig.lower() in ("transactions",):
            continue
        for lib in _dirs(os.path.join(vault, fig)):
            if lib.lower().startswith("library_"):
                out.append(os.path.join(vault, fig, lib))
    return out


def _has_files(path: str) -> bool:
    for _d, _s, names in os.walk(path):
        if names:
            return True
    return False


def list_packs(library: str, vault: str) -> list[Pack]:
    """Every morph pack of the library: installed ones and parked ones. A pack that is in
    both places (half moved) shows as installed. Empty leftover folders are ignored."""
    packs: dict[str, Pack] = {}
    for base in vault_bases(vault):
        for p in _packs_in(base, library, True):
            if _has_files(os.path.join(base, *p.rel.split("/"))):
                packs[p.key] = p
    for p in _packs_in(library, library, False):
        if p.key in packs and not _has_files(os.path.join(library, *p.rel.split("/"))):
            continue
        packs[p.key] = p
    return sorted(packs.values(), key=lambda p: (p.figure.lower(), p.vendor.lower(), p.product.lower()))


def measure(pack: Pack, vault: str) -> Pack:
    """Count the pack's files and their size."""
    n = size = 0
    for d, _s, names in os.walk(where(pack, vault)):
        for name in names:
            n += 1
            try:
                size += os.path.getsize(os.path.join(d, name))
            except OSError:
                pass
    pack.files, pack.size = n, size
    return pack


def where(pack: Pack, vault: str) -> str:
    """The folder the pack is in right now."""
    base = _vault_base_of(pack, vault) if pack.parked else pack.library
    return os.path.join(base, *pack.rel.split("/"))


def _vault_base_of(pack: Pack, vault: str) -> str:
    for base in vault_bases(vault):
        if os.path.isdir(os.path.join(base, *pack.rel.split("/"))):
            return base
    return vault_root(vault, pack.rel)


# ---------------------------------------------------------------- moving
class MoveError(Exception):
    pass


def _move_file(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        raise MoveError("already there: %s" % dst)
    try:
        os.rename(src, dst)
    except OSError:
        # another drive: copy, check, then remove the original
        shutil.copy2(src, dst)
        if os.path.getsize(dst) != os.path.getsize(src):
            os.remove(dst)
            raise MoveError("copy of %s is not complete" % src)
        os.remove(src)


def _prune(path: str, stop: str) -> None:
    """Remove folders that are now empty, from ``path`` up to (not including) ``stop``."""
    for d, _s, _f in os.walk(path, topdown=False):
        try:
            os.rmdir(d)
        except OSError:
            pass
    cur = os.path.dirname(path)
    while os.path.normcase(cur) != os.path.normcase(stop) and len(cur) > len(stop):
        try:
            os.rmdir(cur)
        except OSError:
            break
        cur = os.path.dirname(cur)


def _journal(vault: str, operation: str, pack: Pack, steps, status: str, error: str = "") -> str:
    tdir = os.path.join(vault, "Transactions")
    os.makedirs(tdir, exist_ok=True)
    tid = "txn-%d" % time.time_ns()
    lines = ["SMLJ1", "id=" + tid, "operation=" + operation, "product=" + pack.product_id,
             "status=" + status, "error=" + error.replace("\n", " "), "tool=AssetLoom"]
    lines += ["step=%s\t%s\t%s\t1" % (s, d, "COMPLETE" if done else "PENDING") for s, d, done in steps]
    path = os.path.join(tdir, tid + ".smlj")
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    return path


def _move_pack(pack: Pack, src_dir: str, dst_dir: str, vault: str, operation: str) -> int:
    if not os.path.isdir(src_dir):
        raise MoveError("not found: %s" % src_dir)
    steps = []
    for d, _s, names in os.walk(src_dir):
        for name in names:
            s = os.path.join(d, name)
            steps.append([s, os.path.join(dst_dir, os.path.relpath(s, src_dir)), False])
    try:
        for st in steps:
            _move_file(st[0], st[1])
            st[2] = True
    except Exception as e:
        for s, d, done in reversed(steps):      # put back what was moved
            if done:
                try:
                    _move_file(d, s)
                except Exception:
                    pass
        _journal(vault, operation, pack, steps, "ROLLED_BACK", str(e))
        raise MoveError("%s. Nothing was changed." % e)
    _journal(vault, operation, pack, steps, "COMMITTED")
    return len(steps)


def park(pack: Pack, vault: str) -> int:
    """Move an installed pack into the vault. Returns how many files moved."""
    if pack.protected:
        raise MoveError("%s holds the figure's own morphs and stays installed." % pack.vendor)
    src = os.path.join(pack.library, *pack.rel.split("/"))
    dst = os.path.join(vault_root(vault, pack.rel), *pack.rel.split("/"))
    n = _move_pack(pack, src, dst, vault, "DISABLE_PRODUCT")
    _prune(src, os.path.join(pack.library, *pack.rel.split("/")[:-2]))
    pack.parked = True
    return n


def restore(pack: Pack, vault: str) -> int:
    """Move a parked pack back into the library."""
    src = os.path.join(_vault_base_of(pack, vault), *pack.rel.split("/"))
    dst = os.path.join(pack.library, *pack.rel.split("/"))
    n = _move_pack(pack, src, dst, vault, "ENABLE_PRODUCT")
    _prune(src, vault)
    pack.parked = False
    return n


# ---------------------------------------------------------------- what an item needs
class Parked:
    """Answers 'is this file in a parked pack?' for the missing-files check and Send to DAZ."""

    def __init__(self, vaults):
        """``vaults``: (library, vault folder) pairs."""
        self.vaults = [(lib, v) for lib, v in vaults if v and os.path.isdir(v)]
        self._bases = [(lib, v, b) for lib, v in self.vaults for b in vault_bases(v)]

    def __bool__(self):
        return bool(self._bases)

    def find(self, rel: str):
        """The parked Pack holding ``rel`` (a library path with /), or None."""
        parts = rel.split("/")
        for lib, _v, base in self._bases:
            if os.path.isfile(os.path.join(base, *parts)):
                low = [p.lower() for p in parts]
                if "morphs" in low and len(parts) > low.index("morphs") + 2:
                    i = low.index("morphs")
                    return Pack(lib, "/".join(parts[:i + 3]), " ".join(parts[2:i]),
                                parts[i + 1], parts[i + 2], True)
                return Pack(lib, "/".join(parts[:-1]), "", "", parts[-2] if len(parts) > 1 else "", True)
        return None

    def vault_for(self, pack: Pack) -> str:
        for lib, v in self.vaults:
            if os.path.normcase(lib) == os.path.normcase(pack.library):
                return v
        return self.vaults[0][1] if self.vaults else ""


def parked_for(refs, parked: Parked) -> list[Pack]:
    """The parked packs that hold any of these files, one entry per pack."""
    out: dict[str, Pack] = {}
    if not parked:
        return []
    for rel in refs:
        p = parked.find(rel)
        if p is not None:
            out.setdefault(p.key, p)
    return list(out.values())


def vaults_for(libraries, settings=None) -> list[tuple[str, str]]:
    """(library, vault) for each content library. Settings key ``morph_vaults`` maps a
    library to another vault folder."""
    custom = {os.path.normcase(k): v for k, v in ((settings or {}).get("morph_vaults") or {}).items()}
    return [(lib, custom.get(os.path.normcase(lib)) or default_vault(lib)) for lib in libraries]


def find_manager(settings=None, libraries=()) -> str:
    """Smart Morph Loader's own manager program, when it is installed. Its launcher script
    in the library's Scripts folder names where the program is."""
    cands = [(settings or {}).get("sml_manager", "")]
    for lib in libraries:
        try:
            text = open(os.path.join(lib, "Scripts", "Smart Morph Loader", "Open Smart Morph Loader.dsa"),
                        encoding="utf-8", errors="replace").read()
            cands += [m.replace("\\\\", "\\") for m in re.findall(r'"([A-Za-z]:[^"]*sml_manager\.exe)"', text)]
        except OSError:
            pass
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    for ver in ("DAZStudio6", "DAZStudio4"):
        cands.append(os.path.join(pf, "DAZ 3D", ver, "plugins", "sml_manager.exe"))
    return next((c for c in cands if c and os.path.isfile(c)), "")
