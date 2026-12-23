import json, os

from assetloom import missing, morphpacks as mp

M = "data/DAZ 3D/Genesis 9/Base/Morphs"


def make(tmp_path):
    lib = tmp_path / "My DAZ 3D Library"
    for vendor, product, names in (("DazWraps", "Resident Evil 9", ["a.dsf", "sub/b.dsf"]),
                                   ("Zev0", "Shape Shift", ["z.dsf"]),
                                   ("DAZ 3D", "Base Pose", ["core.dsf"])):
        for n in names:
            f = lib / M / vendor / product / n
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("{}")
    (lib / "People").mkdir()
    duf = lib / "People" / "Char.duf"
    duf.write_text(json.dumps({"scene": {"modifiers": [
        {"url": "/data/DAZ%203D/Genesis%209/Base/Morphs/DazWraps/Resident%20Evil%209/a.dsf#a"},
        {"url": "/data/DAZ%203D/Genesis%209/Base/Morphs/Zev0/Shape%20Shift/z.dsf#z"}]}}))
    return str(lib), mp.default_vault(str(lib)), str(duf)


def test_park_and_restore_round_trip(tmp_path):
    lib, vault, _ = make(tmp_path)
    packs = mp.list_packs(lib, vault)
    assert [(p.vendor, p.parked) for p in packs] == [("DAZ 3D", False), ("DazWraps", False), ("Zev0", False)]
    re9 = packs[1]
    assert re9.product_id == "folder-dazwraps-resident-evil-9"
    assert mp.Pack(lib, "", "", "01_DazWraps", "Demon's Souls Remake").product_id == "folder-01-dazwraps-demon-s-souls-remake"
    assert mp.measure(re9, vault).files == 2
    assert mp.park(re9, vault) == 2
    # same place Smart Morph Loader uses
    assert os.path.isfile(os.path.join(vault, "Genesis9", "Library_001", *M.split("/"),
                                       "DazWraps", "Resident Evil 9", "sub", "b.dsf"))
    assert not os.path.exists(os.path.join(lib, *M.split("/"), "DazWraps"))
    j = [f for f in os.listdir(os.path.join(vault, "Transactions")) if f.endswith(".smlj")]
    text = open(os.path.join(vault, "Transactions", j[0]), newline="").read()
    assert text.startswith("SMLJ1") and "operation=DISABLE_PRODUCT" in text and "status=COMMITTED" in text
    assert text.count("step=") == 2 and "\tCOMPLETE\t1" in text
    again = {p.vendor: p for p in mp.list_packs(lib, vault)}
    assert again["DazWraps"].parked and mp.measure(again["DazWraps"], vault).files == 2
    assert mp.restore(again["DazWraps"], vault) == 2
    assert os.path.isfile(os.path.join(lib, *M.split("/"), "DazWraps", "Resident Evil 9", "a.dsf"))
    assert not any(p.parked for p in mp.list_packs(lib, vault))     # empty vault folders ignored


def test_core_packs_stay(tmp_path):
    lib, vault, _ = make(tmp_path)
    core = mp.list_packs(lib, vault)[0]
    assert core.protected
    try:
        mp.park(core, vault)
        assert False
    except mp.MoveError:
        pass
    assert os.path.isfile(os.path.join(lib, *M.split("/"), "DAZ 3D", "Base Pose", "core.dsf"))


def test_failed_move_changes_nothing(tmp_path):
    lib, vault, _ = make(tmp_path)
    re9 = mp.list_packs(lib, vault)[1]
    block = os.path.join(vault, "Genesis9", "Library_001", *M.split("/"), "DazWraps", "Resident Evil 9", "sub")
    os.makedirs(block)
    open(os.path.join(block, "b.dsf"), "w").write("other")      # second file cannot move
    try:
        mp.park(re9, vault)
        assert False
    except mp.MoveError:
        pass
    assert os.path.isfile(os.path.join(lib, *M.split("/"), "DazWraps", "Resident Evil 9", "a.dsf"))
    assert os.path.isfile(os.path.join(lib, *M.split("/"), "DazWraps", "Resident Evil 9", "sub", "b.dsf"))


def test_parked_files_are_not_missing(tmp_path):
    lib, vault, duf = make(tmp_path)
    mp.park(mp.list_packs(lib, vault)[1], vault)
    parked = mp.Parked(mp.vaults_for([lib]))
    res = missing.check_file(duf, missing.Resolver([lib]), parked)
    assert res["missing"] == [] and res["refs"] == 2
    g = missing.parked_groups(res["needs"])
    assert len(g) == 1 and g[0]["product"] == "Resident Evil 9" and g[0]["vendor"] == "DazWraps"
    assert missing.real_groups(res["needs"]) == [] and missing.studio_files(res["needs"]) == []
    need = mp.parked_for(missing.references(duf), parked)
    assert [p.product for p in need] == ["Resident Evil 9"]
    mp.restore(need[0], parked.vault_for(need[0]))
    assert missing.check_file(duf, missing.Resolver([lib]), mp.Parked(mp.vaults_for([lib])))["needs"] == []
    # without the vault it would have been reported as missing
    mp.park(mp.list_packs(lib, vault)[1], vault)
    assert len(missing.check_file(duf, missing.Resolver([lib]))["missing"]) == 1


def test_manager_found_from_launcher_script(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "none"))        # it may be installed on this PC
    lib, vault, _ = make(tmp_path)
    exe = tmp_path / "sml_manager.exe"; exe.write_text("x")
    d = tmp_path / "My DAZ 3D Library" / "Scripts" / "Smart Morph Loader"; d.mkdir(parents=True)
    (d / "Open Smart Morph Loader.dsa").write_text('var a = "C:\\\\none\\\\sml_manager.exe";')
    assert mp.find_manager({}, [lib]) == ""
    assert mp.find_manager({"sml_manager": str(exe)}, [lib]) == str(exe)
