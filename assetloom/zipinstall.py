"""Install downloaded zip files into a DAZ content library, and take them out again.

Stores pack DAZ products in different ways: DAZ's own zips hold everything under ``Content/``,
others start with ``data`` and ``Runtime``, or hide those two folders deep, or put several zips
in one. ``read_zip`` finds the part that belongs in the library. Nothing outside the chosen
library is ever written, an existing file is never lost (a replaced one is kept for undo), and
every install leaves a record so it can be undone."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from types import SimpleNamespace

from . import classify, config, mend, unpack

# folders that stand at the top of a content library
TOPS = {"data", "runtime", "people", "props", "environments", "light presets", "shader presets", "scripts",
        "render presets", "render settings", "camera presets", "cameras", "lights", "animals", "figures",
        "vehicles", "scenes", "scene builder", "scene subsets", "presets", "aniblocks", "general", "materials",
        "poses", "characters", "architecture", "wardrobe"}
SURE = {"data", "runtime", "people"}
DAZ_EXT = {".duf", ".dsf", ".dsa", ".dse", ".dsb", ".dsx", ".daz"} | set(classify.POSER_EXTS)
OTHER_EXT = set(classify.MODEL_EXTS) | set(classify.IMAGE_EXTS) | set(classify.HDRI_EXTS)
ARCHIVES = (".zip", ".rar", ".7z")
_UNFINISHED = (".fdmdownload", ".crdownload", ".part", ".partial", ".download", ".opdownload", ".!ut")
_SCRIPTS = {".dsa", ".dse", ".dsb"}
# what a "Runtime" folder of content holds; DAZ Studio only looks for it at the top of the library
_RUNTIME = {"textures", "geometries", "libraries", "support", "morphs", "python", "reflection maps", "weightmaps", "ui"}
# programs have no place in a content library
_REFUSED = (".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".lnk", ".dll", ".reg", ".hta", ".jar")
_BAD_PART = re.compile(r'[<>:"|?*\x00-\x1f]|[. ]$')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.I)
_JUNK = re.compile(r"(^|/)(__macosx|\.ds_store|thumbs\.db|desktop\.ini)(/|$)", re.I)

NEW, INSTALLED, PARTLY, CHANGED = "new", "installed", "partly", "changed"


@dataclass
class Entry:
    arc: str            # name inside the zip
    rel: str            # path inside the library
    size: int
    crc: int
    inner: str = ""     # the zip inside the zip it is in; one in that again after a line break


@dataclass
class Package:
    path: str
    name: str = ""
    kind: str = "daz"                     # daz | other | bad | packed (rar or 7z, not looked into yet)
    temp: str = ""                        # folder with the unpacked rar or 7z, see forget()
    source: str = ""                      # the zip to read from when it is not ``path``
    problem: str = ""
    entries: list = field(default_factory=list)
    skipped: list = field(default_factory=list)      # read-me files, promo pictures
    broken: list = field(default_factory=list)       # (archive inside it, why it can't be installed)
    damaged: list = field(default_factory=list)      # single files that are broken in the download
    mended: list = field(default_factory=list)       # files that were broken in it and could be repaired
    packed_in: bool = False               # holds a .rar or .7z, so it must be unpacked first
    parts: list = field(default_factory=list)        # names of the products packed inside it
    status: str = NEW
    found_in: str = ""                    # the library it is already in
    have: int = 0
    differ: int = 0
    stays: str = ""                       # why the download was not removed after installing
    removed: bool = False                 # the download went to the Recycle Bin
    copied: str = ""                      # the folder it was copied to before that
    failed: str = ""                      # why the last try to install it did not work

    @property
    def size(self) -> int:
        return sum(e.size for e in self.entries)


class InstallError(Exception):
    pass


def reason(exc: BaseException) -> str:
    """Why something could not be installed, in words that say what to do."""
    if isinstance(exc, InstallError):
        return str(exc)
    if isinstance(exc, (zipfile.BadZipFile, zlib.error, EOFError)):
        return "The download is damaged or not complete. Download it again. (%s)" % exc
    if isinstance(exc, OSError):
        where = os.path.basename(str(exc.filename or "").replace(".assetloom-part", ""))
        if _full(exc):
            return "The drive is full. Make room and try again."
        if isinstance(exc, PermissionError):
            return "Windows did not allow writing %s. Close DAZ Studio or whatever has it open, and try again." % (
                where or "a file")
        if isinstance(exc, FileNotFoundError):
            return "A file or folder was not found: %s. Was the download moved, or is the drive disconnected?" % (
                where or exc)
    return "Could not install it: %s" % (exc or type(exc).__name__)


class Cancelled(InstallError):
    pass


def safe_rel(rel: str) -> str:
    """The path when it stays inside the folder it is unpacked to and Windows can store it, else ''."""
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[a-zA-Z]:", rel):
        return ""
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or _BAD_PART.search(p) or _RESERVED.match(p) for p in parts):
        return ""
    return "/".join(parts)


def pretty_name(path: str) -> str:
    """'IM00012345-01_WinterCoat.zip' -> 'Winter Coat'."""
    stem = os.path.splitext(os.path.basename(path))[0]
    stem = re.sub(r"\.part\d+$", "", stem, flags=re.I)
    stem = re.sub(r"^IM\d{6,}-\d+[_\-]", "", stem)
    stem = re.sub(r"\s*\(\d+\)$", "", stem)
    stem = stem.replace("_", " ")
    stem = re.sub(r"(?<=[a-z])for(?=[A-Z])", " for ", stem)              # NeonCoatforGenesis9
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=Genesis)(?=\d)", " ", stem)
    stem = re.sub(r"\bd Force\b", "dForce", stem)
    return re.sub(r"\s+", " ", stem).strip() or os.path.basename(path)


def _dsx_name(z: zipfile.ZipFile, names) -> str:
    """The product's real name from its own product file, when the zip has one. '' for a bundle
    of several products: none of their names is the name of the whole."""
    import html
    found: list[str] = []
    for n in names:
        low = n.lower()
        if low.endswith("supplement.dsx") or (low.endswith(".dsx") and "runtime/support/" in low):
            try:
                if z.getinfo(n).file_size > 20_000_000:
                    continue
                m = re.search(rb'<ProductName\s+VALUE="([^"]+)"', z.read(n))
            except (OSError, RuntimeError, zipfile.BadZipFile, zlib.error, NotImplementedError):
                continue
            if m:
                name = html.unescape(m.group(1).decode("utf-8", "ignore")).strip()
                if name and name not in found:
                    found.append(name)
                if len(found) > 1:
                    return ""
    return found[0] if found else ""


def _library_prefixes(names: list[str]) -> list[str]:
    """The folders inside the zip that match a content library ('' = the zip itself), best first."""
    votes: dict[str, set] = {}
    for n in names:
        parts = n.split("/")
        low = [p.lower() for p in parts[:-1]]
        # "Poses/People/Genesis 9/...": the pack's own folder is called Poses, People is the real top
        i = next((i for i, p in enumerate(low) if p in SURE),
                 next((i for i, p in enumerate(low) if p in TOPS), None))
        if i is not None:
            votes.setdefault("/".join(parts[:i]), set()).add(low[i])
    good = [(p, t) for p, t in votes.items()
            if t & SURE or any(os.path.splitext(n)[1].lower() in DAZ_EXT for n in names
                               if n.startswith(p + "/" if p else ""))]
    return [p for p, _t in sorted(good, key=lambda pt: (-len(pt[1] & SURE), -len(pt[1]), pt[0].count("/"), pt[0]))]


# "Coat_Templ_266.zip", "CoatTemplates", "Coat UVMaps", "Coat_tmpl": pictures to paint new textures on. Not "Temple".
_TEMPLATE = re.compile(r"(?<!con)templates?(?![a-z])|(?<![a-z])(templs?|templets?|temps?plates?|tmpls?|tmplts?|tplt?s?)(?![a-z])"
                       r"|(?<![a-z])uv[ _-]?(maps?|templates?|layouts?)(?![a-z])")
TEMPLATES = "Templates"                  # their folder in the library


def is_template(name: str) -> bool:
    return bool(_TEMPLATE.search(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower()))


def _stem(path: str) -> str:
    """A download's own name as a folder name."""
    stem = os.path.basename(path.replace("\\", "/"))
    if stem.lower().endswith(ARCHIVES):
        stem = os.path.splitext(stem)[0]
    return re.sub(r'[<>:"/\\|?*]', "_", re.sub(r"\s*\(\d+\)$", "", stem)).strip(". ") or "Download"


