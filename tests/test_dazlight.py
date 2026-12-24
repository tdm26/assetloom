"""The add-on's dazlight.py: the HDRI around the scene from DAZ render settings."""
import importlib.util
import os

import pytest

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "blender",
                    "assetloom_bridge", "dazlight.py")
spec = importlib.util.spec_from_file_location("dazlight", FILE)
lt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lt)


def settings(**values):
    picture = values.pop("picture", None)
    ch = [{"channel": {"id": k.replace("_", " "), "current_value": v}} for k, v in values.items()]
    if picture:
        ch.append({"channel": {"id": "Environment Map", "current_value": 2, "image_file": picture}})
    return {"scene": {"extra": [{"type": "studio_render_settings", "render_elements": [{"channels": ch}]}]}}


def test_hdri_with_strength_and_tint():
    got = lt.surroundings(settings(picture="/Runtime/My%20Sky.exr", Environment_Intensity=1.5, Draw_Dome=False,
                                   Environment_Tint=[1, 0.5, 0]))
    assert got["picture"] == "/Runtime/My Sky.exr" and got["strength"] == 3 and got["show"] is False
    assert got["tint"] == pytest.approx([1, 0.5 ** 2.2, 0])
    assert got["turn"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def test_turned_dome():
    turn = lt.surroundings(settings(picture="/a.hdr", Dome_Rotation=90))["turn"]
    assert [round(x) for row in turn for x in row] == [0, 1, 0, -1, 0, 0, 0, 0, 1]


def test_settings_without_a_picture():
    assert lt.surroundings(settings(Max_Samples=5000)) is None
    assert lt.surroundings(settings(Environment_Mode=2, picture="/a.hdr"))["sun"]
    assert lt.surroundings(settings(Environment_Mode=3, picture="/a.hdr"))["picture"] == ""
