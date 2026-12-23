import io
import os
import shutil
import subprocess
import zipfile

import pytest

from assetloom import dazinstall as di, placing


@pytest.mark.parametrize("name,target", [
    ("Content/data/V/P/a.dsf", "data/V/P/a.dsf"),
    ("My Product/My Library/Runtime/Textures/V/a.jpg", "Runtime/Textures/V/a.jpg"),
    ("Props/Runtime/Textures/V/a.jpg", "Runtime/Textures/V/a.jpg"),        # packed wrongly by its maker
    ("People/Genesis 9/Clothing/V/a.duf", "People/Genesis 9/Clothing/V/a.duf"),
    ("Cool Dress/people/Genesis 9/a.duf", "people/Genesis 9/a.duf"),
    ("DATA/V/P/a.dsf", "data/V/P/a.dsf"),
    ("People/Genesis 9/data/readme/x/a.duf", "People/Genesis 9/data/readme/x/a.duf"),
    ("Runtime/Support/DAZ_3D_1_X.dsx", "Runtime/Support/DAZ_3D_1_X.dsx"),
    ("Readme.txt", None), ("Promo/pic.jpg", None), ("Manifest.dsx", None),
    ("Content/data/../../evil/x/a.dsf", None), ("Props/C:/a.duf", None), ("Props/setup.exe", None),
    ("__MACOSX/Props/a.duf", None),
])
def test_where_files_go(name, target):
    assert di.target_of(name) == target


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)
    return str(path)


def lib(tmp_path):
    root = tmp_path / "lib"
    (root / "runtime/textures").mkdir(parents=True)       # spelled in lower case here
    (root / "data").mkdir()
    return root


def test_zip_with_a_zip_inside_is_installed_and_taken_back(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("Content/People/G9/dress.duf", "duf")
    root = lib(tmp_path)
    (root / "data/V/P").mkdir(parents=True)
    (root / "data/V/P/old.dsf").write_text("mine")
    d = di.read(make_zip(tmp_path / "p.zip", {
        "Pack/Content/Runtime/Textures/V/a.jpg": "tex", "Pack/Content/data/V/P/old.dsf": "theirs",
        "Pack/readme.txt": "hi", "Pack/part2.zip": inner.getvalue()}))
    assert not d.error and len(d.all_files()) == 3 and d.skipped == ["Pack/readme.txt"]
    assert di.fills(d, {"runtime/textures/v/a.jpg", "data/x"}) == 1 and di.already_there(d, str(root)) == 1
    assert di.install(d, str(root)) == (2, 1, [])
    assert (root / "runtime/textures/V/a.jpg").read_text() == "tex"
    assert (root / "People/G9/dress.duf").exists() and (root / "data/V/P/old.dsf").read_text() == "mine"
    temp = d.temp
    di.forget(d)
    assert temp and not os.path.exists(temp)
    assert placing.last()["what"] == "p.zip" and placing.undo() == (2, 0)
    assert not (root / "People/G9/dress.duf").exists() and (root / "data/V/P/old.dsf").exists()


def test_bad_downloads_say_why(tmp_path):
    assert "no DAZ content" in di.read(make_zip(tmp_path / "a.zip", {"song.mp3": "x"})).error
    (tmp_path / "b.zip").write_bytes(b"PK\3\4 cut off")
    assert di.read(str(tmp_path / "b.zip")).error


@pytest.mark.skipif(not (shutil.which("7z") or shutil.which("bsdtar")), reason="no unpacker")
def test_7z(tmp_path):
    src = tmp_path / "src/My Library/data/V/P"
    src.mkdir(parents=True)
    (src / "a.dsf").write_text("geo")
    out = str(tmp_path / "p.7z")
    if shutil.which("7z"):
        subprocess.run(["7z", "a", out, "My Library"], cwd=tmp_path / "src", check=True, capture_output=True)
    else:
        subprocess.run(["bsdtar", "-acf", out, "My Library"], cwd=tmp_path / "src", check=True)
    d = di.read(out)
    root = lib(tmp_path)
    assert not d.error and di.install(d, str(root)) == (1, 0, []) and (root / "data/V/P/a.dsf").read_text() == "geo"
    di.forget(d)
