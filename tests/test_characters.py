"""A character that lies loose beside a folder of its parts owns what is in there."""
import json
import os

import pytest

from assetloom import kinds, parts
from test_bases import FULL, _loader, _mat, _more, lib, rows, stem  # noqa: F401

C = "People/Genesis 8 Female/Characters/"


def _person(name):
    d = _loader(name, name + "_1", ["Face"], "Z", name)
    d["asset_info"]["type"] = "character"
    return d


def test_the_parts_go_to_the_character_with_the_same_name(lib):
    ix, _res, root = lib
    _more(root, ix, {C + "V3D Nova 8.1.duf": _person("V3D Nova"),
                     C + "V3D Nova Teen.duf": _person("V3D Nova Teen"),
                     C + "Vicey/V3D Nova/Materials/Lips Rose.duf": _mat("Lips", FULL),
                     C + "Vicey/V3D Nova Teen/Lips Teal.duf": _mat("Lips", FULL),
                     C + "Glow/Makeup Pack/Lips Gold.duf": _mat("Lips", FULL)})
    parts.forget(ix)
    rose, teal, gold = (rows(ix, n)[0].id for n in ("Lips Rose", "Lips Teal", "Lips Gold"))
    nova, teen = rows(ix, "V3D Nova 8.1", "V3D Nova Teen")
    out = parts.part_ids(ix)
    # the pack names no character: it stays in the list, as do the two characters
    assert rose in out and teal in out and not {gold, nova.id, teen.id} & set(out)
    assert set(parts.of_item(ix, nova)) & {rose, teal, gold} == {rose}
    assert set(parts.of_item(ix, teen)) & {rose, teal, gold} == {teal}
    # what was removed from view stays away
    ix.set_mark([rose], "hidden", True)
    assert rose not in parts.of_item(ix, nova)


def test_names_are_compared_without_the_figure():
    assert parts._name("V3D Agnes 8.1") == parts._name("V3D Agnes")
    assert parts._name("E3D !Maddy G9") == parts._name("E3D Maddy")
    assert parts._name("E3D Quine") != parts._name("E3D Quine Teen")


def test_simulation_settings_and_tips_are_on_the_page_of_their_item(lib):
    ix, _res, root = lib
    d = _mat("Cloth", FULL)
    d["asset_info"]["type"] = "preset_simulation_settings"
    _more(root, ix, {"People/Genesis 9/Clothing/Robe/Robe.duf": _loader("Robe", "Robe_1", ["Cloth"], "Z", "Robe"),
                     "People/Genesis 9/Clothing/Robe/Settings/Robe Sim.duf": d, "Scripts/Other Sim.duf": d})
    robe, sim, other = rows(ix, "Robe", "Robe Sim", "Other Sim")
    ix.conn.execute("UPDATE assets SET subtype = 'Simulation' WHERE id IN (?, ?)", (sim.id, other.id))
    parts.forget(ix)
    out = parts.part_ids(ix)
    assert sim.id in out and other.id not in out and robe.id not in out
    ids = parts.of_item(ix, robe)
    assert sim.id in ids and ("Simulation", "Simulation settings", 1) in parts.groups(ix, ids)


def test_a_room_has_its_cameras_and_a_character_its_render_settings(lib):
    ix, _res, root = lib
    room = _loader("Den", "Den_1", ["Wall"], "Z", "Den")
    _more(root, ix, {"Environments/Z/Den/Den.duf": room, "Environments/Z/Den/Cameras/Den Cam.duf": _mat("Wall", FULL),
                     C + "V3D Nova 8.1.duf": _person("V3D Nova"),
                     C + "Vicey/V3D Nova/Utilities/Portrait 4K.duf": _mat("Face", FULL),
                     "Render Settings/Plain 4K.duf": _mat("Face", FULL)})
    den, cam, nova, own, plain = rows(ix, "Den", "Den Cam", "V3D Nova 8.1", "Portrait 4K", "Plain 4K")
    ix.conn.execute("UPDATE assets SET subtype = 'Camera' WHERE id = ?", (cam.id,))
    ix.conn.execute("UPDATE assets SET subtype = 'Render Settings' WHERE id IN (?, ?)", (own.id, plain.id))
    parts.forget(ix)
    assert cam.id in parts.of_item(ix, den) and own.id in parts.of_item(ix, nova)
    out = parts.part_ids(ix)
    assert own.id in out and cam.id not in out and plain.id not in out      # cameras stay in the list too


def test_until_it_is_worked_out_the_list_is_as_before(lib):
    ix, _res, _root = lib
    assert parts.before(ix) is None
    old = parts.part_ids(ix)
    assert old
    with ix.conn:                       # an older version's key, and the library changed since
        ix.conn.execute("UPDATE count_cache SET key = replace(key, ?, 'parts1'), stamp = 'old' WHERE key LIKE 'parts%'", (parts._KEY,))
    ix._count_mem.clear()
    assert parts.known(ix) is None and parts.before(ix) == old


