"""The rig controls of the Animation tab: the dials, the kept poses of a take, and the panel."""
import os

import pytest

from assetloom import animation_rig as rig
from assetloom import animation_take as motion

G9 = (["head", "lowerjaw", "l_eye", "r_eye", "centerbrow", "neck1", "neck2", "spine1", "spine2", "spine3", "spine4", "pelvis", "hip"]
      + [f"{s}_{n}" for s in "lr" for n in ["shoulder", "upperarm", "upperarmtwist1", "forearm", "hand", "thigh", "shin",
                                            "foot", "toes", "eyelidupper", "eyelidlower", "browinner", "browouter",
                                            "lipcorner", "cheek"]
         + [f"{f}{i}" for f in ("thumb", "index", "mid", "ring", "pinky") for i in (1, 2, 3)]])
G8 = (["head", "lowerJaw", "lEye", "rEye", "CenterBrow", "lEyelidUpper(drv)", "rEyelidUpper(drv)", "neckLower",
       *(f"{s}Eyelid{part}" for s in "lr" for part in ("Upper", "UpperInner", "UpperOuter", "Lower", "LowerInner", "LowerOuter")), "neckUpper", "abdomenLower", "abdomenUpper", "chestLower",
       "chestUpper", "pelvis", "hip"]
      + [f"{s}{n}" for s in "lr" for n in ["Collar", "ShldrBend", "ShldrTwist", "ForearmBend", "ForearmTwist", "Hand",
                                           "ThighBend", "ThighTwist", "Shin", "Foot", "Toe", "BrowInner", "BrowOuter",
                                           "LipCorner", "CheekUpper"]
         + [f"{f}{i}" for f in ("Thumb", "Index", "Mid", "Ring", "Pinky") for i in (1, 2, 3)]])


def test_every_dial_finds_its_bones_on_genesis_9_and_on_genesis_3_and_8():
    assert rig.available(G9) == set(rig.idents())
    assert rig.available(G8) == set(rig.idents())
    assert rig.bone(G8, "lid_up", "l") == "lEyelidUpper" and rig.bone(G8, "lid_up_in", "r") == "rEyelidUpperInner"  # never the (drv)
    assert rig.bone(G9, "lid_up_in", "l") is None and "face.blink" in rig.available(G9)     # three lid bones only where they are
    assert "face.blink" not in rig.available([name for name in G8 if "Eyelid" not in name or "(drv)" in name])
    assert rig.bone(G9, "index2", "l") == "l_index2" and rig.bone(G8, "index2", "r") == "rIndex2"
    assert rig.bone(G8, "upperarm_twist", "l") == "lShldrTwist"        # the twist bone where the rig has one
    assert rig.bone(G9, "upperarm_twist", "l") == "l_upperarm"
    assert rig.bone(["f_index.01.L", "f_index.01.R"], "index1", "r") == "f_index.01.R"      # MHX and Rigify


def test_a_side_is_never_mixed_up_and_a_missing_bone_makes_a_dial_unavailable():
    for ident in rig.idents():
        dial, side = rig.split(ident)
        for joint, own, motion_, _ in rig.joints(ident):
            if side:
                assert own == side
    without = [name for name in G9 if name != "l_pinky3"]
    can = rig.available(without)
    assert "hands.pinky.l" not in can and "hands.grip.l" not in can
    assert "hands.pinky.r" in can and "hands.index.l" in can
    assert rig.available(["head"]) == set()                             # the head dials also need the neck


def test_the_dials_of_a_take_hold_for_the_whole_animation_until_a_pose_is_kept():
    take = motion.Take("a.blend", "Scene", "Rig", 1, 101, 25.0)
    assert take.dials_at(1.0) == {}
    take.pose = {"base": {"hands.grip.l": 0.5}}
    assert take.dials_at(0.0) == take.dials_at(3.0) == {"hands.grip.l": 0.5}
    take.pose = {"base": {}, "keys": [{"time": 2.0, "values": {"hands.grip.l": 1.0}},
                                      {"time": 3.0, "values": {"hands.index.l": 1.0}}]}
    assert take.dials_at(1.0) == {}                                     # as the animation was
    assert 0.0 < take.dials_at(1.8)["hands.grip.l"] < 1.0               # goes over into the pose
    assert take.dials_at(2.0) == {"hands.grip.l": 1.0}
    between = take.dials_at(2.5)
    assert between["hands.grip.l"] == pytest.approx(0.5) and between["hands.index.l"] == pytest.approx(0.5)
    assert take.dials_at(9.0) == {"hands.index.l": 1.0}                 # the last one stays


