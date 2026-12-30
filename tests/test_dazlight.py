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
    assert lt.surroundings(settings(picture="/a.hdr"))["sun"] is None
    assert lt.surroundings(settings(Environment_Mode=3, picture="/a.hdr"))["picture"] == ""


@pytest.mark.parametrize("day, hour, offset, lat, lon, height, compass", [
    (2457092, 13.62, -6, 40.76426, -111.8972, 45.0, 180),     # Salt Lake City, 10 March 2015, midday
    (2457195, 12.0, 0, 0, 0, 66.6, 0),                        # equator, June: the sun is in the north
    (2457103, 6.12, 0, 0, 0, 0.0, 90),                        # equinox, sunrise in the east
])
def test_place_of_the_sun(day, hour, offset, lat, lon, height, compass):
    h, c = lt.sun_place(day, hour * 3600, offset, lat, lon)
    assert h == pytest.approx(height, abs=1) and abs((c - compass + 180) % 360 - 180) < 2


def test_sun_and_sky():
    got = lt.surroundings(settings(Environment_Mode=2, picture="/a.hdr", SS_Day=2457092, SS_Time=64800,
                                   SS_UTC_Offset=-6, SS_Haze=2, Dome_Rotation=90, Environment_Intensity=2))
    assert got["picture"] == "" and got["strength"] == 2 and got["sun"]["haze"] == 2
    assert 13 < got["sun"]["height"] < 18 and got["sun"]["turn"] == pytest.approx(340.5, abs=2)


def test_a_scene_keeps_its_sun_with_its_nodes():
    kept = settings(Environment_Mode=2, SS_Time=43200, Dome_Rotation=90)["scene"]["extra"][0]["render_elements"][0]["channels"]
    doc = settings(picture="/a.hdr")
    doc["node_library"] = [{"id": "Environment Options", "extra": [{"channels": kept}]}, {"id": "Chair", "extra": []}]
    got = lt.surroundings(doc)
    assert got["picture"] == "" and got["sun"]["height"] > 20
    kept[0]["channel"]["current_value"] = 0
    got = lt.surroundings(doc)
    assert got["picture"] == "/a.hdr" and got["sun"] is None and got["strength"] == 2 and got["turn"] != lt.surroundings(settings(picture="/a.hdr"))["turn"]
    del doc["scene"]["extra"]
    doc["node_library"] = doc["node_library"][1:]
    assert lt.surroundings(doc) is None
