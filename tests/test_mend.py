"""A download with one wrong byte is put right; one that never finished is named."""
import io
import os
import random
import shutil
import subprocess
import time
import zipfile
import zlib

import pytest

from assetloom import config, mend, zipinstall


def packed(n=40, size=3000, how=zipfile.ZIP_DEFLATED):
    r, out = random.Random(5), io.BytesIO()
    with zipfile.ZipFile(out, "w", how) as z:
        for i in range(n):
            z.writestr("Content/data/V/P/f%02d.dsf" % i, bytes(r.choice(b"0123456789 .,") for _ in range(size)))
    return out.getvalue()


def place_in(data, name, at):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.getinfo(name).header_offset + 30 + len(name) + at


@pytest.mark.parametrize("how", [zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED])
@pytest.mark.parametrize("at, change", [(0, 0x10), (700, 1), (41, 0xFF), (1200, 0x80)])
def test_one_wrong_byte(tmp_path, how, at, change):
    good, name = packed(how=how), "Content/data/V/P/f17.dsf"
    bad = bytearray(good)
    bad[place_in(good, name, at)] ^= change
    p = tmp_path / "a.zip"
    p.write_bytes(bytes(bad))
    assert mend.mend(str(p), zlib.crc32(good)) == name
    assert p.read_bytes() == good


def test_what_cannot_be_repaired_stays_as_it_is(tmp_path):
    good, name = packed(), "Content/data/V/P/f17.dsf"
    p = tmp_path / "a.zip"
    more = bytearray(good)
    for at in (10, 700):
        more[place_in(good, name, at)] ^= 1
    for data, right in ((bytes(more), zlib.crc32(good)),          # two wrong bytes
                        (good, zlib.crc32(good)), (good, 12345),  # nothing wrong, or the other checksum is
                        (good[:-900], zlib.crc32(good)), (b"no zip", 1), (b"", 1)):
        p.write_bytes(data)
        assert mend.mend(str(p), right) == "" and p.read_bytes() == data
    assert mend.mend(str(tmp_path / "none.zip"), 1) == ""


@pytest.mark.skipif(not shutil.which("7z"), reason="needs 7-Zip")
def test_a_download_with_one_wrong_bit_installs_completely(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    src, good = tmp_path / "src", packed()
    src.mkdir()
    (src / "IM00012345-01_Coat.zip").write_bytes(good)
    (src / "IM00012346-01_Hat.zip").write_bytes(packed(3).replace(b"/P/", b"/H/"))
    out = tmp_path / "Bundle.7z"
    subprocess.run(["7z", "a", "-mx0", "-ms=off", str(out), "."], cwd=src, check=True, capture_output=True)
    b = bytearray(out.read_bytes())
    b[b.index(good[:200]) + place_in(good, "Content/data/V/P/f17.dsf", 333)] ^= 1
    out.write_bytes(bytes(b))
    p = zipinstall.open_packed(str(out))
    assert p.kind == "daz" and p.damaged == [] and p.mended == ["Content/data/V/P/f17.dsf"], p.problem
    rec = zipinstall.install(p, str(tmp_path / "lib"))
    zipinstall.forget(p)
    assert rec["damaged"] == [] and rec["mended"] and zipinstall.all_there(rec, p.skipped) == ""
    with zipfile.ZipFile(io.BytesIO(good)) as z:
        assert (tmp_path / "lib/data/V/P/f17.dsf").read_bytes() == z.read("Content/data/V/P/f17.dsf")


def test_downloads_that_never_finished(tmp_path):
    old = time.time() - 86400 * 3
    for n, age in (("Skin Pack.rar.fdmdownload", old), ("Coat.zip.crdownload", old), ("Coat.zip", old),
                   ("Now.zip.part", time.time()), ("clip.mp4.part", old)):
        (tmp_path / n).write_bytes(b"x")
        os.utime(tmp_path / n, (age, age))
    got = zipinstall.unfinished(str(tmp_path))            # Coat came in at a second try, Now is on its way
    assert [os.path.basename(x) for x in got] == ["Skin Pack.rar.fdmdownload"]
    p = zipinstall.read_zip(got[0])
    assert p.kind == "bad" and p.name == "Skin Pack" and p.problem.startswith("Not finished downloading since 20")
    assert got[0] not in zipinstall.find_archives(str(tmp_path))
