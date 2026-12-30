"""The files that come with a pose or with shoes."""
import os


def test_the_shape_of_clothing_for_a_pose(tmp_path):
    from assetloom import footpose
    for name in ("Sit.duf", "Sit.M.duf", "Lie.duf", "Lie.Morph.duf", "Run.duf", "!Reset-Pose.duf", "!Reset-Morph.duf"):
        (tmp_path / name).write_text("{}")
    got = {n: os.path.basename(footpose.clothes_for(str(tmp_path / n))) for n in ("Sit.duf", "Lie.duf", "Run.duf", "!Reset-Pose.duf")}
    assert got == {"Sit.duf": "Sit.M.duf", "Lie.duf": "Lie.Morph.duf", "Run.duf": "", "!Reset-Pose.duf": "!Reset-Morph.duf"}


def test_the_clothing_a_pose_comes_with(tmp_path):
    import json
    from assetloom import bridge, dazfile, footpose
    from types import SimpleNamespace as NS
    poses = tmp_path / "Outfit" / "Presets" / "Daily"
    poses.mkdir(parents=True)
    for name in ("Sit.duf", "Sit.M.duf", "Run.duf"):
        (poses / name).write_text("{}")
    (tmp_path / "Outfit" / "Dress.duf").write_text(json.dumps({"asset_info": {"type": "wearable"}, "scene": {"nodes": [
        {"url": "/data/V/My%20Dress/Dress.dsf#Dress", "geometries": [{}]}, {"url": "/data/V/My%20Dress/Dress.dsf#hip"}]}}))
    (tmp_path / "Outfit" / "Red.duf").write_text(json.dumps({"asset_info": {"type": "preset_material"}}))
    made = {"/data/v/my dress/dress.dsf"}
    assert footpose.clothes_beside(str(poses / "Sit.duf"), dazfile.load_json) == made
    def job(name):
        return bridge.make_job(NS(id=name, type="daz", subtype="Pose", name=name, primary_path=str(poses / name), files=[], maps={},
                                  formats=[], meta={}, dir=""), "daz")["asset"]
    assert job("Sit.duf")["shape"] == {"file": str(poses / "Sit.M.duf"), "on": sorted(made)} and "shape" not in job("Run.duf")