def _template_files(infos, inner: str, home: str, pkg: Package) -> bool:
    """The files of a zip with templates go into a folder of their own below Templates, named like the zip."""
    found = False
    for i in infos:
        ok = safe_rel(i.filename)
        if not ok or ok.lower().endswith(_REFUSED + ARCHIVES):
            continue
        parts = ok.split("/")
        while len(parts) > 1 and (parts[0].lower() in ("templates", "content", "my library") or parts[0] == home):
            parts = parts[1:]
        pkg.entries.append(Entry(i.filename, "/".join([TEMPLATES, home, *parts]), i.file_size, i.CRC, inner))
        found = True
    return found


def _sort_files(infos, inner: str, pkg: Package) -> bool:
    """Fill ``pkg.entries`` from the files of one zip when it holds DAZ content."""
    by_name = {i.filename.replace("\\", "/"): i for i in infos}
    names = list(by_name)
    heads = []
    for prefix in _library_prefixes(names):
        head = prefix + "/" if prefix else ""
        heads.append((head, {n[len(head):].split("/")[0].lower() for n in names if n.startswith(head)
                             and "/" in n[len(head):] and os.path.splitext(n)[1].lower() in DAZ_EXT} | SURE))
    if not heads:
        return False
    first = heads[0]
    for n in names:
        rel = ""
        for head, daz_tops in heads:         # a download can hold a library folder for each part
            r = n[len(head):] if n.startswith(head) else ""
            top = r.split("/")[0].lower() if "/" in r else ""
            if top and (top in TOPS or ((head, daz_tops) == first and top in daz_tops)):
                rel = r
                break
        if not rel and n.lower().endswith(_PAPER):                  # templates beside the content
            *dirs, last = n.split("/")
            at, own = next((k for k, d in enumerate(dirs) if is_template(d)), None), _stem(_shown(inner) or pkg.name)
            if at is not None and dirs[at].lower().strip("_ ") not in ("templates", "template"):
                rel = "/".join([TEMPLATES, *dirs[at:], last])
            elif at is not None:             # with a folder for the product in it, or not
                rel = "/".join([TEMPLATES, *(dirs[at + 1:] or [own]), last])
            elif is_template(os.path.splitext(last)[0]):
                rel = "/".join([TEMPLATES, own, last])
        if not rel or n.lower().endswith(_REFUSED):
            pkg.skipped.append(n)
            continue
        ok = safe_rel(rel)
        if not ok:
            raise InstallError("It contains a file name that is not allowed: %s" % n[:120])
        parts = ok.split("/")
        if parts[0].lower() not in SURE:     # packed wrongly by its maker: Props/Runtime/Textures/...
            deep = next((k for k in range(1, len(parts) - 2)
                         if parts[k].lower() == "runtime" and parts[k + 1].lower() in _RUNTIME), 0)
            ok = "/".join(parts[deep:])
        i = by_name[n]
        pkg.entries.append(Entry(i.filename, ok, i.file_size, i.CRC, inner))
    return bool(pkg.entries)


_PAPER = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".psd", ".bmp", ".gif", ".pdf", ".txt", ".rtf", ".html", ".htm", ".doc",
          ".docx", ".url")
_EXTRA = re.compile(r"template|guide|promo|read.?me|manual|tutorial|documentation|\buv", re.I)
MAX_DAMAGED = 10       # with more than one in ten files broken, a product is not worth installing
DEPTH = 5              # how many archives deep products are looked for
_PACKED = (".rar", ".7z")


def _shown(inner: str) -> str:
    """'Bundle.zip > Coat.rar' for a person."""
    return " > ".join(re.sub(r"(?i)(\.(rar|7z))\.zip$", r"\1", os.path.basename(n.replace("\\", "/")))
                      for n in inner.split("\n"))


def _holds_packed(z: zipfile.ZipFile, depth: int = 1) -> bool:
    """Is there a .rar or .7z in this zip, or in a zip inside it?"""
    names = [n for n in z.namelist() if not n.endswith("/") and not _JUNK.search(n)]
    if any(n.lower().endswith(_PACKED) for n in names):
        return True
    if depth < DEPTH:
        for n in names:
            if n.lower().endswith(".zip"):
                try:
                    with _open_inner(z, n) as sub:
                        if _holds_packed(sub, depth + 1):
                            return True
                except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError):
                    continue
    return False


def _unpack_all(path: str, dest: str, lost: list, mended: list) -> str:
    """Unpack a .rar or .7z. A broken file in it is left out and added to ``lost``; a broken archive stays, since
    most of what is in it can be fine. One wrong byte in a zip in it is put right."""
    bad: list[str] = []
    err = unpack.unpack(path, dest, bad)
    if err or not bad:
        return err
    total = sum(len(f) for _b, _d, f in os.walk(dest))
    if len(bad) > 1 and len(bad) * MAX_DAMAGED > total:
        return "The download is damaged: %d of its %d files are broken. Download it again." % (len(bad), total)
    sums = unpack.checksums(path) if any(n.lower().endswith(".zip") for n in bad) else {}
    for name in bad:
        p = os.path.join(dest, *re.split(r"[\\/]", name))
        if name.lower().endswith(".zip"):
            right = sums.get(name.replace("\\", "/"))
            fixed = mend.mend(p, right) if right is not None and os.path.isfile(p) else ""
            if fixed:
                mended.append(fixed)
        elif not name.lower().endswith(ARCHIVES):
            if os.path.isfile(p):
                os.remove(p)
            lost.append(name.replace("\\", "/"))
    return ""


