"""Morph files that set the same thing twice.

DAZ Studio says "Duplicate Formulas Found" while it loads a figure when a morph file has two formulas for one
value, for example the position of a bone. It uses the first of the two and leaves the other out, so besides the
notice, which stops everything until somebody presses OK, the shape is not what its maker meant. Files like that
come from a tool that wrote a correction in front of the value itself: the two belong together, so the repair makes
one formula of them that adds both up.

A repaired file keeps its place and name. The original is kept in AssetLoom's own folder and can be put back.
Reading some 16,000 morph files takes a few minutes the first time, so the app does it in a separate process
(python -m assetloom.formulas) and later only reads files that are new or changed."""
import gzip
import json
import os
import re
import subprocess
import sys
import time
import zlib

from . import config

STATE = "formulas.json"
MAX_BYTES = 120 * 1024 * 1024
RULES = 1


def _home() -> str:
    return os.path.join(config.HOME, "formulas")


def _load() -> dict:
    try:
        with open(os.path.join(config.HOME, STATE), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if d.get("rules") == RULES else {"fixed": d.get("fixed") or []}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(d: dict) -> None:
    path = os.path.join(config.HOME, STATE)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({**d, "rules": RULES}, fh)
    os.replace(path + ".tmp", path)


# ------------------------------------------------------------------ one file
def _read(path: str) -> tuple[bytes, bool]:
    with open(path, "rb") as fh:
        raw = fh.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise OSError("too large")
    if raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw), True
    return raw, False


def _inputs(f: dict) -> list:
    return [o.get("url") for o in f.get("operations") or [] if o.get("url")]


def _factor(f: dict):
    """The number in "this slider times a number", the only kind of formula that can be added up; else None."""
    ops = f.get("operations") or []
    if f.get("stage", "sum") != "sum" or len(ops) != 3 or [o.get("op") for o in ops] != ["push", "push", "mult"]:
        return None
    vals = [o["val"] for o in ops if isinstance(o.get("val"), (int, float)) and not isinstance(o.get("val"), bool)]
    return vals[0] if len(vals) == 1 and len(_inputs(f)) == 1 else None


def merge(formulas: list) -> tuple[list, int, int]:
    """(formulas with each value set once, how many were joined, how many could not be)."""
    out, at, joined, left = [], {}, 0, 0
    for f in formulas:
        if not isinstance(f, dict):
            out.append(f)
            continue
        key = (f.get("output"), f.get("stage", "sum"), tuple(_inputs(f)))
        if key not in at or not key[2]:
            at.setdefault(key, len(out))
            out.append(f)
            continue
        first = out[at[key]]
        if f == first:                       # the very same line twice: one is enough
            joined += 1
            continue
        a, b = _factor(first), _factor(f)
        if a is None or b is None:
            left += 1
            out.append(f)
            continue
        new = json.loads(json.dumps(first))
        for o in new["operations"]:
            if "val" in o:
                o["val"] = a + b
        out[at[key]] = new
        joined += 1
    return out, joined, left


def _lists(data: dict):
    """Every list of formulas in a file, as (what holds it, the list)."""
    for lib in ("modifier_library", "node_library"):
        for m in data.get(lib) or []:
            if isinstance(m, dict) and isinstance(m.get("formulas"), list):
                yield m


_OUTPUT = re.compile(rb'"output"\s*:\s*"([^"]*)"')


def look(path: str) -> tuple[int, int]:
    """(values set twice that can be joined, those that can't). (0, 0) for a good file or one that can't be read."""
    try:
        text, _gz = _read(path)
        outs = _OUTPUT.findall(text) if b'"formulas"' in text else ()
        if len(set(outs)) == len(outs):             # quick: most of these files are megabytes of points
            return 0, 0
        data = json.loads(text.decode("utf-8-sig"))
        got = [merge(m["formulas"])[1:] for m in _lists(data)]
    except (OSError, ValueError, EOFError, zlib.error, AttributeError, TypeError, KeyError, MemoryError):
        return 0, 0
    return sum(g[0] for g in got), sum(g[1] for g in got)


