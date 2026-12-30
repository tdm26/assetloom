"""The add-on's dazparts.py: presets that show or hide parts of an item."""
import importlib.util
import os

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "blender",
                    "assetloom_bridge", "dazparts.py")
spec = importlib.util.spec_from_file_location("dazparts", FILE)
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)


def preset(*changes):
    return {"scene": {"animations": [{"url": "name://@selection" + u, "keys": [[0, v]]} for u, v in changes]}}


def node(part, what, on):
    return (part + ":?extra/studio_node_channels/channels/%s/value" % what, on)


def test_blades_and_heels():
    assert dp.read(preset(node("/rBladeBlur", "Visible", False), node("/rBlades", "Visible", True))) == [
        ("rBladeBlur", "Visible", False), ("rBlades", "Visible", True)]
    assert dp.read(preset(node("", "Visible%20in%20Viewport", False))) == [("", "Visible in Viewport", False)]
    assert dp.read(preset(("#Pull%20Loop:?extra/studio_modifier_channels/channels/Enable/value", True))) == [
        ("Pull Loop", "Enable", True)]


def test_hidden_wins_when_a_part_has_both_switches():
    assert dp.read(preset(node("/l_foot", "Visible", False), node("/l_foot", "Renderable", True))) == [
        ("l_foot", "Visible", False)]
    assert dp.read(preset(node("/l_foot", "Visible", True), node("/l_foot", "Renderable", False))) == [
        ("l_foot", "Renderable", False)]


def test_other_settings_are_not_parts():
    assert dp.read(preset(node("/l_foot", "Cast%20Shadows", False), ("#Smooth:?value/value", 1),
                          ("#Smooth:?extra/studio_modifier_channels/channels/Smoothing%20Iterations/value", 5))) == []
    assert dp.read({}) == [] and dp.read({"scene": {"animations": [{"url": "name://@selection:?x", "keys": []}]}}) == []