def _repack(folder: str, out: str, broken: dict, lost: list, mended: list, depth: int = 1,
            where: str = "") -> None:
    """The files of a folder as one plain zip; archives in it become zips inside that zip. What can't be
    unpacked goes to ``broken``: {place: why}, and does not stop the rest."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for base, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
            for f in files:
                p = os.path.join(base, f)
                if os.path.islink(p):
                    continue
                rel, low = os.path.relpath(p, folder), f.lower()
                chain = where + rel.replace("\\", "/")
                todo, plain = low.endswith(_PACKED), None
                if low.endswith(".zip"):
                    try:
                        with zipfile.ZipFile(p) as plain:
                            todo = _holds_packed(plain, depth)
                    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError):
                        pass                 # read_zip tells what is wrong with it
                if todo and depth < DEPTH:
                    sub, packed = p + "-files", p + "-files.zip"
                    os.makedirs(sub)
                    err = ""
                    if plain is not None:
                        try:
                            with zipfile.ZipFile(p) as plain:
                                plain.extractall(sub)
                        except (RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError) as exc:
                            err = reason(exc)
                    else:
                        err = _unpack_all(p, sub, lost, mended)
                    if err:
                        broken[chain] = err
                    else:
                        name = rel if plain is not None else rel + ".zip"
                        _repack(sub, packed, broken, lost, mended, depth + 1, where + name.replace("\\", "/") + "\n")
                        z.write(packed, name)
                        os.remove(packed)
                    shutil.rmtree(sub, ignore_errors=True)
                elif todo:
                    broken[chain] = "It is packed more than %d archives deep" % DEPTH
                else:
                    z.write(p, rel)
                os.remove(p)                 # so it is on the drive only once


def _files_in(folder: str) -> list[tuple[str, int]]:
    """[(name below the folder, size)] of what a folder holds, without archives: those are downloads of their own."""
    out = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
        for f in files:
            p = os.path.join(base, f)
            rel = os.path.relpath(p, folder).replace("\\", "/")
            if not (f.lower().endswith(ARCHIVES) or os.path.islink(p) or _JUNK.search(rel)):
                out.append((rel, os.path.getsize(p)))
        if len(out) > MOST_FILES:
            raise InstallError("It holds more than %d files, too many for one product" % MOST_FILES)
    return out


def _read_folder(pkg: Package) -> Package:
    """A product that the user unpacked: its files are known, but like a .rar it is opened before it is installed."""
    try:
        if not _sort_files([SimpleNamespace(filename=n, file_size=size, CRC=0) for n, size in _files_in(pkg.path)], "", pkg):
            raise InstallError("No DAZ content in this folder")
        pkg.kind = "packed"
        pkg.entries = list({e.rel.lower(): e for e in pkg.entries}.values())
    except (InstallError, OSError) as exc:
        pkg.kind, pkg.problem, pkg.entries = "bad", reason(exc), []
    return pkg


def _open_folder(path: str) -> Package:
    """The folder is only read: its files go into one zip in a temporary place, and that is installed."""
    temp = ""
    try:
        files = _files_in(path)
        temp = unpack.temp_dir(path, sum(size for _n, size in files))
        source = os.path.join(temp, "content.zip")
        with zipfile.ZipFile(source, "w", zipfile.ZIP_STORED, strict_timestamps=False) as z:
            for name, _size in files:
                z.write(os.path.join(path, *name.split("/")), name)
        pkg = read_zip(source, name=pretty_name(path))
        pkg.path, pkg.source, pkg.temp = path, source, temp
    except (InstallError, OSError) as exc:
        pkg = Package(path, pretty_name(path), kind="bad", temp=temp, problem=reason(exc))
    if pkg.kind == "bad":
        forget(pkg)
    return pkg


def open_packed(path: str) -> Package:
    """Unpack a .rar or .7z (or a zip that holds one) to a temporary folder and read that.
    Call ``forget`` when it is installed or not wanted."""
    if os.path.isdir(path):
        return _open_folder(path)
    temp, lost, mended = "", [], []
    try:
        temp = unpack.temp_dir(path)
        files = os.path.join(temp, "files")
        os.makedirs(files)
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                z.extractall(files)
        else:
            err = missing_part(path) or _unpack_all(path, files, lost, mended)
            if err:
                raise InstallError(err)
        source, broken = os.path.join(temp, "content.zip"), {}
        _repack(files, source, broken, lost, mended)
        shutil.rmtree(files, ignore_errors=True)
        pkg = read_zip(source, name=pretty_name(path))
        pkg.path, pkg.source, pkg.temp = path, source, temp
        pkg.damaged, pkg.mended = lost, mended
        pkg.broken += [(_shown(k), why) for k, why in broken.items()]
        if pkg.kind == "bad" and broken:
            pkg.problem = "; ".join("%s: %s" % b for b in pkg.broken)
        elif pkg.kind == "packed":
            pkg.kind, pkg.problem = "bad", "No DAZ content, models or textures in it"
    except (InstallError, OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error) as exc:
        pkg = Package(path, pretty_name(path), kind="bad", temp=temp, problem=reason(exc))
    if pkg.kind == "bad":
        forget(pkg)
    return pkg


def peek(pkg: Package) -> Package:
    """Fill in what a .rar or .7z holds from its list of files, so that it can be compared with the library
    before it is unpacked. Products packed inside it stay unknown: ``entries`` is empty then."""
    if pkg.kind != "packed" or pkg.entries or pkg.path.lower().endswith(".zip"):
        return pkg
    files = [f for f in unpack.listing(pkg.path) or [] if not _JUNK.search(f[0])]
    if not files or any(n.lower().endswith(ARCHIVES) or size < 0 for n, size in files):
        return pkg
    seen = Package(pkg.path)
    try:
        _sort_files([SimpleNamespace(filename=n, file_size=size, CRC=0) for n, size in files], "", seen)
    except InstallError:
        return pkg
    pkg.entries = list({e.rel.lower(): e for e in seen.entries}.values())
    return pkg


def forget(pkg: Package) -> None:
    """Remove what was unpacked for this download."""
    if pkg.temp:
        shutil.rmtree(pkg.temp, ignore_errors=True)
        pkg.temp = pkg.source = ""
        if pkg.kind != "bad":
            pkg.kind, pkg.entries = "packed", []


def fills(pkg: Package, wanted: set) -> int:
    """How many of the missing files (library paths, lower case) this download holds."""
    return len({e.rel.lower() for e in pkg.entries} & wanted) if pkg.kind in ("daz", "packed") else 0


def _open_inner(z: zipfile.ZipFile, name: str):
    tmp = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    with z.open(name) as src:
        shutil.copyfileobj(src, tmp, 1024 * 1024)
    tmp.seek(0)
    return zipfile.ZipFile(tmp)


def _open_chain(z: zipfile.ZipFile, inner: str) -> zipfile.ZipFile:
    for name in inner.split("\n"):
        z = _open_inner(z, name)
    return z


def _look_inside(z: zipfile.ZipFile, name: str, pkg: Package, installed: bool, chain: str = "", depth: int = 1) -> bool:
    """Add the content of a zip in the download, and of the zips in that. ``installed``: the zip lies among the
    library files, so it goes into the library as it is and need not hold a product. False when nothing was found."""
    chain += name
    try:
        with _open_inner(z, name) as sub:
            infos = [s for s in sub.infolist() if not s.is_dir() and not _JUNK.search(s.filename)]
            if any(s.flag_bits & 1 for s in infos):
                raise InstallError("It is protected with a password")
            before = len(pkg.skipped)
            found = _sort_files(infos, chain, pkg)
            if found:
                pkg.parts.append(_dsx_name(sub, [s.filename for s in infos]) or pretty_name(_shown(name)))
            mine = {e.arc for e in pkg.entries if e.inner == chain}
            for s in infos:
                if s.filename.lower().endswith(_PACKED) and s.filename not in mine and not installed:
                    pkg.packed_in = True
                elif s.filename.lower().endswith(".zip"):
                    if depth < DEPTH:
                        found = _look_inside(sub, s.filename, pkg, s.filename in mine, chain + "\n", depth + 1) or found
                    elif s.filename not in mine:
                        pkg.broken.append((_shown(chain + "\n" + s.filename), "It is packed too deep"))
            if not found and not installed and is_template(os.path.basename(_shown(name))):
                found = _template_files(infos, chain, _stem(_shown(name)), pkg)
            if not found:                    # pictures, templates, a manual: named, so it is not lost unseen
                del pkg.skipped[before:]
                if not installed:            # texture templates and guides are no part of the library
                    only = all(s.filename.lower().endswith(_PAPER) for s in infos)
                    pkg.skipped.append(name + "/" if only and _EXTRA.search(_shown(name)) else name)
            return found
    except (InstallError, OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError) as exc:
        if not installed:
            pkg.broken.append((_shown(chain), reason(exc)))
        return False


def read_zip(path: str, name: str = "") -> Package:
    if path.lower().endswith(_UNFINISHED):
        try:
            since = " since " + time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(path)))
        except OSError:
            since = ""
        return Package(path, name or pretty_name(os.path.splitext(path)[0]), kind="bad",
                       problem="Not finished downloading%s. Start it again in your download program" % since)
    """What a downloaded file holds and where its files go. Never raises: a file that can't be
    used comes back with kind 'bad' and the reason in ``problem``."""
    pkg = Package(path, name or pretty_name(path))
    if os.path.isdir(path):
        return _read_folder(pkg)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".rar", ".7z"):
        pkg.kind = "packed"
        return pkg
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and not _JUNK.search(i.filename)]
            if any(i.flag_bits & 1 for i in infos):
                raise InstallError("It is protected with a password")
            # add-ons have a "data" folder too, which must not end up in a DAZ library
            exts = {os.path.splitext(i.filename)[1].lower() for i in infos}
            if any(i.filename.lower().endswith(("blender_manifest.toml", "__init__.py")) for i in infos) \
                    and not exts & (DAZ_EXT - _SCRIPTS):
                raise InstallError("It is a Blender add-on: install it in Blender's Preferences")
            found = _sort_files(infos, "", pkg)
            pkg.name = _dsx_name(z, [i.filename for i in infos]) or pkg.name
            top = {e.arc for e in pkg.entries}
            for i in infos:                  # the product's other parts, or all of it
                if i.filename.lower().endswith(".zip"):
                    found = _look_inside(z, i.filename, pkg, i.filename in top) or found
            if not top and len(pkg.parts) == 1 and not pkg.broken \
                    and pkg.parts[0] != pretty_name(_shown(pkg.entries[0].inner.split("\n")[-1])):
                pkg.name = pkg.parts[0]      # the only product in it, by its own product file
            if pkg.packed_in or any(i.filename.lower().endswith(_PACKED) and i.filename not in top for i in infos):
                return Package(path, pkg.name, "packed")
            if not found and pkg.broken:
                raise InstallError("; ".join("%s: %s" % b for b in pkg.broken))
            if not found and exts & _SCRIPTS and not exts & OTHER_EXT - set(classify.IMAGE_EXTS):
                found = True                 # loose scripts, with their icons
                folder = "Scripts/" + (re.sub(r'[<>:"/\\|?*]', "_", pkg.name).strip(". ") or "Download")
                for i in infos:
                    ok = safe_rel(i.filename)
                    if ok and not ok.lower().endswith(_REFUSED):
                        pkg.entries.append(Entry(i.filename, folder + "/" + ok, i.file_size, i.CRC))
            if not found and is_template(os.path.basename(path if name == "" else name)) \
                    and all(i.filename.lower().endswith(_PAPER) for i in infos):
                found = _template_files(infos, "", _stem(path if name == "" else name), pkg)
            if not found:
                use = [i for i in infos if os.path.splitext(i.filename)[1].lower() in OTHER_EXT]
                if not use:
                    raise InstallError("No DAZ content, models or textures in it")
                pkg.kind, pkg.skipped = "other", []
                for i in infos:
                    if i.filename.lower().endswith(_REFUSED):
                        pkg.skipped.append(i.filename)
                        continue
                    ok = safe_rel(i.filename)
                    if not ok:
                        raise InstallError("It contains a file name that is not allowed: %s" % i.filename[:120])
                    pkg.entries.append(Entry(i.filename, ok, i.file_size, i.CRC))
                tops = {e.rel.split("/")[0] for e in pkg.entries}
                if len(tops) != 1 or any("/" not in e.rel for e in pkg.entries):
                    folder = re.sub(r'[<>:"/\\|?*]', "_", pkg.name).strip(". ") or "Download"
                    for e in pkg.entries:
                        e.rel = folder + "/" + e.rel
    except InstallError as exc:
        pkg.kind, pkg.problem, pkg.entries = "bad", str(exc), []
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, ValueError) as exc:
        pkg.kind, pkg.entries = "bad", []
        pkg.problem = "The file is damaged or not finished downloading (%s)" % exc
    # the same file twice (a zip with a copy for each figure): the last one counts
    pkg.entries = list({e.rel.lower(): e for e in pkg.entries}.values())
    return pkg


class Folders:
    """File sizes per folder, each folder listed once. Upper and lower case do not matter."""

    def __init__(self):
        self._dirs: dict[str, dict] = {}

    def _list(self, d: str) -> dict:
        got = self._dirs.get(d)
        if got is None:
            got = {}
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            got[e.name.lower()] = (e.name, -1 if e.is_dir() else e.stat().st_size)
                        except OSError:
                            pass
            except OSError:
                pass
            self._dirs[d] = got
        return got

    def find(self, root: str, rel: str) -> tuple[str, int]:
        """(real path, size), size -2 when the file is not there. The path keeps the names of
        folders that exist already, so 'Runtime/textures' does not become a second folder."""
        cur, parts = root, rel.split("/")
        for i, p in enumerate(parts):
            hit = self._list(cur).get(p.lower())
            if hit is None:
                return os.path.join(cur, *parts[i:]), -2
            cur = os.path.join(cur, hit[0])
            if i == len(parts) - 1:
                return cur, hit[1]
        return cur, -2

    def names(self, root: str, rel: str) -> list[str]:
        """What is in a folder of the library, in lower case."""
        cur = root
        for p in rel.split("/") if rel else ():
            hit = self._list(cur).get(p.lower())
            if hit is None:
                return []
            cur = os.path.join(cur, hit[0])
        return list(self._list(cur))


def compare(pkg: Package, roots, folders: Folders | None = None) -> Package:
    """Set ``status``: is it installed in one of the libraries already?"""
    folders = folders or Folders()
    pkg.status, pkg.have, pkg.differ, pkg.found_in = NEW, 0, 0, ""
    # a product is installed without its templates too: earlier versions left them out
    entries = [e for e in pkg.entries if not e.rel.startswith(TEMPLATES + "/")] or pkg.entries
    for root in roots:
        have = differ = 0
        for e in entries:
            size = folders.find(root, e.rel)[1]
            if size >= 0:
                have += 1
                differ += size != e.size and not _is_icon(e.rel)
        if have > pkg.have:
            pkg.have, pkg.differ, pkg.found_in = have, differ, root
    if entries and pkg.have == len(entries):
        pkg.status = CHANGED if pkg.differ else INSTALLED
    elif pkg.have > 0.2 * len(entries):       # a few shared files (a common shader) don't count
        pkg.status = PARTLY
    return pkg


def downloads_folder(settings: dict) -> str:
    """The one folder downloads are saved to and installed from: the person's choice, else Windows' Downloads."""
    return settings.get("install_from") or os.path.join(os.path.expanduser("~"), "Downloads")


_PART = re.compile(r"(.*)(\.part(\d+)\.rar)$", re.I)
_OLD_PART = re.compile(r"(.*)(\.r(\d\d))$", re.I)


def volumes(path: str) -> list[str]:
    """All files of a download that comes in parts (a.part1.rar, a.part2.rar; or a.rar, a.r00), in order.
    Just the path itself for any other."""
    folder, name = os.path.split(path)
    low = name.lower()
    m = _PART.match(name)
    if not low.endswith(".rar"):
        return [path]
    out = []
    try:
        for n in os.listdir(folder or "."):
            k = _PART.match(n) if m else _OLD_PART.match(n)
            if k and k.group(1).lower() == (m.group(1) if m else name[:-4]).lower():
                out.append((int(k.group(3)), os.path.join(folder, n)))
    except OSError:
        return [path]
    return [p for _n, p in sorted(out)] if m and out else [path] + [p for _n, p in sorted(out)]


def missing_part(path: str) -> str:
    """Which part of a download is not there, in words, or ''. A missing last one can't be told from the names."""
    parts = volumes(path)
    kind, first = (_PART, 1) if _PART.match(path) else (_OLD_PART, 0)
    numbers = [int(m.group(3)) for m in map(kind.match, parts) if m]
    gap = next((n for i, n in enumerate(range(first, first + len(numbers))) if numbers[i] != n), None)
    if gap is None:
        return ""
    return "Part %d of this download is missing. Save all parts in the same folder." % (gap + (0 if first else 2))


