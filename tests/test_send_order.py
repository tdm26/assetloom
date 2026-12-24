"""Several items sent at once arrive in an order that works, whatever order they had in the list."""
from types import SimpleNamespace as NS

from assetloom import bridge


def row(name, sub, type="daz", **meta):
    return NS(name=name, type=type, subtype=sub, meta=meta)


OUTFIT = [row("Skin", "Material Preset"), row("Sitting", "Pose"), row("Gold", "Shader Preset"), row("Chair", "Prop"), row("Smile", "Expression"),
          row("Hair", "Hair"), row("Anna", "Character"), row("Tall", "Shape Preset"),
          row("Chair open", "Pose", fits_name="Chair"), row("Sky", "", "hdri"),
          row("Standing", "Pose", fits_name="Genesis 9")]


def names(rows):
    return [r.name for r in rows]


def test_daz_studio_poses_the_person_before_a_prop_takes_the_selection():
    first, rest = bridge.send_order(OUTFIT, "daz")
    assert names(first) == ["Anna", "Tall", "Skin", "Sitting", "Standing", "Smile"]
    assert names(rest) == ["Chair", "Hair", "Sky", "Gold", "Chair open"]


def test_blender_dresses_the_character_first():
    first, rest = bridge.send_order(OUTFIT, "blender")
    assert names(first) == ["Anna"]
    assert names(rest) == ["Chair", "Hair", "Sky", "Gold", "Tall", "Skin", "Sitting", "Chair open", "Standing", "Smile"]


def test_equal_items_keep_the_order_of_the_list():
    assert names(sum(bridge.send_order([row("B", "Prop"), row("A", "Prop")], "daz"), [])) == ["B", "A"]
