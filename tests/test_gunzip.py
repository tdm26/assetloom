"""Packed DAZ files with stray bytes after the packed part, as some makers ship them."""
import gzip
import json

import pytest

from assetloom import classify, dazfile, missing, texfix

DOC = json.dumps({"asset_info": {"type": "preset_pose", "contributor": {"author": "Merlin"}},
                  "x": "/data/Merlin/Axe/axe.dsf#a"}).encode()


def test_spaces_after_the_packed_part(tmp_path):
    f = tmp_path / "Axe Pose.duf"
    f.write_bytes(gzip.compress(DOC) + b" " * 12)
    assert dazfile.read_text(str(f))[0].encode() == DOC
    plain = tmp_path / "Plain.duf"
    plain.write_bytes(DOC)
    assert classify.read_duf_info(str(f)) == classify.read_duf_info(str(plain)) != {}
    assert missing.references(str(f)) == ["data/Merlin/Axe/axe.dsf"]
    assert texfix._read_duf(str(f)) == (DOC.decode(), True)


def test_parts_limits_and_damage(tmp_path):
    two = gzip.compress(b"ab") + gzip.compress(b"cd")
    assert classify.gunzip(two) == b"abcd" and classify.gunzip(two, 3) == b"abc"
    whole = gzip.compress(bytes(range(256)) * 40)
    with pytest.raises(EOFError):
        classify.gunzip(whole[:-30])
    assert classify.gunzip(whole[:200], 50) == bytes(range(50))
    f = tmp_path / "Bad.duf"
    f.write_bytes(b"\x1f\x8b\x08\x00garbage garbage")
    assert classify.read_duf_info(str(f)) == {}
