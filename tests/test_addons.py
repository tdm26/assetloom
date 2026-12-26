"""Colors from another product show up with the item they are for."""
import os

from assetloom import addons, bases, parts
from test_bases import FULL, _loader, _mat, _more, lib, rows, stem  # noqa: F401


def test_colors_sold_separately_are_listed_with_their_item(lib):
    ix, _res, root = lib
    dress, panties = rows(ix, "Dress", "Panties")
    assert "Gold" not in [stem(ix.get(i)) for i in bases.styles_of(ix, dress)]
    assert addons.left(ix)
    # only what has no item near it is read: Gold, Silk and Named, not the dress's own colors
    assert sorted(os.path.basename(t[1]) for t in addons._todo(ix)) == ["Gold.duf", "Named.duf", "Silk.duf"]
    assert addons.look(ix) == 2 and not addons.left(ix) and addons._todo(ix) == []
    got = [stem(ix.get(i)) for i in bases.styles_of(ix, dress)]
    assert "Gold" in got and "Dress Red" in got and "Silk" not in got
    assert "Gold" not in [stem(ix.get(i)) for i in bases.styles_of(ix, panties)]
    # the main list leaves it to the dress's page; Silk names no item of the library
    parts.forget(ix)
    out = parts.part_ids(ix)
    assert rows(ix, "Gold")[0].id in out and rows(ix, "Silk")[0].id not in out and dress.id not in out
    # removed from view: not listed
    gold = rows(ix, "Gold")[0].id
    ix.set_mark([gold], "hidden", True)
    assert "Gold" not in [stem(ix.get(i)) for i in bases.styles_of(ix, dress)]
    # the dress is removed: its color is on its own again
    ix.set_mark([gold], "hidden", False)
    ix.set_mark([dress.id], "hidden", True)
    parts.forget(ix)
    assert gold not in parts.part_ids(ix)


def test_an_item_with_colors_only_from_elsewhere_has_a_page(lib):
    ix, _res, root = lib
    uv = "/data/Z/Cap/Cap/UV%20Sets/Z/Base/default.dsf#default"
    _more(root, ix, {"People/Genesis 9/Clothing/Cap.duf": _loader("Cap", "Cap_1", ["Felt"], "Z", "Cap"),
                     "People/Genesis 9/Clothing/W/Caps/Cap Blue.duf": _mat("Felt", FULL, uv)})
    cap = rows(ix, "Cap")[0]
    addons.look(ix)
    assert bases.may_have_styles(ix, cap) and [stem(ix.get(i)) for i in bases.styles_of(ix, cap)] == ["Cap Blue"]
    # a file that changed is read again
    p = root / "People/Genesis 9/Clothing/W/Caps/Cap Blue.duf"
    _more(root, ix, {"People/Genesis 9/Clothing/W/Caps/Cap Blue.duf": _mat("Felt", FULL)})
    os.utime(p, (1e9, 1e9))
    _more(root, ix, {})
    addons.look(ix)
    assert bases.styles_of(ix, rows(ix, "Cap")[0]) == []


def test_a_stop_goes_on_later(lib):
    ix, _res, _root = lib
    assert addons.look(ix, lambda: True) == 0 and addons.left(ix)
    addons.look(ix)
    assert not addons.left(ix)


def test_a_skin_is_not_a_color_of_the_brows_it_also_changes(tmp_path):
    p = tmp_path / "Skin.duf"
    brows = '"/data/Z/Brows/Brows/UV%20Sets/Z/Base/default.dsf#default"'
    text = '{"asset_info": {"type": "preset_material"}, "scene": {"materials": [{"uv_set": %s}%s]}}'
    p.write_text(text % (brows, ""))
    assert addons.dirs_of(str(p)) == {"/data/z/brows/brows"}
    p.write_text(text % (brows, ', {"uv_set": "/data/DAZ%203D/Genesis%208/Female/UV%20Sets/DAZ%203D/Base/Base%20Female.dsf#x"}'))
    assert addons.dirs_of(str(p)) == set()