def test_a_character_without_a_file_of_its_own_is_one_item(lib):
    """Its shape is a preset for the figure in the scene, and stands for it: in the list, with a page, as a character."""
    ix, _res, root = lib

    def shape():
        return {"asset_info": {"type": "preset_shape"}, "scene": {}}
    files = {C + "Jadyn/Venya/%s.duf" % n: shape() for n in (
        "Venya 01 Apply All", "Venya 01 Rem All", "Venya 02 Head Apply", "Venya 03 Body Apply", "Venya 03Nails Apply")}
    files[C + "Jadyn/Venya/Materials/Venya Skin.duf"] = _mat("Face", FULL)
    files.update({C + "Pack/Bellas/%s Head Apply.duf" % n: shape() for n in ("Amatista", "Juliana")})      # several people
    _more(root, ix, files)
    with ix.conn:           # as DAZ's product data says
        for name, sub in (("Venya", "Venya"), ("Bellas", "Bellas")):
            ix.conn.execute("UPDATE assets SET meta = json_set(COALESCE(meta, '{}'), '$.product', ?) WHERE dir LIKE ?", (name, "%" + sub + "%"))
    parts.forget(ix)
    kinds.forget(ix)
    whole, skin, nails = (rows(ix, n)[0] for n in ("Venya 01 Apply All", "Venya Skin", "Venya 03Nails Apply"))
    assert parts.leads(ix) == {whole.id}
    out = parts.part_ids(ix)
    assert {skin.id, nails.id} <= out and whole.id not in out
    assert not {r.id for r in ix.search("Bellas")} & out
    assert parts.is_main(whole, ix) and not parts.is_main(nails, ix) and not parts.is_main(whole)
    assert set(parts.of_item(ix, whole)) == {r.id for r in ix.search("Venya")} - {whole.id}
    assert whole.id in {r.id for r in ix.search(subtype="Character")} and kinds.of_row(ix, whole).count("Character") == 1


def test_who_a_preset_is():
    assert parts._who("!!AubreyHeadApply") == ("aubrey", 3) and parts._who("Aphrena Full Morph") == ("aphrena", 0)
    assert parts._who("00 Buffy Monica Apply") == ("buffy monica", 9)
    assert parts._who("Venya 01 Rem All") is None is parts._who("Aubrey Lips")
    assert parts._lead([("a", "x/Bodies 01 Body Apply.duf"), ("b", "x/Bodies 02 Body Apply.duf")]) is None
    assert parts._lead([("a", "x/Ivie Body Apply.duf"), ("b", "x/Ivie Head Apply.duf"), ("c", "x/Ivie Body Remove.duf")]) == "a"


@pytest.fixture
def ivie(lib):
    ix, _res, root = lib

    def shape():
        return {"asset_info": {"type": "preset_shape"}, "scene": {}}
    d = C + "W/Ivie/"
    files = {d + "%s.duf" % n: shape() for n in ("Ivie Body Apply", "Ivie Head Apply", "Ivie Body Remove", "Ivie Head Remove")}
    files.update({d + n + ".duf": _mat("Face", FULL) for n in (
        "3Delight/Ivie Skin", "Iray/02 Ivie Skin", "Iray/03 Ivie Eyes", "Iray/Eyes/Ivie Eyes 01", "Iray/Ivie Lips Red", "Iray/Ivie Skin No Brows")})
    _more(root, ix, files)
    with ix.conn:
        ix.conn.execute("UPDATE assets SET meta = json_set(COALESCE(meta, '{}'), '$.product', 'Ivie') WHERE dir LIKE '%Ivie%'")
    parts.forget(ix)
    return ix


def test_a_character_that_is_only_a_shape_brings_its_head_and_skin(ivie):
    ix = ivie
    body, lips = rows(ix, "Ivie Body Apply")[0], rows(ix, "Ivie Lips Red")[0]

    def names(*a):
        return [os.path.basename(r.primary_path)[:-4] for r in parts.companions(ix, *a)]
    assert names(body) == []                                # not known yet: nothing is held up for it
    assert body.id in parts.leads(ix)
    assert names(body) == ["Ivie Head Apply", "02 Ivie Skin", "03 Ivie Eyes"]
    assert names(body, [lips.id]) == ["Ivie Head Apply"]     # you chose a look yourself
    assert names(rows(ix, "Ivie Head Apply")[0]) == []


def test_dragging_a_shape_brings_the_whole_character(ivie, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.ui import main_window
    monkeypatch.setattr(config, "HOME", str(tmp_path / "home"))
    ix = ivie
    body, lips = rows(ix, "Ivie Body Apply")[0], rows(ix, "Ivie Lips Red")[0]
    parts.leads(ix)
    m = main_window.AssetModel()
    m.library = ix

    def dragged(*what):
        m.rows = list(what)
        md = m.mimeData([m.index(i) for i in range(len(what))])
        ids = bytes(md.data(main_window.ASSET_MIME)).decode().split("\n")
        assert ids == [r.id for r in what]              # inside AssetLoom only what was dragged
        return [u.toLocalFile() for u in md.urls()]
    got = [json.load(open(f, encoding="utf-8"))["asset"]["name"] for f in dragged(body)]
    assert len(got) == 4 and body.name in got and sum("Head" in n for n in got) == 1, got
    m.drag_target = "daz"
    assert dragged(body) == []                          # DAZ Studio takes nothing itself: the Listener gets all
    assert len(dragged(lips)) == 1
    assert app is not None