def _later_part(name: str, names: set) -> bool:
    """Is it a part of a download that another file stands for?"""
    m = _PART.match(name)
    return bool(m) and int(m.group(3)) > min(int(k.group(3)) for k in map(_PART.match, names)
                                             if k and k.group(1).lower() == m.group(1).lower())


def find_archives(folder: str, limit: int = 2000) -> list[str]:
    """Zip files in a folder and the folders below it (see _places), newest first. One that comes in parts is listed once."""
    out = []
    for depth_dir in _places(folder):
        try:
            with os.scandir(depth_dir) as it:
                found = [e for e in it if e.is_file() and e.name.lower().endswith(ARCHIVES)]
            split = {e.name for e in found if _PART.match(e.name)}
            out += [(e.stat().st_mtime, e.path) for e in found if not (split and _later_part(e.name, split))]
        except OSError:
            continue
    return [p for _t, p in sorted(out, reverse=True)[:limit]]


def find_folders(folder: str, roots=()) -> list[str]:
    """Products in a folder that were unpacked by hand: folders with "data" or "Runtime" in them, or in their "Content".
    Not one beside the download it came from, and no library (``roots``)."""
    norm = lambda p: os.path.normcase(os.path.realpath(p))         # noqa: E731
    libraries, out = {norm(r) for r in roots}, []
    for d in _places(folder):
        if any(os.path.basename(x).lower() in _CONTENT for x in (d, os.path.dirname(d))) or \
                not any(e.name.lower() in ("data", "runtime") for e in _dirs(d)):
            continue
        whole = os.path.dirname(d) if os.path.basename(d).lower() in _INNER and norm(d) != norm(folder) else d
        chain, up = [], whole
        while norm(up) != norm(folder) and len(chain) < 9:
            chain.append(up)
            up = os.path.dirname(up)
        if not chain or any(os.path.isfile(x + ext) for x in chain for ext in ARCHIVES):
            continue                         # the downloads folder itself, or its download is there too
        if any(norm(d) == r or r.startswith(norm(d) + os.sep) or norm(d).startswith(r + os.sep) for r in libraries):
            continue
        if not any(whole == x or whole.startswith(x + os.sep) for x in out):
            out.append(whole)
    return out


