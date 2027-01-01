"""Run inside Blender by test_animation_wear: what no name tells about, as it can be added to the library at any time, is known by where it is and how
it is made, and comes off whole."""
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve()
source = (HERE.parent / "animation_dress_fixture.py").read_text(encoding="utf-8")
exec(compile(source[:source.index('made = {"Shirt"')], "animation_dress_fixture.py", "exec"))        # the figure, and `worn` to dress it
sys.path.insert(0, str(HERE.parents[1] / "hosts" / "blender"))
import animation_doll as doll  # noqa: E402
import animation_wear as wear  # noqa: E402

shin = lambda s, x, low, high, wide: ((x, 0, low), (x, 0, high), wide, wide, f"{s}Shin")      # noqa: E731
made = {
    "Q1": ("necklace", worn("Q1", ((0, 0, 1.47), (0, 0, 1.50), .07, .07, "chestUpper"))),
    "Q2": ("belt", worn("Q2", ((0, 0, 1.03), (0, 0, 1.08), .18, .12, "hip"))),
    "Q3": ("stockings", worn("Q3", *[((x, 0, .12), (x, 0, .48), .07, .07, f"{s}Shin") for s, x in (("l", .09), ("r", -.09))])),
    "Q4": ("cuffs", worn("Q4", (*BONES["lForearmBend"][:2], .05, .05, "lForearmBend"))),
    "Q5": ("accessory", worn("Q5", ((.085, 0, 1.58), (.085, 0, 1.60), .006, .006, "head"), ((-.085, 0, 1.58), (-.085, 0, 1.60), .006, .006, "head"))),
    "Q6": ("piece", worn("Q6", ((.08, -.11, 1.33), (.08, -.11, 1.36), .02, .004, "chestUpper"))),
    "Q7": ("shoes", worn("Q7", ((.09, -.05, 0), (.09, -.02, .14), .055, .105, "lFoot"))),              # only one of them
    "Q8 Backpack": ("jacket", worn("Q8 Backpack", ((0, .19, 1.05), (0, .19, 1.42), .12, .06, "chestUpper"), ((.13, .02, 1.1), (.13, .02, 1.44), .02, .13, "chestUpper"),
                                   ((-.13, .02, 1.1), (-.13, .02, 1.44), .02, .13, "chestUpper"))),
    "Q9": ("underwear", worn("Q9", trunk(.9, 1.0, .005, "hip")))}
made["Q9"][1]["assetloom_type"] = "Follower/Wardrobe/Underwear/Bottom"
for _, obj in made.values():
    obj["assetloom_worn"] = obj.name
fringe, loose = worn("Hair Fringe", ((0, 0, 1.6), (0, 0, 1.78), .09, .1, "head")), worn("Q0", ((0, 0, 1.2), (0, 0, 1.25), .18, .12, "chestUpper"))
fringe["assetloom_worn"] = "Bangs"
layer.update()

wardrobe = Wardrobe(scene, layer)
about = {one["name"]: one for one in wardrobe.about()}
assert {name: one["kind"] for name, one in about.items()} == {name: kind for name, (kind, _) in made.items()}, about       # not the hair, nor what the scene came with
assert [name for name, one in about.items() if "no" in one] == ["Q9"] and len(about["Q9"]["no"]) > 10, "a way off, or a reason"
assert all(obj[wear.WAY].endswith(" 1") for name, (kind, obj) in made.items() if name not in ("Q9", "Q8 Backpack")), "what was tried is kept"
face = -math.pi / 2
for (_, name), piece in wardrobe.pieces.items():
    long, hand = doll.WEAR_LONG.get(f"{piece.kind}-over", piece.long), np.array((-.3, -.3, 1.1))
    piece.bind((0.0, -1.0))
    home, before = piece.bound["points"], None
    for step in range(int(long * 30) + 1):
        now = piece.bent(piece.coming_off(step / 30, hand, face)[0])
        gone = np.zeros(1) if before is None else np.abs(now - before).max(1)
        assert np.isfinite(now).all() and np.percentile(gone, 95) < 0.25, (name, step / 30, np.percentile(gone, 95))
        if before is None:
            assert np.percentile(np.abs(now - home).max(1), 90) < 0.03, (name, "still as it was worn")
        before = now
    assert np.linalg.norm(before - hand, axis=1).min() < 0.15, (name, "is in the hand then", before.min(0), before.max(0))
    lies = piece.bent(piece.lies((2.0, 3.0, 0.0), 0.0))
    assert abs(lies[:, 2].min()) < 0.03 and np.ptp(lies[:, 2]) * piece.flat < 0.35 and np.abs(lies[:, :2].mean(0) - (2.0, 3.0)).max() < 0.5, (name, lies.min(0), lies.max(0))

# one that gets torn in its own way: another one is found for it, and is known when the scene is opened again
wardrobe.remove()
assert not [obj for obj in bpy.data.objects if wear.COPY in obj], "nothing of it is left"
belt = made["Q2"][1]
del belt[wear.WAY]
import animation_worn  # noqa: E402
tried, whole = [], animation_worn.trial
animation_worn.trial = lambda piece, way: tried.append(piece.kind) or piece.kind != "belt" and whole(piece, way)
wardrobe = Wardrobe(scene, layer)
assert wardrobe.pieces["April", "Q2"].kind == "skirt" and tried == ["belt", "skirt"] and belt[wear.WAY] == "belt 2", (tried, belt[wear.WAY])
wardrobe.remove()
tried.clear()
wardrobe = Wardrobe(scene, layer)
assert wardrobe.pieces["April", "Q2"].kind == "skirt" and not tried
wardrobe.remove()
animation_worn.trial = lambda piece, way: False
del belt[wear.WAY]
assert next(one for one in Wardrobe(scene, layer).about() if one["name"] == "Q2")["no"].startswith("comes apart"), "nothing is offered that does not work"
print("WORN OK")
