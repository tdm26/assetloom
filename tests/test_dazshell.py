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


def test_a_look_for_a_tattoo_is_laid_over_it():
    preset = {"image_library": [{"id": "two", "map": [{"url": "/a.jpg", "operation": "blend_source_over"}, {"url": "/b.jpg", "operation": "add"}]}],
              "scene": {"materials": [{"url": "#Arms", "groups": ["Body"]}], "animations": [
                  {"url": "name://@selection#materials/Legs:?diffuse/value", "keys": [[0, [1, 0, 0]]]},
                  {"url": "name://@selection#materials/Legs:?diffuse/image", "keys": [[0, None]]},
                  {"url": "name://@selection#materials/Legs:?diffuse/image_file", "keys": [[0, "/new.png"]]},
                  {"url": "name://@selection#materials/Body:?extra/studio_material_channels/channels/Cutout%20Opacity/value", "keys": [[0, 1]]},
                  {"url": "name://@selection#materials/Body:?extra/studio_material_channels/channels/Cutout%20Opacity/image", "keys": [[0, "#two"]]},
                  {"url": "name://@selection#materials/Arms:?diffuse/value", "keys": [[0, [0, 1, 0]]]}]}}
    looks = dazshell.read(_tattoo(), lambda url: None, preset)[0]["looks"]
    assert set(looks) == {"Legs", "Body"}            # the arms stay switched off
    assert looks["Legs"]["color"] == (1, 0, 0) and looks["Legs"]["picture"] == "/new.png" and looks["Legs"]["opacity"] == 0.75
    assert looks["Body"]["mask"] == [("/a.jpg", "MIX", 1.0), ("/b.jpg", "ADD", 1.0)]