def test_kept_poses_are_saved_with_the_take_and_bad_ones_are_refused():
    take = motion.Take("a.blend", "Scene", "Rig", 1, 101, 25.0)
    take.pose = {"base": {"body.bend": -0.25}, "keys": [{"time": 1.5, "values": {"hands.grip.r": 0.7}}]}
    other = motion.Take("a.blend", "Scene", "Other", 1, 101, 25.0)
    other.pose = {"base": {"face.jaw": 1.0}, "keys": []}
    take.others = [other]
    again = motion.from_dict(motion.to_dict(take))
    assert again.pose == take.pose and again.others[0].pose == other.pose
    assert motion.from_dict({k: v for k, v in motion.to_dict(take).items() if k != "pose"}).pose == {}     # older takes
    for bad in ({"base": {"hands.grip.l": 9}}, {"base": {"x; y": 1}}, {"base": {"hands.grip.l": float("nan")}},
                {"keys": [{"time": 1, "values": {}}, {"time": 1, "values": {}}]}, {"keys": [{"time": -1, "values": {}}]}):
        data = motion.to_dict(take)
        data["pose"] = bad
        with pytest.raises(ValueError):
            motion.from_dict(data)


def test_the_panel_sets_dials_for_the_chosen_side_and_resets_only_what_it_shows():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QWidget
    from assetloom.ui.animation_rig_panel import RigPanel
    app = QApplication.instance() or QApplication([])
    view = QWidget()
    view.resize(900, 700)
    panel = RigPanel(view)
    sent, began = [], []
    panel.edited.connect(lambda change, done: sent.append((change, done)))
    panel.began.connect(lambda: began.append(1))
    panel.show_values({}, rig.available(G9), G9)
    assert panel.region() == "Hands" and "hands.grip" in panel.shown()
    panel._rows["hands.grip"][0].setValue(70)                           # left is chosen first
    assert sent[-1] == ({"hands.grip.l": 0.7}, True) and began
    panel.side.setCurrentIndex(2)
    panel._hand("Fist")
    assert sent[-1][0]["hands.grip.l"] == sent[-1][0]["hands.grip.r"] == 1.0 and "hands.wrist.l" not in sent[-1][0]
    panel.show_values({"hands.grip.l": 1.0, "body.bend": 0.5}, rig.available(G9), G9)
    panel._reset()
    assert sent[-1][0]["hands.grip.l"] == 0.0 and "body.bend" not in sent[-1][0]      # only the Hands tab
    panel.search.setText("lowerjaw")                                    # by the name of a bone
    assert list(panel.shown()) == ["face.jaw"]
    panel.search.setText("")
    panel.show_values({}, rig.available([n for n in G9 if n != "l_thumb2"]), G9, keys=[1.5])
    panel.side.setCurrentIndex(0)
    assert not panel._rows["hands.thumb"][0].isEnabled() and panel._rows["hands.index"][0].isEnabled()
    assert [a.text() for a in panel.kept_menu.actions()] == ["Go to the pose at 1.50 s", "Remove the pose at 1.50 s"]
    view.deleteLater()
    app.processEvents()


ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSETLOOM_ANIMATION_TEST_BLENDER")


@pytest.mark.skipif(not BLENDER, reason="Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
def test_in_blender_the_dials_do_the_same_on_both_sides_and_on_both_kinds_of_rig():
    import subprocess
    done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                           str(ROOT / "tests/animation_rig_fixture.py")],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert done.returncode == 0 and "RIG CONTROLS OK" in done.stdout, done.stdout + done.stderr


@pytest.mark.skipif(not BLENDER, reason="Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
def test_in_blender_a_thing_is_held_where_its_shape_says_and_follows_the_hand():
    import subprocess
    done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                           str(ROOT / "tests/animation_hold_fixture.py")],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert done.returncode == 0 and "HOLD OK" in done.stdout, done.stdout + done.stderr