def unfinished(folder: str) -> list[str]:
    """Downloads that a browser or download program started and did not finish: untouched for an hour."""
    out = []
    for d in _places(folder):
        try:
            with os.scandir(d) as it:
                for e in it:
                    whole, ext = os.path.splitext(e.name.lower())
                    if ext in _UNFINISHED and whole.endswith(ARCHIVES) and e.is_file() \
                            and time.time() - e.stat().st_mtime > 3600 and not os.path.exists(os.path.splitext(e.path)[0]):
                        out.append(e.path)
        except OSError:
            continue
    return sorted(out)


def new_downloads(folder: str, roots, since: float = 0, other: str = "", cancelled=None) -> list[Package]:
    """Zips that came into ``folder`` after ``since`` and hold content that is not installed."""
    out, folders, done = [], Folders(), installed_files()
    for p in find_archives(folder, 300):
        if cancelled and cancelled():
            break
        try:
            st = max((os.stat(v) for v in volumes(p)), key=lambda s: s.st_mtime)
        except OSError:
            continue
        # the browser may still be writing a file that changed a moment ago
        if max(st.st_mtime, st.st_ctime) <= since or time.time() - st.st_mtime < 20:
            continue
        pkg = read_zip(p)
        if pkg.kind == "packed":
            if not was_installed(p, done):
                peek(pkg)                    # nothing in it: only known once it is unpacked
                if not pkg.entries or compare(pkg, roots, folders).status != INSTALLED:
                    out.append(pkg)
        elif pkg.kind == "daz" and compare(pkg, roots, folders).status == NEW:
            out.append(pkg)
        elif pkg.kind == "other" and other and compare(pkg, [other], folders).status == NEW \
                and any(os.path.splitext(e.rel)[1].lower() in classify.MODEL_EXTS for e in pkg.entries):
            out.append(pkg)
    return out


MOST_FILES = 30000                                  # in a folder that counts as one product
_INNER = {"content", "contents", "my library", "my daz 3d library"}      # what the library folder in a download is called
_CONTENT = {"data", "runtime", "node_modules"}      # no downloads in there


def _places(folder: str, deep: int = 4, limit: int = 1500) -> list[str]:
    """Where downloads can be: the folder and ``deep`` levels below it, for those unpacked by hand. The folder
    right beside the download it was unpacked from is not followed further: that download has it all."""
    out, level = [folder], [folder]
    for depth in range(deep):
        below = []
        for d in level:
            if depth == 1 and any(os.path.isfile(d + ext) for ext in ARCHIVES):
                continue
            below += [e.path for e in _dirs(d) if depth == 0 or e.name.lower() not in _CONTENT]
            if len(out) + len(below) >= limit:
                break
        out, level = (out + below)[:limit], below
    return out


def _dirs(folder):
    try:
        with os.scandir(folder) as it:
            return [e for e in it if e.is_dir() and not e.name.startswith((".", "$"))]
    except OSError:
        return []


# ------------------------------------------------------------------ installing
def records_dir() -> str:
    return os.path.join(config.HOME, "installs")


def _crc(path: str) -> int:
    c = 0
    with open(path, "rb") as fh:
        while True:
            b = fh.read(1024 * 1024)
            if not b:
                return c
            c = zlib.crc32(b, c)


def _save(rec: dict) -> None:
    d = os.path.join(records_dir(), rec["id"])
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "install.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, os.path.join(d, "install.json"))


