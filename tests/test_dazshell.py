"""The add-on's dazshell.py: what a tattoo file from DAZ says, without Blender."""
import importlib.util
import os

P = os.path.join(os.path.dirname(__file__), "..", "hosts", "blender", "assetloom_bridge", "dazshell.py")
spec = importlib.util.spec_from_file_location("dazshell_test", P)
dazshell = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dazshell)


def _switch(name, on):
    return {"channel": {"id": name, "type": "bool", "value": True, "current_value": on}}


def _tattoo():
    look = {"diffuse": {"channel": {"id": "diffuse", "value": [1, 1, 1], "current_value": [0, 0, 0], "image_file": "/data/T/a%20b.png"}},
            "extra": [{"type": "studio_material_channels", "channels": [
                {"channel": {"id": "Cutout Opacity", "value": 1, "current_value": 0.75, "image_file": "/data/T/mask.png"}}]}]}
    clear = {"extra": [{"channels": [{"channel": {"id": "Cutout Opacity", "value": 1, "current_value": 0}}]}]}
    return {"node_library": [{"id": "Leo Back", "extra": [{"type": "studio/node/shell", "material_uvs": [["Legs", "Base"], ["Arms", "Other"]]}]}],
            "scene": {"nodes": [{"id": "Leo Back-1", "url": "#Leo%20Back", "label": "Paws", "geometries": [{"id": "Shell-1"}],
                                 "extra": [{"type": "studio_node_channels", "channels": [
                                     _switch("material_group_Arms_vis", False), _switch("facet_group_head_vis", False),
                                     _switch("facet_group_l_thigh_vis", True)]}]}],
                      "materials": [{"id": "m1", "geometry": "#Shell-1", "groups": ["Legs", "Arms"], **look},
                                    {"id": "m2", "geometry": "#Shell-1", "groups": ["Body"], **clear}]}}


def test_a_tattoo_is_read():
    (s,) = dazshell.read(_tattoo(), lambda url: None)
    assert s["name"] == "Paws" and s["hidden"] == {"head"}
    assert s["uvs"]["Legs"] == "Base"
    assert list(s["looks"]) == ["Legs"]              # the arms are switched off, the body is clear
    look = s["looks"]["Legs"]
    assert look["picture"] == "/data/T/a b.png" and look["mask"] == "/data/T/mask.png"
    assert look["color"] == (0, 0, 0) and look["opacity"] == 0.75


def test_clothing_and_a_figure_with_a_tattoo_are_no_tattoo():
    doc = _tattoo()
    doc["scene"]["nodes"].insert(0, {"id": "Shirt", "geometries": [{"id": "Shirt-1"}]})
    assert dazshell.read(doc, lambda url: None) == []
    assert dazshell.read({}, lambda url: None) == []


def test_layers_for_private_parts_stay_out():
    assert dazshell.BARE.search("/People/Golden Palace/Shell.duf") and not dazshell.BARE.search("Tattoos/PawPrints/ThighLeft-8.duf")
