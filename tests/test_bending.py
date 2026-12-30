"""How the skin bends at the joints (bending.py)."""
import json

import numpy as np

from assetloom import bending, upgrade


def turned(deg, at=(0, 0, 0)):
    return upgrade.about(upgrade.turn((deg, 0, 0)), at)


def test_a_limb_keeps_its_thickness_where_it_bends():
    skin = np.array([[1, 0], [.5, .5], [0, 1]])
    p = np.array([[0, 0, 1.]] * 3)
    r = {"a": np.eye(4), "b": turned(120)}
    far = lambda mix: np.linalg.norm(upgrade.move(p, bending.blend(r, ["a", "b"], skin, mix)), axis=1)
    assert np.allclose(far(1), 1) and np.allclose(far(0), [1, .5, 1]) and np.allclose(far(.5), [1, .75, 1])


def test_points_of_one_bone_go_where_it_goes():
    rng = np.random.default_rng(1)
    for deg in rng.uniform(-179, 179, (20, 3)):
        m = upgrade.about(upgrade.turn(deg), rng.uniform(-50, 50, 3), rng.uniform(-5, 5, 3))
        assert np.allclose(bending.blend({"a": m}, ["a"], np.ones((1, 1)), 1)[0], m[:3], atol=1e-6)


def test_shapes_come_in_with_the_joint(tmp_path):
    here = tmp_path / "Morphs" / "Daz 3D" / "Base Correctives"
    here.mkdir(parents=True)
    f = {"modifier_library": [{"id": "body_cbs_thigh_x90n_l", "channel": {"clamped": True, "min": 0, "max": 1}, "formulas": [
        {"output": "G:#body_cbs_thigh_x90n_l?value", "operations": [
            {"op": "push", "url": "l_thigh:/data/G.dsf#l_thigh?rotation/x"}, {"op": "push", "val": [-90, 1, 0, 0, 0]},
            {"op": "push", "val": [0, 0, 0, 0, 0]}, {"op": "push", "val": 2}, {"op": "spline_tcb"}]},
        {"output": "G:#body_cbs_thigh_x90n_l?value", "stage": "mult", "operations": [
            {"op": "push", "url": "G:/data/body_ctrl_basejointcorrectives.dsf#body_basejointcorrectives?value"}]}],
        "morph": {"vertex_count": 2, "deltas": {"count": 1, "values": [[1, 0, 0, 2]]}}}]}
    (here / "body_cbs_thigh_x90n_l.dsf").write_text(json.dumps(f))
    j = bending.Joints(str(tmp_path / "G.dsf"), {"node_library": [{"id": "l_thigh", "name": "l_thigh", "type": "bone"}]}, 2)
    up = {"l_thigh": "pelvis"}
    for deg, much in ((0, 0), (-45, 1), (-90, 2), (-120, 2), (40, 0)):
        assert np.allclose(j.shape({"l_thigh": turned(deg), "pelvis": np.eye(4)}, up), [[0, 0, 0], [0, 0, much]])
    # only what the joint itself does counts, not the bone above it
    assert not j.shape({"l_thigh": turned(-90), "pelvis": turned(-90)}, up).any()


def test_how_a_figure_mixes_the_two():
    doc = lambda **k: {"modifier_library": [{"skin": {"node": "#G"}, "extra": [{"type": "skin_settings", **k}]}]}
    assert bending.mix_of(doc(blend_mode="BlendLinearDualQuat", blend_weights={"values": [[0, .5], [1, .5]]})) == .5
    assert bending.mix_of(doc(binding_mode="General", general_map_mode="Linear")) == 0 == bending.mix_of({})
