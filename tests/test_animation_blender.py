"""Opt-in end-to-end test using a private Blender 5 background process."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from assetloom.animation_take import Cue, MotionClip, Reaction, Recovery, STUMBLE_DURATION, Take, to_dict


ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSETLOOM_ANIMATION_TEST_BLENDER")
PREFIX = "ASSETLOOM_ANIMATION "


@unittest.skipUnless(BLENDER, "Set ASSETLOOM_ANIMATION_TEST_BLENDER to Blender 5 to run the host integration test.")
class BlenderAnimationTests(unittest.TestCase):
    def fixture(self, path, *options):
        generated = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                                    str(ROOT / "tests/animation_blender_fixture.py"), "--", *options, str(path)],
                                   capture_output=True, encoding="utf-8", errors="replace", timeout=45)
        self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)

    def worker(self, source, buffer, *commands):
        requests = [{"command": "select", "serial": 1}, *commands, {"command": "close", "serial": 99}]
        args = [BLENDER, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                "--python", str(ROOT / "hosts/blender/animation_worker.py"), "--", str(source),
                str(ROOT / "assetloom/animation_take.py"), str(buffer)]
        result = subprocess.run(args, input="\n".join(json.dumps(req) for req in requests) + "\n",
                                capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        packets = [json.loads(line[len(PREFIX):]) for line in result.stdout.splitlines() if line.startswith(PREFIX)]
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse([item for item in packets if item["kind"] == "error"], result.stderr)
        return {packet["serial"]: packet for packet in packets if packet["kind"] != "progress"}

    def test_temporary_clip_returns_to_the_source_with_ground_travel(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "Reaction scene.blend")
            destination = Path(directory, "Reaction take.blend")
            buffer = Path(directory, "frame.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source, "REACTION")
            signature = hashlib.sha256(source.read_bytes()).hexdigest()
            take = Take(str(source), "Scene", "Actor", 1, 33, 24)
            clip = MotionClip("Fixture Reaction", "OBActor", 1, 33)
            take.cues.append(Cue("reaction", 0.375, 1.0, "Catch", clip=clip, reaction=Reaction(True, True)))

            def at(serial, position, use_reaction=True):
                frame, controls = take.sample(position)
                return {"command": "frame", "serial": serial, "frame": frame, "controls": controls,
                        "clock": take.playback_time(position), "clips": take.clip_plan(position) if use_reaction else []}

            middle, end, after = 0.875, 1.375, 1.625
            packets = self.worker(source, buffer, at(2, middle), at(3, middle, False), at(4, end - 0.001), at(5, end),
                                  at(6, after), at(7, after, False),
                                  {"command": "export", "serial": 8, "path": str(destination), "take": to_dict(take)})
            def pelvis(index):
                return packets[index]["handles"]["pelvis"]
            self.assertGreater(pelvis(2)[1] - pelvis(3)[1], 0.20)
            self.assertLess(math.dist(pelvis(4), pelvis(5)), 0.005)
            for role in packets[6]["handles"]:
                active, underlying = packets[6]["handles"][role], packets[7]["handles"][role]
                self.assertAlmostEqual(active[0], underlying[0], places=4, msg=role)
                self.assertAlmostEqual(active[1], underlying[1], places=4, msg=role)
                self.assertAlmostEqual(active[2] - underlying[2], -0.4, places=4, msg=role)
            reopened = self.worker(destination, buffer, {"command": "frame", "serial": 2, "frame": 1 + 24 * middle},
                                   {"command": "frame", "serial": 3, "frame": 1 + 24 * after})
            for baked, preview in ((2, 2), (3, 6)):
                for role in packets[preview]["handles"]:
                    self.assertLess(math.dist(packets[preview]["handles"][role], reopened[baked]["handles"][role]), 1e-4, role)
            take.cues[0].reaction = Reaction(False, False)
            returned = self.worker(source, buffer, at(2, after), at(3, after, False))
            self.assertEqual(returned[2]["handles"], returned[3]["handles"])
            take.cues[0].reaction = Reaction(False, True, True)
            upper = self.worker(source, buffer, at(2, middle), at(3, middle, False))
            for role in ("pelvis", "foot_l", "foot_r"):
                self.assertEqual(upper[2]["handles"][role], upper[3]["handles"][role])
            self.assertGreater(math.dist(upper[2]["handles"]["head"], upper[3]["handles"]["head"]), 0.04)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), signature)

    def test_rock_pull_and_longer_motion_match_the_saved_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "Scene.blend")
            destination = Path(directory, "Live.blend")
            buffer = Path(directory, "frame.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source)
            signature = hashlib.sha256(source.read_bytes()).hexdigest()
            take = Take(str(source), "Scene", "Actor", 1, 33, 24)
            plain = to_dict(take)
            rock = Cue("rock", 0.0, 0.6, "Rock", live={"place": [-0.4, -0.1, 0.0], "size": 0.26})
            take.cues += [rock, Cue("hold", 0.2, 0.3, "Wait"), Cue("extend", 0.0, 2.0, "Keep going"),
                          Cue("pin", 0.1, 0.8, "Brace", "hand_r", live={"place": [0.35, -0.1, 1.15]}),
                          Cue("grab", 0.25, 0.4, "Pull", "hand_l", points=[(0.0, (0, 0, 0)), (0.2, (0.05, -0.05, 0.12))])]
            frame = {"command": "frame"}
            pull = {"role": "head", "kind": "grab", "value": [0.1, 0, 0]}
            packets = self.worker(source, buffer,
                                  {**frame, "serial": 2, "time": 0.5, "take": plain},
                                  {**frame, "serial": 3, "frame": 13},
                                  {**frame, "serial": 4, "time": 0.5, "take": to_dict(take)},
                                  {**frame, "serial": 5, "time": 0.5, "draft": pull},
                                  {**frame, "serial": 6, "time": 2.0},
                                  {"command": "export", "serial": 7, "path": str(destination), "take": to_dict(take)},
                                  {"command": "spot", "serial": 8, "time": 0.1, "size": 0.07, "take": plain},
                                  {**frame, "serial": 9, "time": 0.5})
            self.assertEqual(packets[1]["missing"], [])
            self.assertEqual(packets[2]["handles"], packets[3]["handles"])
            self.assertEqual(packets[2]["handles"], packets[9]["handles"])
            self.assertIn(f"rock:{rock.id}", packets[4]["handles"])
            self.assertIn(f"rock:{rock.id}", packets[9]["removed"])
            self.assertGreater(packets[4]["duration"], packets[2]["duration"] + 2.0)
            self.assertIsNotNone(packets[4]["times"][rock.id])
            self.assertGreater(math.dist(packets[4]["handles"]["head"], packets[5]["handles"]["head"]), 0.05)
            self.assertEqual(len(packets[8]["place"]), 3)
            reopened = self.worker(destination, buffer, {**frame, "serial": 2, "frame": 13}, {**frame, "serial": 3, "frame": 49})
            self.assertIn("AssetLoom rock", reopened[1]["props"])
            for live, saved in ((4, 2), (6, 3)):
                for role, place in reopened[saved]["handles"].items():
                    self.assertLess(math.dist(packets[live]["handles"][role], place), 5e-4, role)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), signature)

    def test_a_part_that_is_cut_out_goes_over_softly_also_in_the_saved_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source, destination, buffer = Path(directory, "Scene.blend"), Path(directory, "Cut.blend"), Path(directory, "frame.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source)
            take = Take(str(source), "Scene", "Actor", 1, 33, 24)
            plain = to_dict(take)
            take.cuts = [{"from": 0.25, "to": 0.75, "on": True}]
            frame = {"command": "frame"}
            packets = self.worker(source, buffer,
                                  {**frame, "serial": 2, "time": 0.75, "take": plain},
                                  {**frame, "serial": 3, "time": 0.25 - 1 / 24, "take": to_dict(take)},
                                  {**frame, "serial": 4, "time": 0.25},
                                  {**frame, "serial": 5, "time": 0.625},
                                  {"command": "export", "serial": 6, "path": str(destination), "take": to_dict(take)})

            def head(packet):
                return [a - b for a, b in zip(packet["handles"]["head"], packet["handles"]["pelvis"])]
            hard = math.dist(head(packets[2]), head(packets[3]))        # what the cut alone would do to the pose
            self.assertGreater(hard, 0.01)
            self.assertLess(math.dist(head(packets[4]), head(packets[3])), 0.35 * hard)
            up = {n: packets[n]["handles"]["pelvis"][1] for n in (2, 3, 4)}     # the hips come from the height they had
            self.assertLessEqual(abs(up[4] - up[3]), 0.35 * abs(up[2] - up[3]) + 1e-3)
            reopened = self.worker(destination, buffer, {**frame, "serial": 2, "frame": 7}, {**frame, "serial": 3, "frame": 16})
            for live, saved in ((4, 2), (5, 3)):
                for role, place in reopened[saved]["handles"].items():
                    self.assertLess(math.dist(packets[live]["handles"][role], place), 5e-4, role)

    def test_the_worlds_assetloom_builds_are_as_big_as_the_character_needs(self):
        found = {}
        for height in (1.72, 0.86):
            done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                                   str(ROOT / "tests/world_fixture.py"), "--", str(height)],
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=90)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            found[height] = json.loads(next(line for line in done.stdout.splitlines() if line.startswith("WORLDS "))[7:])
        full, half = found[1.72], found[0.86]
        place = full.pop("set")
        half.pop("set")
        # in a set of the library, what has a back or is called a seat can be sat on, not a crate or a bin
        (name, mid, front, seat, floor), = place["seats"]
        self.assertEqual((name, place["world"]), ("Park Bench", False))
        self.assertAlmostEqual(mid[0], 2.25, delta=0.01)
        self.assertAlmostEqual(abs(front), math.pi, delta=0.01)             # its back is at +X
        self.assertAlmostEqual(seat, 0.45, delta=0.02)
        self.assertAlmostEqual(floor, 0.0, delta=0.01)
        self.assertEqual([seat[0] for seat in full["room"]["seats"]], ["sofa", "chair", "chair"])
        self.assertEqual(len(full["park"]["seats"]), 5)
        self.assertAlmostEqual(half["room"]["seats"][0][3], 0.21, delta=0.005)     # half as high for half the height
        self.assertEqual(set(full), {"street", "park", "room", "court"})
        for key, world in full.items():
            self.assertEqual((world["world"], world["at"]), (key, [2.0, -3.0]))
            self.assertEqual(world["second"], world["name"] + " 2")          # a second one beside the first
            self.assertTrue(world["colours"] and world["parts"] >= 5 and world["polygons"] < 60_000, world)
            self.assertLess(abs(world["low"]) , 0.45)                           # the ground is where the feet are
            self.assertAlmostEqual(half[key]["wide"], world["wide"] / 2, delta=0.02 * world["wide"])     # half as big for half the height
        self.assertAlmostEqual(full["street"]["door"], 2.03, delta=0.01)        # a door somebody of 1.72 m walks through
        self.assertAlmostEqual(full["room"]["door"], 2.03, delta=0.01)
        self.assertAlmostEqual(half["room"]["door"], 1.015, delta=0.01)
        self.assertAlmostEqual(full["room"]["high"], 2.5, delta=0.01)
        self.assertGreater(full["court"]["high"], 3.05)

    def test_things_that_share_a_texture_get_the_colour_of_their_own_part_of_it(self):
        done = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                               str(ROOT / "tests/colour_fixture.py")],
                              capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        found = json.loads(next(line for line in done.stdout.splitlines() if line.startswith("COLOURS "))[8:])
        near = lambda name, colour: all(abs(a - b) < 0.02 for a, b in zip(found[name], colour)) and len(found[name]) == 3
        self.assertEqual(found["done"], 6)                              # the empty has none
        self.assertTrue(near("left", (1, 0, 0)) and near("right", (0, 1, 0)), found)         # one sheet, two colours
        self.assertTrue(near("both", (0.735, 0.735, 0)), found)       # half of the light, as a screen shows it
        self.assertTrue(near("plain", (0, 0, 1)), found)                # no texture: the colour of the surface
        self.assertTrue(near("dark", (0.735, 0, 0)), found)               # a texture under a tint
        self.assertTrue(near("lost", (0.485, 0.584, 0.665)), found)           # no file: the colour of the material
        self.assertEqual(found["images"], 2)                            # nothing is left behind in the file
        # what is painted from one texture is shown with it: a point for each place it has in the texture
        self.assertEqual(found["pictures"]["left"], [found["sheet"], ""])
        self.assertIsNone(found["pictures"]["plain"])
        self.assertIsNone(found["pictures"]["lost"])
        cube, plain = found["shown"]["Cube"], found["shown"]["plain"]
        # painted from more than one surface: each stretch of it comes with its own texture, the rest keeps its colour
        self.assertTrue(cube["uv"])
        self.assertEqual(found["tints"]["dark"], [[found["sheet"], "", [0.5, 0.5, 0.5]]])     # the tint comes with its texture
        self.assertEqual(found["tints"]["left"], [[found["sheet"], "", [1.0, 1.0, 1.0]]])
        self.assertEqual(sorted((one["picture"], one["count"]) for one in cube["groups"]), [("", 6), (found["sheet"], 30)])
        self.assertEqual(sorted(one["start"] for one in cube["groups"]), sorted((0, min(one["count"] for one in cube["groups"]))) if cube["groups"][0]["picture"] == "" else [0, 30])
        self.assertGreater(cube["count"], 8)                            # the 8 corners, once for each side they are on
        self.assertEqual(cube["bytes"], [cube["count"] * 12, cube["count"] * 12, cube["index"] * 4, cube["count"] * 8])
        self.assertEqual(cube["again"], [True, cube["count"], [cube["count"] * 12, cube["count"] * 12, 0, 0]])
        self.assertFalse(plain["uv"])
        self.assertGreater(found["shown"]["fine"]["faces"], found["shown"]["fine"]["has"] * 8)
        self.assertEqual(plain["bytes"][3], 0)

    def test_two_characters_play_at_once_and_hug_in_the_saved_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source, both = Path(directory, "Scene.blend"), Path(directory, "Both.blend")
            destination, buffer = Path(directory, "Copy.blend"), Path(directory, "frame.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source)
            job = Path(directory, "job.json")
            job.write_text(json.dumps({"base": str(source), "scene": str(source), "together": str(both), "number": 1,
                                       "figure": "Friend"}), encoding="utf-8")
            made = subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "1", "--python",
                                   str(ROOT / "hosts/blender/animation_library.py"), "--", str(job)],
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=45)
            self.assertIn('"done"', made.stdout, made.stdout + made.stderr)
            take = Take(str(both), "Scene", "Actor", 1, 33, 24)
            take.others = [Take(str(both), "Scene", "Friend", 1, 33, 24)]
            plain = to_dict(take)
            live = {"act": "hug", "with": "Friend", "place": [0.6, 0.0, 0.0], "line": 0.0}
            take.cues.append(Cue("meet", 0.2, 1.8, "Hug", live=live))
            take.pair()
            frame = {"command": "frame"}
            packets = self.worker(both, buffer,
                                  {**frame, "serial": 2, "time": 0.0, "take": plain}, {**frame, "serial": 3, "time": 1.0},
                                  {"command": "meet", "serial": 4, "with": "Friend", "time": 0.3},
                                  {**frame, "serial": 5, "time": 1.0, "take": to_dict(take)},
                                  {"command": "export", "serial": 6, "path": str(destination), "take": to_dict(take)})
            self.assertEqual({one["rig"] for one in packets[1]["cast"]}, {"Actor", "Friend"})
            for name in ("actor:Friend", "pelvis"):         # both move
                self.assertGreater(math.dist(packets[2]["handles"][name], packets[3]["handles"][name]), 0.3)
            self.assertEqual(len(packets[4]["place"]), 3)
            self.assertGreater(packets[5]["duration"], packets[3]["duration"] + 1.5)
            fps, end = 24, packets[5]["duration"]
            times = [k / fps for k in range(0, int(end * fps), 6)]
            seen = self.worker(both, buffer, {**frame, "serial": 2, "time": times[0], "take": to_dict(take)},
                               *({**frame, "serial": 3 + k, "time": t} for k, t in enumerate(times[1:])))
            hugs = min(range(len(times)), key=lambda k: math.dist(seen[2 + k]["handles"]["head"], seen[2 + k]["handles"]["actor:Friend"]))
            self.assertLess(math.dist(seen[2 + hugs]["handles"]["head"], seen[2 + hugs]["handles"]["actor:Friend"]), 0.5)
            saved = self.worker(destination, buffer, {**frame, "serial": 2, "frame": 1 + times[hugs] * fps})
            for role, place in saved[2]["handles"].items():
                self.assertLess(math.dist(seen[2 + hugs]["handles"][role], place), 1e-3, role)

    def test_full_mesh_shows_the_walkway_even_with_a_small_shared_buffer(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "Detailed scene.blend")
            self.fixture(source, "LARGE")
            buffer = Path(folder, "preview.bin")
            buffer.write_bytes(bytes(512))
            frame = {"command": "frame", "frame": 1}
            result = self.worker(source, buffer, {**frame, "serial": 2},
                                 {"command": "select", "serial": 3, "responsive": False}, {**frame, "serial": 4})
            self.assertIn("Detailed walkway", result[2]["skipped"])
            self.assertNotIn("Detailed walkway", result[4]["skipped"])
            parts = result[4]["parts"]
            self.assertGreater(max(part["count"] for part in parts), 450_000)
            expected = sum(24 * part["count"] + 4 * part["topology"]["index_count"] for part in parts)
            self.assertEqual(result[4]["bytes"], expected)
            self.assertEqual(buffer.with_suffix(".extra").stat().st_size + buffer.stat().st_size, expected)

    def test_a_take_can_export_more_than_24000_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "Run.blend")
            destination = Path(folder, "Long performance.blend")
            buffer = Path(folder, "preview.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source)
            take = Take(str(source), "Scene", "Actor", 1, 33, 24)
            take.cues.append(Cue("hold", 0.5, 1000.0, "Long pause"))
            self.worker(source, buffer, {"command": "export", "serial": 2,
                                         "path": str(destination), "take": to_dict(take)})
            reopened = self.worker(destination, buffer)
            self.assertGreater(reopened[1]["last"], 24000)
            self.assertEqual(reopened[1]["last"], 1 + math.ceil(take.duration * take.fps))
            self.assertIn("Performance", reopened[1]["action"])

    def test_live_reach_contact_and_saved_blender_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "Scene.blend")
            destination = Path(directory, "Performance.blend")
            buffer = Path(directory, "frame.bin")
            cancel = Path(directory, "cancel")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source)
            signature = hashlib.sha256(source.read_bytes()).hexdigest()
            take = Take(str(source), "Scene", "Actor", 1, 33, 24)
            take.cues.append(Cue("reach", 0.2, 0.8, "Reach", "hand_l", points=[(0.0, (0, 0, 0)), (0.3, (0.04, -0.05, 0.02))]))
            take.cues.append(Cue("rotate", 0.2, 0.8, "Turn", "bone:chest", points=[(0.0, (0, 0, 0)), (0.3, (4, -8, 15))]))
            take.cues.append(Cue("hold", 0.35, 0.30, "Wait"))
            take.cues.append(Cue("clip", 1.5, 1.0, "Continue", clip=MotionClip("Fixture Continuation", "OBActor", 1, 33)))
            frame, edits = take.sample(0.5)
            continuation_time = 2.45
            continuation_frame, continuation_edits = take.sample(continuation_time)
            packets = self.worker(source, buffer,
                                  {"command": "frame", "serial": 2, "frame": frame},
                                  {"command": "frame", "serial": 3, "frame": frame, "controls": edits, "focus_bone": "chest"},
                                  {"command": "frame", "serial": 4, "frame": frame},
                                  {"command": "contact", "serial": 5, "obstacle": "Pebble", "start": 0.0,
                                   "cancel": str(cancel), "take": to_dict(take)},
                                  {"command": "export", "serial": 6, "path": str(destination), "take": to_dict(take)},
                                  {"command": "frame", "serial": 7, "frame": frame},
                                  {"command": "frame", "serial": 8, "frame": continuation_frame,
                                   "controls": continuation_edits, "clips": take.clip_plan(continuation_time),
                                   "clock": take.playback_time(continuation_time)})
            self.assertEqual(packets[1]["motion_rig"], "Actor")
            self.assertEqual(packets[1]["action"], "Fixture Source Action")
            self.assertIn("hand_l", packets[1]["reach"])
            self.assertIn("Pebble", packets[1]["props"])
            self.assertIn("Fixture Continuation", [item["action"] for item in packets[1]["clips"]])
            self.assertGreater(packets[2]["bytes"], 0)
            self.assertGreater(math.dist(packets[2]["handles"]["hand_l"], packets[3]["handles"]["hand_l"]), 0.025)
            self.assertIn("bone:chest", packets[3]["handles"])
            self.assertEqual(packets[2]["handles"], packets[4]["handles"])
            self.assertEqual(packets[2]["handles"], packets[7]["handles"])
            self.assertEqual(packets[5]["contact"]["prop"], "Pebble")
            self.assertEqual(packets[6]["path"], str(destination))
            self.assertGreater(packets[8]["handles"]["pelvis"][0], 2.4)
            self.assertLess(packets[8]["handles"]["pelvis"][0], 3.1)
            self.assertEqual(signature, hashlib.sha256(source.read_bytes()).hexdigest())
            reopened = self.worker(destination, buffer, {"command": "frame", "serial": 2, "frame": 13, "focus_bone": "chest"},
                                   {"command": "frame", "serial": 3, "frame": 59.8})
            self.assertIn("AssetLoom Performance", reopened[1]["action"])
            self.assertEqual(reopened[1]["last"], 1 + math.ceil(take.duration * take.fps))
            for role in packets[3]["handles"]:
                self.assertLess(math.dist(packets[3]["handles"][role], reopened[2]["handles"][role]), 2e-4, role)
            self.assertLess(math.dist(packets[8]["handles"]["pelvis"], reopened[3]["handles"]["pelvis"]), 0.01)

    def test_obstacle_catch_braces_and_resumes_on_walkway(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "Walkway.blend")
            destination = Path(directory, "Recovery take.blend")
            buffer = Path(directory, "frame.bin")
            cancel = Path(directory, "cancel")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source, "RECOVERY")
            signature = hashlib.sha256(source.read_bytes()).hexdigest()
            take = Take(str(source), "Scene", "Actor", 1, 57, 24)
            search = {"command": "contact", "serial": 2, "obstacle": "Pebble", "ground": "Walkway",
                      "start": 0, "cancel": str(cancel), "take": to_dict(take)}
            delayed = Take(str(source), "Scene", "Actor", 1, 57, 24)
            delayed.cues.append(Cue("hold", 0.0, 21.0, "Wait before walking"))
            hits = self.worker(source, buffer, search, {**search, "serial": 3, "ground": "Lower floor"},
                               {**search, "serial": 4, "take": to_dict(delayed)})
            hit = hits[2]["contact"]
            self.assertGreater(hits[4]["contact"]["time"], 21.0)
            self.assertAlmostEqual(hits[4]["contact"]["frame"], hit["frame"], delta=1.0)
            self.assertTrue(hit["moving"])
            plan = hit["recovery"]
            self.assertIsNotNone(plan, hit)
            self.assertIsNone(hits[3]["contact"]["recovery"])
            take.cues.append(Cue("stumble", hit["time"], STUMBLE_DURATION, "Stumble", contact_side=hit["side"][0]))
            support = Recovery(plan["surface"], tuple(plan["left"]), tuple(plan["right"]), tuple(plan["shift"]))
            take.cues.append(Cue("recovery", plan["time"], plan["duration"], "Braced pause", recovery=support))
            begin, end = take.recovery_span(plan["time"], plan["duration"])

            def preview(serial, time):
                frame, controls = take.sample(time)
                return {"command": "frame", "serial": serial, "frame": frame, "controls": controls}

            middle_index = round((begin + end) * 12)
            middle = middle_index / 24.0
            stale = preview(6, middle)
            stale["controls"]["recovery"]["surface"] = "Lower floor"
            manual = preview(7, middle)
            manual["controls"]["foot_l"] = {"reach": (0.02, 0, 0)}
            packets = self.worker(source, buffer, preview(2, middle), preview(3, end - 0.21), preview(4, end + 0.25),
                                  stale, manual, {"command": "export", "serial": 5, "path": str(destination), "take": to_dict(take)})
            self.assertEqual(packets[2]["recovery"], "applied")
            self.assertEqual(packets[3]["recovery"], "applied")
            self.assertEqual(packets[4]["recovery"], "")
            self.assertEqual(packets[6]["recovery"], "released")
            self.assertEqual(packets[7]["recovery"], "released")
            self.assertEqual(packets[5]["released_recovery_frames"], 0)
            for foot in ("foot_l", "foot_r"):
                self.assertLess(math.dist(packets[2]["handles"][foot], packets[3]["handles"][foot]), 0.018)
            self.assertGreater(math.dist(packets[2]["handles"]["pelvis"], packets[4]["handles"]["pelvis"]), 0.08)
            reopened = self.worker(destination, buffer, {"command": "frame", "serial": 2, "frame": 1 + middle_index})
            for role in packets[2]["handles"]:
                self.assertLess(math.dist(packets[2]["handles"][role], reopened[2]["handles"][role]), 0.001, role)
            self.assertEqual(signature, hashlib.sha256(source.read_bytes()).hexdigest())

    def test_nla_evaluation_and_preservation_in_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "NLA.blend")
            destination = Path(directory, "NLA Take.blend")
            buffer = Path(directory, "frame.bin")
            with buffer.open("wb") as file:
                file.truncate(64 * 1024 * 1024)
            self.fixture(source, "NLA")
            take = Take(str(source), "Scene", "Actor", 1, 33, 25)
            packets = self.worker(source, buffer,
                                  {"command": "frame", "serial": 2, "frame": 4},
                                  {"command": "frame", "serial": 3, "frame": 24},
                                  {"command": "export", "serial": 4, "path": str(destination), "take": to_dict(take)})
            self.assertEqual(packets[1]["action"], "")
            self.assertGreater(packets[3]["handles"]["pelvis"][0] - packets[2]["handles"]["pelvis"][0], 0.75)
            reopened = self.worker(destination, buffer, {"command": "frame", "serial": 2, "frame": 24})
            self.assertLess(math.dist(packets[3]["handles"]["pelvis"], reopened[2]["handles"]["pelvis"]), 1e-6)
            check = ("import bpy; a=bpy.data.objects['Actor'].animation_data; "
                     "assert not a.use_nla and a.nla_tracks['Fixture Original NLA'].strips[0].action.name == 'Fixture Source Action'; "
                     "assert bpy.context.scene.render.fps == 25")
            inspected = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", str(destination),
                                        "--python-expr", check], capture_output=True, encoding="utf-8",
                                       errors="replace", timeout=45)
            self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