class _Notes:
    """What an install did so far, one line for each file, written before the file is put in its place.
    Without it nobody would know which files came in when AssetLoom or the PC stops halfway."""
    NAME = "sofar.txt"

    def __init__(self, rec: dict):
        self.fh = open(os.path.join(records_dir(), rec["id"], self.NAME), "w", encoding="utf-8")
        self.safe = time.monotonic()

    def add(self, *row) -> None:
        self.fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.fh.flush()
        if time.monotonic() - self.safe > 2:         # also there after a power cut
            os.fsync(self.fh.fileno())
            self.safe = time.monotonic()

    def close(self) -> None:
        self.fh.close()

    @classmethod
    def read_into(cls, rec: dict) -> None:
        try:
            with open(os.path.join(records_dir(), rec["id"], cls.NAME), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        kind, *row = json.loads(line)
                        if kind in ("created", "replaced"):
                            rel, size, crc = row
                            rec[kind].append([rel, size, crc])
                        elif kind == "folder":
                            rec["folders"].append(row[0])
                        elif kind == "part":
                            rec["part"] = row[0]
                    except (ValueError, TypeError, IndexError):
                        continue                     # the last line may be cut off
        except OSError:
            return
        part = str(rec.get("part") or "")
        if part and os.path.exists(os.path.join(rec["root"], *part.split("/"))):     # noted, but not put in its place
            for kind in ("created", "replaced"):
                rec[kind] = [r for r in rec[kind] if r[0] + PART != part]


_running: set = set()                # ids of the installs that are going on right now


def cut_off() -> list[dict]:
    """Installs that AssetLoom or the PC stopped in the middle of, newest first."""
    return [r for r in installs() if not r.get("done") and r["id"] not in _running]


def leave_cut_off(rec: dict) -> None:
    """Keep what came in and do not ask about it again."""
    with open(os.path.join(records_dir(), rec["id"], "left"), "w"):
        pass


def _drop_part(rec: dict) -> None:
    if str(rec.get("part") or "").endswith(PART):
        _quiet_remove(os.path.join(rec["root"], *rec["part"].split("/")))


def _take_over(rec: dict) -> None:
    """The same download was cut off earlier: what came in then belongs to this install, so that
    undoing it takes everything out again."""
    for old in cut_off():
        if any(os.path.normcase(old[k]) != os.path.normcase(rec[k]) for k in ("zip", "root")):
            continue
        same = {r.lower() for r in rec["same"]}
        mine = {r[0].lower() for k in ("created", "replaced") for r in rec[k]}
        for kind in ("created", "replaced"):
            for row in old[kind]:
                low = row[0].lower()
                if low not in same or low in mine:
                    continue
                if kind == "replaced":
                    was, keep = (os.path.join(records_dir(), r["id"], "replaced", *row[0].split("/")) for r in (old, rec))
                    if not os.path.exists(was):
                        continue
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    shutil.move(was, keep)
                mine.add(low)
                rec[kind].append(row)
        rec["same"] = [r for r in rec["same"] if r.lower() not in mine]
        rec["folders"] += [f for f in old["folders"] if f not in rec["folders"]]
        _drop_part(old)
        old_dir = os.path.join(records_dir(), old["id"])
        _save(rec)
        shutil.rmtree(old_dir, ignore_errors=True)


_ROWS = ("created", "replaced", "same", "kept", "folders", "damaged")


def _full(exc: BaseException) -> bool:
    import errno
    return isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112))


_PICTURE = {".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".png": (b"\x89PNG",), ".tif": (b"II", b"MM"),
            ".tiff": (b"II", b"MM"), ".exr": (b"v/1\x01",), ".hdr": (b"#?",), ".bmp": (b"BM",)}
_ANY_PICTURE = tuple(m for ms in _PICTURE.values() for m in ms) + (b"GIF8", b"RIFF", b"8BPS")