def repair(path: str) -> dict:
    """Join the double formulas of one file. The original is copied first; the new file is read back before it takes
    the old one's place. Returns the record for undo. Raises OSError or ValueError, and then nothing has changed."""
    text, packed = _read(path)
    data = json.loads(text.decode("utf-8-sig"))
    n = 0
    for m in _lists(data):
        m["formulas"], joined, _left = merge(m["formulas"])
        n += joined
    if not n:
        raise ValueError("nothing to repair")
    new = json.dumps(data, indent="\t", ensure_ascii=False).encode("utf-8")
    if json.loads(new) != data:
        raise ValueError("the repaired file does not read back the same")
    os.makedirs(_home(), exist_ok=True)
    keep = os.path.join(_home(), "%d-%s" % (time.time_ns(), os.path.basename(path)))
    with open(path, "rb") as fh:
        old = fh.read()
    with open(keep, "wb") as fh:
        fh.write(old)
    with open(keep, "rb") as fh:
        if fh.read() != old:
            raise OSError("the original could not be kept")
    part = path + ".assetloom"
    try:
        with open(part, "wb") as fh:
            fh.write(gzip.compress(new, 6) if packed else new)
        if _read(part)[0] != new:
            raise OSError("the repaired file could not be written")
        os.replace(part, path)
    except OSError:
        for p in (part, keep):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    st = os.stat(path)
    return {"path": path, "kept": keep, "size": st.st_size, "mtime": st.st_mtime, "n": n, "at": time.time()}


# ------------------------------------------------------------------ the library
def morph_dirs(roots) -> list[str]:
    """data/DAZ 3D/Genesis... of each content folder: DAZ Studio reads every morph in it when the figure loads."""
    out, seen = [], set()

    def below(d, ok):
        try:
            with os.scandir(d) as it:
                return [e.path for e in it if e.is_dir() and ok(e.name.lower())]
        except OSError:
            return []
    for root in roots:
        for data in below(root, lambda n: n == "data"):
            for maker in below(data, lambda n: n == "daz 3d"):
                for fig in below(maker, lambda n: n.startswith("genesis")):
                    key = os.path.normcase(os.path.realpath(fig))
                    if key not in seen:
                        seen.add(key)
                        out.append(fig)
    return out


def _files(folder: str):
    stack = [folder]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir():
                            stack.append(e.path)
                        elif e.name.lower().endswith(".dsf"):
                            st = e.stat()
                            yield e.path, st.st_size, st.st_mtime
                    except OSError:
                        continue
        except OSError:
            continue


_BLOCK = re.compile(r"Duplicate formula found:\s*\nPrevious:\s*\n\s*File: ([^\n]+)\n(?:(?!Duplicate:).*\n)*?"
                    r"Duplicate:\s*\n\s*File: ([^\n]+)")


def logs() -> list[str]:
    base = os.path.join(os.environ.get("APPDATA") or "", "DAZ 3D")
    try:
        return [p for n in os.listdir(base) for p in [os.path.join(base, n, "log.txt")] if os.path.isfile(p)]
    except OSError:
        return []


def from_log(text: str) -> tuple[set, set]:
    """(library paths of files DAZ Studio named, pairs of two files that set the same value)."""
    files, pairs = set(), set()
    for a, b in _BLOCK.findall(text.replace("\r", "")):
        a, b = a.strip(), b.strip()
        files |= {a, b}
        if a.lower() != b.lower():
            pairs.add(tuple(sorted((a, b))))
    return files, pairs


