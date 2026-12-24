"""The add-on's dazlook.py: a preset that changes one value is laid over the look an item has."""
import importlib.util
import json
import os

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "blender",
                    "assetloom_bridge", "dazlook.py")
spec = importlib.util.spec_from_file_location("dazlook", FILE)
dl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dl)

BASE = {"scene": {
    "nodes": [{"id": "Top", "url": "/data/V/Top.dsf#Top", "geometries": [{"id": "T-1", "url": "/data/V/Top.dsf#T"}]},
              {"id": "Pants", "url": "/data/V/My%20Pants.dsf#P", "geometries": [{"id": "P-1", "url": "/data/V/My%20Pants.dsf#P"}]}],
    "materials": [{"id": "Cloth-1", "groups": ["Cloth"], "geometry": "#T-1", "url": "/data/V/Top.dsf#Cloth"},
                  {"id": "Cloth-2", "groups": ["Cloth"], "geometry": "#P-1", "url": "#pants%20mat"}]},
        "material_library": [{"id": "pants mat", "diffuse": {"channel": {"image": "#weave"}}}],
        "image_library": [{"id": "weave", "map": [{"url": "/Runtime/weave.jpg"}]}]}


def color(value, surface="Cloth", kind="preset_material"):
    return {"asset_info": {"type": kind}, "scene": {"animations": [
        {"url": "name://@selection#materials%s:?diffuse/value" % (surface and "/" + surface), "keys": [[0, value]]}]}}


def test_change_on_top_of_the_right_piece():
    assert dl.loads(BASE) == {"/data/v/top.dsf", "/data/v/my pants.dsf"}
    assert dl.partial(color(1)) == {"cloth"} and dl.partial(BASE) == set()
    pants = dl.for_mesh(BASE, "/data/v/my pants.dsf")
    full, unknown = dl.merged([(pants, None), (color(1), None), (color(2), None)], {"cloth": "Cloth"})
    mat, = full["scene"]["materials"]
    lib, = full["material_library"]
    assert unknown == [] and mat["groups"] == ["Cloth"] and mat["url"] == "#L0%20pants%20mat"
    assert lib["id"] == "L0 pants mat" and lib["diffuse"]["channel"]["image"] == "#L0%20weave"
    assert full["image_library"][0]["id"] == "L0 weave"
    assert [a["keys"][0][1] for a in full["scene"]["animations"]] == [1, 2]
    assert BASE["material_library"][0]["id"] == "pants mat"


def test_a_shader_takes_the_surface_it_is_put_on_and_a_later_full_look_starts_again():
    wool = {**color(3, "", "preset_shader"), "material_library": [{"id": "m"}]}
    wool["scene"]["materials"] = [{"url": "#m"}]
    layers = [(BASE, None), (color(1), None), (wool, {"cloth"})]
    full, _ = dl.merged(layers, {"cloth": "Cloth", "trim": "Trim"})
    assert [m["url"] for m in full["scene"]["materials"]] == ["#L2%20m"]
    assert [(a["url"], a["keys"][0][1]) for a in full["scene"]["animations"]] == [
        ("name://@selection#materials/Cloth:?diffuse/value", 3)]
    assert _ == ["Trim"]


def layered(*urls, what="diffuse/image"):
    doc = color(0, kind="preset_layered_image")
    doc["scene"]["animations"] = [{"url": "name://@selection#materials/Cloth:?" + what, "keys": [[0, "#p%201"]]}]
    doc["image_library"] = [{"id": "p 1", "map_size": [4, 4], "map": [{"url": u} for u in urls]}]
    return doc


def pictures(full):
    a = full["scene"]["animations"][-1]
    image, = [i for i in full["image_library"] if "#" + i["id"].replace(" ", "%20") == a["keys"][0][1]]
    return [m["url"] for m in image["map"]]


def test_make_up_goes_on_the_skin_the_character_has():
    pants = dl.for_mesh(BASE, "/data/v/my pants.dsf")
    lips, scar = layered("/white.png", "/lips.png"), layered("/other skin.jpg", "/scar.png")
    full, unknown = dl.merged([(pants, None), (lips, None), (scar, None)], {"cloth": "Cloth"})
    assert unknown == [] and pictures(full) == ["/Runtime/weave.jpg", "/lips.png", "/scar.png"]
    # one picture and no layers: a new skin
    assert pictures(dl.merged([(pants, None), (layered("/new.jpg"), None)], {"cloth": "Cloth"})[0]) == ["/new.jpg"]
    # the picture is written as a path, in the material itself and in a channel of the shader
    what = "extra/studio_material_channels/channels/Translucency%20Color/image"
    own = {"scene": {"materials": [{"groups": ["Cloth"], "extra": [{"type": "studio_material_channels", "channels": [
        {"channel": {"id": "Translucency Color", "image_file": "/sss.jpg"}}]}]}]}}
    assert pictures(dl.merged([(own, None), (layered("/w.png", "/l.png", what=what), None)], {"cloth": "Cloth"})[0]) == \
        ["/sss.jpg", "/l.png"]
    # nothing known about the channel: the file stays as it is
    assert pictures(dl.merged([(own, None), (lips, None)], {"cloth": "Cloth"})[0]) == ["/white.png", "/lips.png"]


def test_the_note_on_a_mesh():
    layers = [("E:\\a.duf", None), ("E:\\b.duf", {"cloth"})]
    assert dl.remembered(dl.note(layers)) == layers
    assert dl.remembered(None) == dl.remembered("{") == dl.remembered(json.dumps([1])) == []
    assert dl.plain("/LI%20Stick-1") == "li stick"
