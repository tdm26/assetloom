"""3D models from other people's computers: their pictures are found, and their size is right."""
import os
import subprocess

import pytest
from PIL import Image

from assetloom import nearfiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON = os.path.join(ROOT, "hosts", "blender", "assetloom_bridge")


def _room(tmp_path, wanted):
    """A model in Lab/Lobby, its picture in Lab/Textures."""
    lobby, tex = tmp_path / "Lab" / "Lobby", tmp_path / "Lab" / "Textures"
    lobby.mkdir(parents=True)
    tex.mkdir()
    Image.new("RGB", (16, 16), (220, 20, 20)).save(tex / "wood red.png")
    (lobby / "box.mtl").write_text("newmtl a\nKd 1 1 1\nmap_Kd %s\n" % wanted)
    (lobby / "box.obj").write_text("mtllib box.mtl\nv 0 0 0\nv 90 0 0\nv 90 120 0\nv 0 120 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                                   "usemtl a\nf 1/1 2/2 3/3\nf 1/1 3/3 4/4\n")
    return lobby / "box.obj"


@pytest.mark.parametrize("wanted", ("textures/wood red.png", "C:/Users/maker/Documents/Lab/Textures/wood red.png",
                                    r"..\old\wood red.png", "-s 1.8 0.5 0.5 textures/wood red.png",
                                    "-bm 1.500000 wood red.png"))
def test_a_picture_near_the_model_is_found(tmp_path, wanted):
    obj = _room(tmp_path, wanted)
    want = tmp_path / "Lab" / "Textures" / "wood red.png"
    assert os.path.samefile(nearfiles.near_file(str(obj.parent), wanted), want)


def test_only_the_same_name_and_the_nearest_counts(tmp_path):
    obj = _room(tmp_path, "x")
    assert nearfiles.near_file(str(obj.parent), "wood.png") == "" == nearfiles.near_file(str(obj.parent), "")
    own = obj.parent / "maps" / "wood red.png"
    own.parent.mkdir()
    own.write_bytes(b"x")
    assert os.path.samefile(nearfiles.near_file(str(obj.parent), "Z:/gone/wood red.png"), own)


def test_the_card_shows_the_picture(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("trimesh")
    from assetloom import model_preview
    obj = _room(tmp_path, "C:/Users/maker/Textures/wood red.png")
    a = np.asarray(model_preview.render(str(obj), 100)).astype(int)
    assert (a[..., 0] > a[..., 1] + 80).sum() > 1500


def test_the_add_on_has_the_same_search():
    with open(nearfiles.__file__, encoding="utf-8") as a, open(os.path.join(ADDON, "nearfiles.py"), encoding="utf-8") as b:
        assert a.read() == b.read()


SCRIPT = '''
import sys
sys.path.insert(0, sys.argv[1])
import bpy
from assetloom_bridge import core
obj, blend = sys.argv[2:4]
C = bpy.context
bpy.ops.wm.read_factory_settings(use_empty=True)
said = core.import_model({"id": "a", "name": "box", "primary": obj, "files": [obj]}, C)
o = C.scene.objects[0]
C.view_layer.update()
assert abs(o.dimensions.x - 0.9) < 1e-4 and abs(o.dimensions.y - 1.2) < 1e-4, o.dimensions
assert "100 times smaller" in said and "1 picture found" in said, said
assert all(core._has_file(i) for i in bpy.data.images)
# a scene with a model in a collection, one in no collection, and what is only there for its picture
bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.data.collections.new("Lamp")
C.scene.collection.children.link(col)
def put(name, data, where, at):
    o = bpy.data.objects.new(name, data)
    where.objects.link(o)
    o.location = at
def box():
    m = bpy.data.meshes.new("m")
    m.from_pydata([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 2)], [], [(0, 1, 2), (0, 2, 3)])
    return m
put("foot", box(), col, (0, 0, 0))
put("shade", box(), C.scene.collection, (0, 0, 2))
put("bulb", bpy.data.lights.new("bulb", "POINT"), col, (1, 1, 1))
put("studio", bpy.data.lights.new("studio", "AREA"), col, (9, 9, 9))
put("cam", bpy.data.cameras.new("cam"), C.scene.collection, (1, 1, 1))
bpy.ops.wm.save_as_mainfile(filepath=blend)
bpy.ops.wm.read_factory_settings(use_empty=True)
said = core.import_model({"id": "b", "name": "lamp", "primary": blend, "files": [blend]}, C)
assert sorted(o.name for o in C.scene.objects) == ["bulb", "foot", "shade"], list(C.scene.objects)
assert len(bpy.data.scenes) == 1 and "times smaller" not in said
print("ALL GOOD")
'''


def test_models_in_a_real_blender(tmp_path):
    py = os.environ.get("ASSETLOOM_BPY_PYTHON")
    if not py:
        pytest.skip("set ASSETLOOM_BPY_PYTHON to a Python with the bpy module")
    obj = _room(tmp_path, "C:/Users/maker/Textures/wood red.png")
    (tmp_path / "s.py").write_text(SCRIPT)
    r = subprocess.run([py, str(tmp_path / "s.py"), os.path.dirname(ADDON), str(obj), str(tmp_path / "l.blend")],
                       capture_output=True, text=True, timeout=200)
    assert "ALL GOOD" in r.stdout, r.stdout + r.stderr