def _no_good(path: str, name: str = "") -> bool:
    """Empty, or a picture that does not start like any picture does: what a broken unpack leaves behind."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError:
        return False
    return not head or (os.path.splitext(name or path)[1].lower() in _PICTURE and not head.startswith(_ANY_PICTURE))


class SameAsset:
    """Does a file in the library belong to the product that is being installed? Told by what else is in its
    folder and by who put it there, not by its name."""
    FOREIGN = 0.25         # a product's own folder may hold a few files of yours

    def __init__(self, pkg: Package, root: str, folders: Folders):
        self.root, self.folders = root, folders
        self.names: dict[str, set] = {}              # folder -> what the download has in it
        for e in pkg.entries:
            parts = e.rel.lower().split("/")
            for i in range(len(parts)):
                self.names.setdefault("/".join(parts[:i]), set()).add(parts[i])
        self.others: set = set()                     # files that came with other downloads
        me = self._key(pkg.name)
        for rec in installs():
            if rec.get("done") and os.path.normcase(rec["root"]) == os.path.normcase(root) and \
                    self._key(rec.get("name") or "") != me:
                self.others.update(r.lower() for r in rec.get("same", []))
                self.others.update(r[0].lower() for k in ("created", "replaced") for r in rec.get(k, []))
        self._own: dict[str, bool] = {}

    @staticmethod
    def _key(name: str) -> frozenset:
        from . import owned
        return frozenset(owned.words(re.sub(r"\s*\(\d+\)$", "", name))) or frozenset([name.lower()])

    def _own_folder(self, d: str) -> bool:
        got = self._own.get(d)
        if got is None:
            mine = self.names.get(d, set())
            there = self.folders.names(self.root, d)
            # "coat.duf.png" and "coat.tip.png" are the pictures of coat.duf, whoever made them
            stems = {n.split(".", 1)[0] for n in mine}
            foreign = sum(1 for n in there if n not in mine and not (
                n.endswith(".png") and n.split(".", 1)[0] in stems))
            got = self._own[d] = foreign <= self.FOREIGN * len(there)
        return got

    def __call__(self, rel: str) -> bool:
        low = rel.lower()
        return low not in self.others and self._own_folder(low.rpartition("/")[0])


PART = ".assetloom-part"             # a file that is still being written


def install(pkg: Package, root: str, replace: bool | str = False, progress=None, cancelled=None) -> dict:
    """Unpack into ``root``. A file that is there with other contents is kept, or with ``replace``
    swapped (the old one is stored with the record); ``replace="own"`` swaps only files of the same
    asset and broken ones. When anything goes wrong, or it is cancelled, everything done so far is
    taken back and InstallError is raised."""
    if pkg.kind in ("bad", "packed") or not pkg.entries:
        raise InstallError(pkg.problem or "Nothing to install")
    os.makedirs(root, exist_ok=True)
    free = shutil.disk_usage(root).free
    if pkg.size * 1.05 + 200_000_000 > free:
        raise InstallError("Not enough space on the drive: %.1f GB needed, %.1f GB free" % (
            pkg.size / 1e9, free / 1e9))
    base = rid = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while os.path.exists(os.path.join(records_dir(), rid)):
        rid, n = "%s-%d" % (base, n), n + 1
    rec = {"id": rid, "name": pkg.name, "zip": pkg.path, "root": root, "time": time.time(), "kind": pkg.kind,
           "created": [], "replaced": [], "same": [], "kept": [], "folders": [], "done": False,
           "broken": [list(b) for b in pkg.broken], "damaged": list(pkg.damaged),
           "mended": list(pkg.mended),
           "damaged_in": [], "asked": replace == "own"}
    _save(rec)
    _running.add(rid)
    store = os.path.join(records_dir(), rid, "replaced")
    folders, total, did = Folders(), pkg.size or 1, 0
    real_root = os.path.realpath(root)
    same_asset = SameAsset(pkg, root, Folders()) if replace == "own" else None
    outer = notes = None
    part = ""
    try:
        notes = _Notes(rec)
        outer = zipfile.ZipFile(pkg.source or pkg.path)
        counts: dict[str, int] = {}
        for e in pkg.entries:
            counts[e.inner] = counts.get(e.inner, 0) + 1
        parts = len(counts)
        for inner in dict.fromkeys(e.inner for e in pkg.entries):
            marks, z = {k: len(rec[k]) for k in _ROWS}, None
            at = did
            try:
                z = _open_chain(outer, inner) if inner else outer
                for e in (x for x in pkg.entries if x.inner == inner):
                    if cancelled and cancelled():
                        raise Cancelled("Cancelled")
                    dest, size = folders.find(root, e.rel)
                    rel = os.path.relpath(dest, root).replace("\\", "/")
                    if size == -1:
                        raise InstallError("A folder is in the way of a file: %s" % dest)
                    if size >= 0:
                        if size == e.size and _crc(dest) == e.crc:
                            rec["same"].append(rel)
                            did += e.size
                            continue
                        if not replace or (same_asset and not same_asset(rel) and not _no_good(dest)):
                            rec["kept"].append(rel)
                            did += e.size
                            continue
                    new_dirs, d = [], os.path.dirname(dest)
                    while not os.path.isdir(d):
                        new_dirs.append(d)
                        d = os.path.dirname(d)
                    rp = os.path.realpath(d)
                    if rp != real_root and not rp.startswith(real_root.rstrip("\\/") + os.sep):
                        raise InstallError("This folder leads outside the library: %s" % d)
                    made = [os.path.relpath(x, root).replace("\\", "/") for x in reversed(new_dirs)]
                    for x in made:
                        notes.add("folder", x)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    rec["folders"] += made
                    part = dest + PART
                    notes.add("part", rel + PART)
                    begun = did
                    try:
                        with z.open(e.arc) as src, open(part, "wb") as out:
                            while True:
                                b = src.read(1024 * 1024)
                                if not b:
                                    break
                                out.write(b)
                                did += len(b)
                                if progress:
                                    progress(min(1.0, did / total))
                                if cancelled and cancelled():
                                    raise Cancelled("Cancelled")
                    except (zipfile.BadZipFile, zlib.error, EOFError):
                        _quiet_remove(part)
                        part, did = "", begun + e.size
                        rec["damaged"].append(rel)
                        if inner and _shown(inner) not in rec["damaged_in"]:
                            rec["damaged_in"].append(_shown(inner))
                        if (len(rec["damaged"]) - marks["damaged"]) * MAX_DAMAGED > counts[inner]:
                            raise
                        continue             # one broken file: everything else is still worth having
                    if size >= 0 and _no_good(part, e.rel) and not _no_good(dest):
                        _quiet_remove(part)
                        part = ""
                        rec["damaged"].append(rel)       # yours is the good one
                        continue
                    if size >= 0:
                        keep = os.path.join(store, *rel.split("/"))
                        os.makedirs(os.path.dirname(keep), exist_ok=True)
                        shutil.copy2(dest, keep)
                        rec["replaced"].append([rel, e.size, e.crc])
                        notes.add("replaced", rel, e.size, e.crc)
                    else:
                        rec["created"].append([rel, e.size, e.crc])
                        notes.add("created", rel, e.size, e.crc)
                    os.replace(part, dest)
                    part = ""
            except (InstallError, OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error,
                    EOFError) as exc:
                # one damaged product in a bundle: take that one back, and go on with the others
                if isinstance(exc, Cancelled) or not inner or parts < 2 or _full(exc):
                    raise
                if part:
                    _quiet_remove(part)
                    part = ""
                _take_back(dict(rec, **{k: rec[k][marks[k]:] for k in _ROWS}), delete=_quiet_remove, protected=set())
                for k in _ROWS:
                    del rec[k][marks[k]:]
                rec["broken"].append([_shown(inner), reason(exc)])
                did = at + sum(e.size for e in pkg.entries if e.inner == inner)
            finally:
                if inner and z is not None:
                    z.close()
        if rec["broken"] and not any(rec[k] for k in _ROWS if k != "damaged"):
            raise InstallError("; ".join("%s: %s" % tuple(b) for b in rec["broken"]))
        _take_over(rec)
        rec["done"] = True
        notes.close()
        if not rec["created"] and not rec["replaced"] and was_installed(pkg.path, installed_files()):
            # nothing new: the earlier install stays the one to undo
            shutil.rmtree(os.path.join(records_dir(), rid), ignore_errors=True)
        else:
            _save(rec)
            _quiet_remove(os.path.join(records_dir(), rid, _Notes.NAME))
        return rec
    except BaseException as exc:
        if part:
            _quiet_remove(part)
        _take_back(rec, delete=_quiet_remove, protected=set())
        if notes is not None:
            notes.close()                # Windows does not remove an open file
        shutil.rmtree(os.path.join(records_dir(), rid), ignore_errors=True)
        if isinstance(exc, (InstallError, KeyboardInterrupt, SystemExit)):
            raise
        raise InstallError(reason(exc)) from exc
    finally:
        _running.discard(rid)
        if notes is not None:
            notes.close()
        if outer is not None:
            outer.close()


def _quiet_remove(p: str) -> None:
    try:
        os.remove(p)
    except OSError:
        pass


def _take_back(rec: dict, delete, protected: set) -> dict:
    """Remove what an install added and put replaced files back. Files that were changed since,
    or that a later install also needs, stay."""
    root, out = rec["root"], {"removed": 0, "restored": 0, "left": []}
    store = os.path.join(records_dir(), rec["id"], "replaced")
    for key, rows in (("created", rec["created"]), ("replaced", rec["replaced"])):
        for rel, size, crc in rows:
            p = os.path.join(root, *rel.split("/"))
            try:
                ours = os.path.getsize(p) == size and _crc(p) == crc
            except OSError:
                ours = None            # gone already
            if ours is False or (ours and rel.lower() in protected):
                out["left"].append(rel)
                continue
            if key == "created":
                if ours:
                    delete(p)
                    out["removed"] += 1
            else:
                old = os.path.join(store, *rel.split("/"))
                if os.path.exists(old):
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    shutil.copy2(old, p)
                    out["restored"] += 1
    for rel in sorted(set(rec["folders"]), key=lambda r: -r.count("/")):
        try:
            os.rmdir(os.path.join(root, *rel.split("/")))        # only when it is empty
        except OSError:
            pass
    return out


def installs() -> list[dict]:
    """Records of earlier installs, newest first."""
    out = []
    try:
        names = os.listdir(records_dir())
    except OSError:
        return []
    for n in names:
        try:
            with open(os.path.join(records_dir(), n, "install.json"), encoding="utf-8") as fh:
                rec = json.load(fh)
            if rec.get("id") == n and rec.get("root"):
                if not rec.get("done"):
                    _Notes.read_into(rec)
                    rec["left"] = os.path.exists(os.path.join(records_dir(), n, "left"))
                out.append(rec)
        except (OSError, ValueError, AttributeError):
            continue
    return sorted(out, key=lambda r: r.get("time", 0), reverse=True)


def _some(files) -> str:
    names = [os.path.basename(f) for f in files]
    return ", ".join(names[:4]) + (" and %d more" % (len(names) - 4) if len(names) > 4 else "")


def _is_icon(rel: str) -> bool:
    """A preview picture or a folder's icon. Products of one maker each bring their own for the folders they share."""
    low = rel.lower()
    return low.endswith((".png", ".jpg", ".jpeg")) and not low.startswith(("runtime/", "data/"))


