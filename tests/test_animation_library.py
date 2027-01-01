"""The Animation character cache uses the same DAZ roots as Design and Tailor."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from assetloom import animation_library


def test_animation_job_includes_configured_daz_roots_and_keys_cache_by_them(tmp_path):
    actor_file = tmp_path / "April-v1.duf"
    animation_file = tmp_path / "Walk.duf"
    actor_file.write_text("{}", encoding="utf-8")
    animation_file.write_text("{}", encoding="utf-8")
    actor = SimpleNamespace(name="April-v1", primary_path=str(actor_file))
    row = SimpleNamespace(type="daz", name="Walk", primary_path=str(animation_file))
    index = object()
    root_a, root_b = tmp_path / "Library A", tmp_path / "Library B"
    root_a.mkdir()
    root_b.mkdir()

    with patch.object(animation_library.services, "daz_roots", return_value=[str(root_a)]):
        first = animation_library.job(index, row, actor)
    with patch.object(animation_library.services, "daz_roots", return_value=[str(root_b)]):
        second = animation_library.job(index, row, actor)

    assert str(root_a).replace("\\", "/") in first["dirs"]
    assert str(root_b).replace("\\", "/") in second["dirs"]
    assert first["plain"] != second["plain"]
    assert first["scene"] != second["scene"]


def test_saved_design_dials_replace_the_character_and_scene_cache(tmp_path):
    path = tmp_path / "April.duf"
    path.write_text("{}")
    actor = SimpleNamespace(name="April", primary_path=str(path))
    row = SimpleNamespace(type="daz", name="Walk", primary_path=str(path))
    settings = {"model_graft_morphs": {}}
    with patch.object(animation_library.services, "daz_roots", return_value=[]), patch.object(
            animation_library.config, "load", return_value=settings):
        before = animation_library.job(None, row, actor)
        settings["model_graft_morphs"][animation_library.os.path.normcase(str(path))] = {"shape#dial": 0.0}
        after = animation_library.job(None, row, actor)
    assert after["design_dials"] == {"shape#dial": 0.0}
    assert all(before[k] != after[k] for k in ("plain", "stand", "scene"))


def test_refresh_resolves_saved_rig_and_preserves_cast_and_dials(tmp_path):
    import os
    from assetloom import animation_take as motion
    source = tmp_path / "April-v1.duf"
    source.write_text("{}")
    key = os.path.normcase(str(source))
    settings = {"model_graft_morphs": {key: {"shape#dial": 0.0}}}
    take = motion.Take("saved.blend", "Scene", "April.001", 40, 160, 30)
    take.cues.append(motion.Cue("hold", .5, .4, "Pause"))
    original = motion.to_dict(take)
    with patch.object(animation_library, "models", return_value=[str(source)]), patch.object(
            animation_library.services, "daz_roots", return_value=[]), patch.object(
            animation_library, "has_design", return_value=True):
        packet = animation_library.refresh_model(None, take, settings)
    assert packet["character"] == str(source)
    assert packet["rig"] == "April.001"
    assert packet["design_dials"] == {"shape#dial": 0.0}
    assert original == motion.to_dict(take)


def test_refresh_skips_ambiguous_saved_characters():
    take = SimpleNamespace(rig="April", others=[])
    with patch.object(animation_library, "models", return_value=["April-v1.duf", "April-v2.duf"]):
        assert animation_library.refresh_model(None, take, {}) is None