def check(roots, fix: bool = False, say=None, log_files=None) -> dict:
    """Look at every morph file that is new or changed since the last time, and at the files DAZ Studio itself
    named. {"looked", "found": [[path, joinable, not joinable]], "fixed": [path], "failed": [[path, why]],
    "pairs": [[file, file]]}"""
    state = _load()
    known, now = state.get("seen") or {}, {}
    fixed = state.get("fixed") or []
    undone = {os.path.normcase(p) for p in state.get("undone") or []}
    res = {"looked": 0, "found": [], "fixed": [], "failed": [], "pairs": []}

    def keep(all_known=False):
        # what was not reached yet stays known: the app can be closed halfway
        _save({"seen": now if all_known else {**known, **now}, "fixed": fixed, "undone": sorted(undone)})

    def one(path, size, mtime):
        key = os.path.normcase(path)
        if key in now:
            return
        old = known.get(key)
        if old and old[0] == size and abs(old[1] - mtime) < 0.01:
            now[key] = old
        else:
            now[key] = [size, mtime, *look(path)]
            res["looked"] += 1
            if res["looked"] % 500 == 0:
                keep()
                if say:
                    say(res["looked"])
        n, left = now[key][2:]
        if not n and not left:
            return
        res["found"].append([path, n, left])
        if not fix or not n or key in undone and fix != "all":
            return
        try:
            rec = repair(path)
        except (OSError, ValueError, EOFError, zlib.error) as e:
            res["failed"].append([path, str(e)])
            return
        fixed.append(rec)
        res["fixed"].append(path)
        now[key] = [rec["size"], rec["mtime"], 0, left]
        undone.discard(key)
        keep()
    # first the files DAZ Studio complained about, then all the others
    pairs = set()
    for log in logs() if log_files is None else log_files:
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                named, two = from_log(fh.read(80_000_000))
        except OSError:
            continue
        pairs |= {p for p in two if all(any(os.path.isfile(root + f) for root in roots) for f in p)}
        for rel in sorted(named):
            for root in roots:
                path = os.path.join(root, *rel.strip("/").split("/"))
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if path.lower().endswith(".dsf"):
                    one(path, st.st_size, st.st_mtime)
    for d in morph_dirs(roots):
        for f in _files(d):
            one(*f)
    res["pairs"] = sorted(map(list, pairs))
    keep(all_known=True)
    return res


def repaired() -> list[dict]:
    return _load().get("fixed") or []


def undo() -> tuple[list, list]:
    """Put every original back, unless the file changed since the repair. (put back, left alone). Files put back are
    not repaired by themselves again."""
    state, back, left = _load(), [], []
    for rec in state.get("fixed") or []:
        try:
            st = os.stat(rec["path"])
            if st.st_size != rec["size"] or abs(st.st_mtime - rec["mtime"]) > 2:
                left.append(rec)
                continue
            with open(rec["kept"], "rb") as fh:
                old = fh.read()
            part = rec["path"] + ".assetloom"
            with open(part, "wb") as fh:
                fh.write(old)
            os.replace(part, rec["path"])
            back.append(rec["path"])
        except OSError:
            left.append(rec)
    state["undone"] = sorted({*(state.get("undone") or []), *back})
    state["fixed"] = left
    _save(state)
    return back, [r["path"] for r in left]


def run(roots, fix=False, stopped=lambda: False) -> dict:
    """check() in a helper process, so the window stays smooth. Raises OSError when that fails."""
    flags = 0x08000000 | 0x00004000 if sys.platform.startswith("win") else 0        # no window, low priority
    proc = subprocess.Popen(
        [sys.executable, "-m", "assetloom.formulas"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="ascii", creationflags=flags,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    proc.stdin.write(json.dumps({"roots": list(roots), "fix": fix}) + "\n")
    proc.stdin.close()
    import threading
    out = []
    t = threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True)
    t.start()
    while t.is_alive():
        t.join(0.3)
        if stopped():
            proc.kill()
            raise OSError("stopped")
    if proc.wait(10) or not out or not out[0].strip():
        raise OSError("the check stopped (code %s)" % proc.returncode)
    return json.loads(out[0])


def main() -> int:
    ask = json.loads(sys.stdin.readline())
    print(json.dumps(check(ask["roots"], ask.get("fix") or False)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