def really_kept(rec: dict) -> list[str]:
    """Files of yours that differ from the download's and matter: not the icons."""
    return [k for k in rec.get("kept") or [] if not _is_icon(k)]


def all_there(rec: dict, skipped=(), deep: bool = True) -> str:
    """'' when everything of an installed download is in the library, else what is not.
    ``deep`` reads the files that were written once more and compares their contents."""
    if not rec.get("done"):
        return "the install was not finished"
    if rec.get("broken"):
        return "; ".join("%s in it could not be installed: %s" % tuple(b) for b in rec["broken"])
    if rec.get("damaged"):
        return "%s damaged in the download: %s" % (
            "1 file is" if len(rec["damaged"]) == 1 else "%d files are" % len(rec["damaged"]), _some(rec["damaged"]))
    kept = really_kept(rec)
    if kept:
        return "%s different from yours, and yours %s kept: %s" % (
            "1 file is" if len(kept) == 1 else "%d files are" % len(kept), "was" if len(kept) == 1 else "were", _some(kept))
    # read-me files, pictures and the .dsx list of a DAZ zip do not go into the library
    left = [n for n in skipped if n.lower().endswith(tuple(DAZ_EXT - {".dsx"}) + ARCHIVES + _REFUSED)]
    if left:
        return "%s not installed (%s)" % ("1 file in it was" if len(left) == 1 else "%d files in it were" % len(left), os.path.basename(left[0].replace("\\", "/")))
    for rel, size, crc in rec.get("created", []) + rec.get("replaced", []):
        p = os.path.join(rec["root"], *rel.split("/"))
        try:
            if os.path.getsize(p) != size or (deep and _crc(p) != crc):
                return "%s is not the same in the library" % os.path.basename(rel)
        except OSError:
            return "%s is not in the library" % os.path.basename(rel)
    for rel in rec.get("same", []):
        if not os.path.isfile(os.path.join(rec["root"], *rel.split("/"))):
            return "%s is not in the library" % os.path.basename(rel)
    return ""


def _same_contents(a: str, b: str, cancelled) -> bool:
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            if cancelled():
                raise Cancelled("Cancelled")
            x, y = fa.read(1 << 22), fb.read(1 << 22)
            if x != y:
                return False
            if not x:
                return True


def _copy_file(path: str, target: str, step, cancelled) -> bool:
    """Copy and compare; ``target`` only exists when it is complete. False when the copy came out different."""
    part = target + ".assetloom-part"
    try:
        with open(path, "rb") as src, open(part, "wb") as dst:
            while block := src.read(1 << 22):
                if cancelled():
                    raise Cancelled("Cancelled")
                dst.write(block)
                step(len(block))
            dst.flush()
            os.fsync(dst.fileno())
        try:
            shutil.copystat(path, part)
        except OSError:                  # a server that keeps its own dates
            pass
        if not _same_contents(path, part, cancelled):
            return False
        os.rename(part, target)
        return True
    finally:
        if os.path.exists(part):
            _quiet_remove(part)


def keep_copy(path: str, folder: str, progress=lambda f: None, cancelled=lambda: False) -> str:
    """Copy a download, with all its parts, to ``folder``, such as one on a server, and compare the copy with it.
    Returns '' or why there is no copy. Files that are there already are never changed; the same download is not
    copied twice."""
    try:
        if os.path.normcase(os.path.realpath(folder)) == os.path.normcase(os.path.dirname(os.path.realpath(path))):
            return "the folder for the copies is the folder it is in"
        os.makedirs(folder, exist_ok=True)
        parts, n = [], 1
        for p in volumes(path):
            name = os.path.basename(p)
            m = _PART.match(name)
            parts.append((p, *((m.group(1), m.group(2)) if m else os.path.splitext(name))))
        while True:                      # all parts get the same number behind their name, or they don't fit together
            todo = [(p, os.path.join(folder, stem + (" (%d)" % n if n > 1 else "") + ext)) for p, stem, ext in parts]
            there = [(p, t) for p, t in todo if os.path.exists(t)]
            if all(_same_contents(p, t, cancelled) for p, t in there):
                break
            n += 1
        todo = [x for x in todo if x not in there]
        size, done = sum(os.path.getsize(p) for p, _t in todo) or 1, 0

        def step(count):
            nonlocal done
            done += count
            progress(done / size)
        for p, target in todo:
            if not _copy_file(p, target, step, cancelled):
                return "the copy in %s came out different" % folder
        return ""
    except Cancelled:
        return "you stopped before it was copied to %s" % folder
    except OSError as exc:
        why = "that drive is full" if _full(exc) else exc.strerror or str(exc)
        return "it could not be copied to %s (%s)" % (folder, why)


def in_folder(path: str, folder: str) -> bool:
    here, top = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return here.startswith(top.rstrip("\\/") + os.sep)


def remove_download(path: str, folder: str, delete=None, copy=None) -> str:
    """Move an installed download out of the downloads folder, to the Recycle Bin. Returns '' or why
    it stays. A file from anywhere else is never touched.
    ``copy``: called with the path first; it stays when that says why there is no copy of it."""
    from . import fileops
    here = os.path.realpath(path)
    if not in_folder(path, folder):
        return "it is not in your downloads folder"
    if os.path.isdir(here):
        return "it is a folder that you unpacked, and AssetLoom leaves those to you"
    if not here.lower().endswith(ARCHIVES):
        return "it is not a download"
    parts = volumes(here)
    why = next(filter(None, map(fileops.can_recycle, parts)), "") if delete is None else ""
    if not why and copy:
        why = copy(here)
    if why:
        return why
    try:
        for p in reversed(parts):        # the first one last: it stands for the others
            (delete or (lambda p: fileops.trash([p])))(p)
    except Exception as exc:            # open in another program, no rights
        return "it could not be moved to the Recycle Bin (%s)" % exc
    return "" if not os.path.exists(here) else "it could not be moved to the Recycle Bin"


def installed_files() -> dict[str, float]:
    """{download: when it was installed} for everything installed with AssetLoom and not undone."""
    out: dict[str, float] = {}
    for rec in installs():
        if rec.get("done") and not rec.get("broken") and not rec.get("damaged"):
            key = os.path.normcase(os.path.normpath(rec.get("zip") or ""))
            out[key] = max(out.get(key, 0), rec.get("time") or 0)
    return out


def was_installed(path: str, done: dict[str, float]) -> bool:
    """Was this very download installed? A newer file under the same name was not."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    return done.get(os.path.normcase(os.path.normpath(path)), 0) > max(st.st_mtime, 1)


def undo(rec: dict, delete=None) -> dict:
    """Take an install out of the library. Files go to the Recycle Bin."""
    if delete is None:
        from . import fileops
        delete = lambda p: fileops.trash([p])       # noqa: E731
    if not os.path.isdir(rec["root"]):
        raise InstallError("The library folder is not available: %s" % rec["root"])
    protected = set()
    for other in installs():
        if other["id"] != rec["id"] and os.path.normcase(other["root"]) == os.path.normcase(rec["root"]):
            protected.update(r.lower() for r in other.get("same", []))
            protected.update(r[0].lower() for r in other.get("replaced", []))
    _drop_part(rec)
    out = _take_back(rec, delete, protected)
    shutil.rmtree(os.path.join(records_dir(), rec["id"]), ignore_errors=True)
    return out
