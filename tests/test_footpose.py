"""The files that come with a pose or with shoes."""
import os


def test_the_shape_of_clothing_for_a_pose(tmp_path):
    from assetloom import footpose
    for name in ("Sit.duf", "Sit.M.duf", "Lie.duf", "Lie.Morph.duf", "Run.duf", "!Reset-Pose.duf", "!Reset-Morph.duf"):
        (tmp_path / name).write_text("{}")
    got = {n: os.path.basename(footpose.clothes_for(str(tmp_path / n))) for n in ("Sit.duf", "Lie.duf", "Run.duf", "!Reset-Pose.duf")}
    assert got == {"Sit.duf": "Sit.M.duf", "Lie.duf": "Lie.Morph.duf", "Run.duf": "", "!Reset-Pose.duf": "!Reset-Morph.duf"}
