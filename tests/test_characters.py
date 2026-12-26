"""A character that lies loose beside a folder of its parts owns what is in there."""
import os

from assetloom import parts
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
