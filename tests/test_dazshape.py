"""The shape of a DAZ character from its files (hosts/blender/assetloom_bridge/dazshape.py)."""
import importlib.util
import os

P = os.path.join(os.path.dirname(__file__), "..", "hosts", "blender", "assetloom_bridge", "dazshape.py")
spec = importlib.util.spec_from_file_location("dazshape", P)
ds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ds)

FIG = "/data/V/Fig/Fig.dsf"
M = "/data/V/Fig/Morphs/X/"


def link(out, src, factor, **kw):
    return dict({"output": out, "operations": [{"op": "push", "url": src}, {"op": "push", "val": factor},
                                               {"op": "mult"}]}, **kw)


def morph(name, x, count=10, formulas=()):
    return {"id": name, "formulas": list(formulas), "morph": {
        "vertex_count": count, "deltas": {"count": 1, "values": [[3, x, 0, 0]]}}}


def files():
    full = {"id": "Full-0x1a", "formulas": [
        link("Fig:%sHead.dsf#Head?value" % M, "Fig:#Full-0x1a?value", 1),
        link("Fig:#Body-0x2b?value", "Fig:#Full-0x1a?value", 0.5),          # its file is left out
        link("Fig:%s#Fig?scale/general" % FIG, "Fig:#Full-0x1a?value", -0.1),
        link("Fig:%s#Fig?translation/y" % FIG, "Fig:#Full-0x1a?value", 2),
        {"output": "Fig:%sHead.dsf#Head?value" % M, "operations": [
            {"op": "push", "url": "Fig:#x?rotation/x"}, {"op": "push", "val": [1, 2]}, {"op": "spline_tcb"}]}]}
    head = morph("Head", 1.0, formulas=[link("neck:%s#neck?center_point/y" % FIG, "Fig:#Head?value", 3)])
    return {M + "Full.dsf": [full], M + "Head.dsf": [head], M + "Body.dsf": [morph("Body-0x2b", 4.0)],
            M + "Other.dsf": [morph("Other", 9.0, count=99)], "/data/V/Eyes/Morphs/X/Head.dsf": [morph("Head", 7.0)]}


def read(url):
    got = files().get(url)
    return {"modifier_library": got} if got else None


def scene(*dials):
    return {"scene": {"modifiers": [{"url": u.replace(" ", "%20"), "channel": {"current_value": v}} for u, v in dials]}}


def test_one_dial_brings_everything_it_turns():
    s = ds.character_shape(scene((M + "Full.dsf#Full-0x1a", 1), (M + "Other.dsf#Other", 1),
                                 ("/data/V/Shirt/Morphs/S.dsf#S", 1), (M + "Gone.dsf#Gone", 1)), FIG, read, 10)
    assert s["moves"] == {3: [3.0, 0.0, 0.0]}                    # head 1 * 1 + body 4 * 0.5; not the other mesh's
    assert abs(s["scale"] - 0.9) < 1e-9 and s["place"] == [0, 2, 0] and s["bones"] == {"neck": [0, 3, 0]}
    assert s["missing"] == [M + "Gone.dsf"]
    assert ds.part_shape("/data/V/Eyes/Eyes.dsf", FIG, s["dials"], read, 10) == {3: [7.0, 0.0, 0.0]}
    assert ds.part_shape("/data/V/Mouth/Mouth.dsf", FIG, s["dials"], read, 10) == {}


def test_plain_figure_and_half_a_dial():
    s = ds.character_shape(scene(), FIG, read, 10)
    assert not s["moves"] and not s["bones"] and s["scale"] == 1
    s = ds.character_shape(scene((M + "Full.dsf#Full-0x1a", 0.5)), FIG, read, 10)
    assert s["moves"] == {3: [1.5, 0.0, 0.0]} and s["place"] == [0, 1, 0]


def test_a_morph_for_an_attached_graft_is_preserved_for_its_own_mesh():
    graft = M + "PalaceShape.dsf"
    doc = scene((graft + "#PalaceShape", 1.0), (M + "Body.dsf#Body-0x2b", 0.5))

    def read_graft(path):
        if path == graft:
            return {"modifier_library": [morph("PalaceShape", 8.0, count=20)]}
        return read(path)

    s = ds.character_shape(doc, FIG, read_graft, 10)
    assert s["moves"] == {3: [2.0, 0.0, 0.0]}
    assert s["preserve"] == {(graft, "PalaceShape")}


def test_a_graft_auto_follow_controller_is_not_zeroed_as_a_body_morph():
    controller = M + "PalaceController.dsf"
    doc = scene((controller + "#PalaceController-0x1", 1.1))

    def read_controller(path):
        if path == controller:
            return {"modifier_library": [{"id": "PalaceController-0x1", "channel": {"value": 0.0}}]}
        return read(path)

    s = ds.character_shape(doc, FIG, read_controller, 10)
    assert not s["moves"]
    assert s["preserve"] == {(controller, "PalaceController-0x1")}


def test_geografts_are_not_sent_through_regular_addon_shape_fit():
    graft_path = "/data/V/Palace/Palace.dsf"
    plain_path = "/data/V/Eyes/Eyes.dsf"

    def read_geometry(path):
        if path == graft_path:
            return {"geometry_library": [{"graft": {"vertex_pairs": {"values": [[0, 0]]}}}]}
        if path == plain_path:
            return {"geometry_library": [{"vertices": {"count": 12}}]}
        return None

    assert ds.is_graft(graft_path, read_geometry)
    assert not ds.is_graft(plain_path, read_geometry)


def test_dials_of_a_preset_and_the_files_they_need():
    def turn(url, *values):
        return {"url": url, "keys": [[i, v] for i, v in enumerate(values)]}
    doc = {"scene": {"animations": [
        turn("name://@selection#facs%20ctrl_Smile:?value/value", 0.5), turn("name://@selection#Zero:?value/value", 0),
        turn("name://@selection/head:?rotation/x/value", 9), turn("Genesis9:/data/x.dsf#Blink:?value/value", 0, -1, 0)]}}
    assert ds.preset_dials(doc) == {"facs ctrl_Smile": 0.5, "Blink": -1}
    lib = {"/m/Smile.dsf": ["/m/Left.dsf#Left?value", "/m/gone.dsf#x?value", "#jaw?rotation/x"],
           "/m/Left.dsf": ["/m/Smile.dsf#Smile?value"]}

    def read(path):
        return {"modifier_library": [{"formulas": [{"output": "G9:" + o} for o in lib[path]]}]}
    assert ds.needs(["/m/Smile.dsf"], read, lambda f: f if f in lib else "") == ["/m/Left.dsf", "/m/Smile.dsf"]


def test_a_preset_that_takes_shapes_back_to_zero():
    doc = {"scene": {"animations": [{"url": "name://@selection#Sit.M:?value/value", "keys": [[0, 1]]},
                                    {"url": "name://@selection#Bend.M:?value/value", "keys": [[0, 0]]}]}}
    assert ds.preset_dials(doc) == {"Sit.M": 1} and ds.preset_dials(doc, zeros=True) == {"Sit.M": 1, "Bend.M": 0}
