"""The add-on's dazpose.py: which figure a pose is made for, also when it only moves a hand or a leg."""
import importlib.util
import os

import pytest

from assetloom import footpose

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "blender",
                    "assetloom_bridge", "dazpose.py")
spec = importlib.util.spec_from_file_location("dazpose", FILE)
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)


@pytest.mark.parametrize("bones, path, figure", [
    (["l_hand", "l_index1"], "", "genesis_9"),
    (["head", "neck1", "l_eye"], "", "genesis_9"),
    (["lHand", "lIndex1", "lCarpal1"], "Z LH 12 G8F.duf", "genesis_8_female"),
    (["lShldrBend", "lForearmTwist"], "People/Genesis 8 Male/Poses/a.duf", "genesis_8_male"),
    (["lShldrBend", "lForearmTwist"], r"People\Genesis 8.1 Female\Poses\a.duf", "genesis_8_female"),
    (["lShldrBend", "lForearmTwist"], "People/Genesis 3 Female/Poses/a.duf", "genesis_3_female"),
    (["abdomenLower", "head"], "Poses/Z SC 19 G3M Mirror.duf", "genesis_3_male"),
    (["lShldr", "lForeArm"], "People/Genesis 2 Male/a.duf", "genesis_2_male"),
    (["Tail1", "Root"], "People/Dragon/a.duf", ""),
    (["head"], "", ""),
])
def test_figure_of_a_pose(bones, path, figure):
    assert dp.pose_source(bones, path) == figure


def test_generation():
    assert [dp.generation(n) for n in ("Genesis8-female", "genesis_9", "Genesis81-male", "Victoria", None)] == \
        [8, 9, 8, 0, 0]


def test_sliders_of_another_figure():
    smile = "E:\\Library\\People\\Genesis 8 Female\\Expressions\\Smile.duf"
    assert "made for Genesis 8" in dp.other_figure(smile, "Genesis9")
    assert dp.other_figure(smile, "Genesis81-female") == dp.other_figure(smile, "") == ""
    assert "made for Genesis 3" in dp.other_figure("Z Smile G3F.duf", "Genesis8-male")
    assert dp.other_figure("Looks for G8F and G9.duf", "Genesis9") == dp.other_figure("Smile.duf", "Genesis9") == ""


def test_turned_bones():
    assert footpose.turned_bones(["name://@selection/lShin:?rotation/x/value", "name://@selection/lHand:?translation/x/value",
                            "lFoot:/data/DAZ%203D/Genesis%208/Female/Genesis8Female.dsf#lFoot?rotation/x/value",
                            "Smile:/data/x/Smile.dsf#Smile?value/value", None]) == {"lShin", "lFoot"}


@pytest.mark.parametrize("item, names, pose", [
    ("Bardot !Outfit.duf", ["Bardot !FootPose.duf", "Bardot !FootPose Reset.duf"], "Bardot !FootPose.duf"),
    ("KuJ Shoes 01.duf", ["KuJ Shoes 01 Poses.duf", "KuJ Shoes 02 Poses.duf"], "KuJ Shoes 01 Poses.duf"),
    ("KuJ Shoes 01.duf", ["KuJ Shoes 01 Feet Pose! (2).duf", "KuJ Shoes 01 Feet Pose!.duf"], "KuJ Shoes 01 Feet Pose!.duf"),
    ("Boots.duf", ["Red Foot Pose.duf", "Blue Foot Pose.duf"], ""),           # not clear which
    ("Boots.duf", ["Sitting.duf", "Boots Flat Feet.duf"], ""),
    ("Neon Heels.duf", ["Neon Heels Pose.duf", "Neon Heels Toes Pose.duf"], "Neon Heels Pose.duf"),
    ("Booties.duf", ["PTAB Foot Pose.duf", "Heel Type 1.duf", "Heel Type 2.duf"], "PTAB Foot Pose.duf"),
    ("Couture 07E Ballet Heels.duf", ["Couture BalletHeels Pose.duf", "Couture Strappy HeelPose.duf"], "Couture BalletHeels Pose.duf"),
])
def test_foot_pose(item, names, pose):
    assert footpose.foot_pose(item, names) == pose


def test_foot_pose_in_the_folder_above(tmp_path):
    for rel in ("Rush/Outfit/Heels.duf", "Rush/Poses/Foot to Shoes.duf", "Rush/Colors/Foot Red.duf"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("{}")
    found = footpose.beside(str(tmp_path / "Rush/Outfit/Heels.duf"))
    assert os.path.basename(found) == "Foot to Shoes.duf"
    assert footpose.beside(str(tmp_path / "Rush/Outfit/Heels.duf"), lambda p: False) == ""
    assert footpose.beside(str(tmp_path / "gone/Heels.duf")) == ""


def test_only_feet():
    foot, dial = "name://@selection/lFoot:?rotation/x/value", "name://@selection#body_ctrl_lFootHeeledShoe:?value/value"
    assert footpose.only_feet([foot, "Boots_12:?rotation/y/value", None]) and footpose.only_feet([dial])
    assert not footpose.only_feet([foot, "name://@selection/lShin:?rotation/x/value"])
    assert not footpose.only_feet(["name://@selection#Smile:?value/value"]) and not footpose.only_feet([])


def test_the_add_on_has_the_same_file():
    with open(footpose.__file__, encoding="utf-8") as a, open(os.path.join(os.path.dirname(FILE), "footpose.py"), encoding="utf-8") as b:
        assert a.read() == b.read()
