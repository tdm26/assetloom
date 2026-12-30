"""The add-on's dazhair.py: hair made of single lines, without Blender."""
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.join(os.path.dirname(__file__), "..", "hosts", "blender", "assetloom_bridge")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, mod)           # dazhair takes its sister from there
    spec.loader.exec_module(mod)
    return mod


_load("dazshell")
dazhair = _load("dazhair")


def _ch(name, value, **more):
    return {"channel": {"id": name, "current_value": value, **more}}


def _mat(surface, *channels, **more):
    return {"groups": [surface], "extra": [{"type": "studio_material_channels", "channels": list(channels)}], **more}


SHADER = {"material_library": [{"id": "Hair", "extra": [{"channels": [
    {"channel": {"id": "Line Start Width", "value": .1}}, {"channel": {"id": "Hair Tip Color", "value": [1, 1, 1]}}]}]}]}


def test_the_look_of_each_surface_with_what_its_shader_says():
    doc = {"scene": {"materials": [_mat("Head-1", _ch("Hair Tip Color", [.2, .1, 0]), url="/data/s.dsf#Hair")]}}
    look = dazhair.looks(doc, lambda url: SHADER)["head"]
    assert look["line start width"]["v"] == .1 and look["hair tip color"]["v"] == [.2, .1, 0]


def test_another_color_lies_over_it():
    now = {"head": {"hair tip color": {"v": [0, 0, 0], "p": ""}, "line start width": {"v": .2, "p": ""}}}
    preset = {"scene": {"animations": [{"url": "name://@selection#materials/Head:?extra/studio_material_channels/channels/Hair%20Tip%20Color/value",
                                        "keys": [[0, [1, 0, 0]]]}]}}
    new = dazhair.laid_over(now, preset, lambda url: None)["head"]
    assert new["hair tip color"]["v"] == [1, 0, 0] and new["line start width"]["v"] == .2
    assert now["head"]["hair tip color"]["v"] == [0, 0, 0]
    assert dazhair.laid_over({"tail": {}}, preset, lambda url: None) is None


def test_an_ordinary_look_takes_the_place_of_a_hair_shader():
    now = {"head": {"hair tip color": {"v": [0, 0, 1], "p": ""}, "melanin": {"v": .7, "p": ""}}}
    preset = {"scene": {"materials": [{"groups": ["Head"], "diffuse": _ch("diffuse", [.6, .2, 0])}]}}
    new = dazhair.laid_over(now, preset, lambda url: None)["head"]
    assert "melanin" not in new and "hair tip color" not in new and new["diffuse"]["v"] == [.6, .2, 0]


def test_only_the_part_of_the_file_about_this_mesh():
    doc = {"scene": {"nodes": [{"id": "A", "geometries": [{"id": "a-1", "url": "/data/a.dsf#a"}]},
                               {"id": "B", "geometries": [{"id": "b-1", "url": "/data/b.dsf#b"}]}],
                     "materials": [{"geometry": "#a-1", "groups": ["Head"]}, {"geometry": "#b-1", "groups": ["Head"]}]}}
    left = dazhair.only(doc, "/data/b.dsf", lambda u: u.split("#")[0])
    assert [m["geometry"] for m in left["scene"]["materials"]] == ["#b-1"]


def test_the_lines_and_the_hairs_daz_adds():
    geo = {"polygon_material_groups": {"values": ["Face", "Head"]}, "polyline_list": {"values": [[7, 1, 0, 1, 2], [7, 0, 3, 4], [7, 0, 5]]}}
    assert dazhair.lines_of(geo) == (["head", "face"], [[0, 1, 2], [3, 4]])
    doc = {"scene": {"modifiers": [{"id": "DZ__SPS_Head-1", "extra": [{"channels": [_ch("PreRender Hairs Density", 44.0)]}]},
                                   {"id": "SkinBinding"}]}}
    assert dazhair.grown(doc) == {"head": (44.0, 0.0, .1)}


def test_more_hairs_between_the_lines():
    lines, co = [], []
    for x in range(10):
        for y in range(10):
            lines.append([len(co), len(co) + 1])
            co += [(x * .005, y * .005, 0), (x * .005, y * .005, .05)]
    co = np.array(co)
    more, thicker = dazhair.children(co, lines, ["head"] * 100, {"head": (40, 0, 0)})
    assert 900 < len(more) < 1100 and not thicker               # 40 on each square centimeter, a line on each quarter of one
    assert max(np.linalg.norm(off) for *_x, off in more) < .005
    few, thicker = dazhair.children(co, lines, ["head"] * 100, {"head": (40, 0, 0)}, most=600)
    assert 100 < len(few) < 300 and thicker["head"] > 1         # too many for Blender: fewer, and thicker
    assert dazhair.children(co, lines, ["head"] * 100, {}) == ([], {})
    alone, _thick = dazhair.children(co, lines[:1], ["head"], {"head": (0, 5, .1)})
    assert len(alone) == 5
