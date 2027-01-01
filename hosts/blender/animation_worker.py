"""Private stdin/stdout IPC entry point. All bpy work stays on Blender's main thread."""
from __future__ import annotations

import base64
import importlib.util
import json
import mmap
import sys
from pathlib import Path
import traceback

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import animation_turns
import animation_repeats
from animation_doll_rig import Performance, RockPreview, missing
from animation_cast import Cast
from animation_doors import Doors
from animation_wear import Wardrobe
from animation_scene import ScenePreview, stage_point
from animation_things import Things


_PREFIX = b"ASSETLOOM_ANIMATION "


def publish(kind, details, *, serial=0, data=b""):
    response = {"kind": kind, "serial": serial, **details}
    if data:
        response["data"] = base64.b64encode(data).decode("ascii")
    sys.stdout.buffer.write(_PREFIX + json.dumps(response, separators=(",", ":")).encode("ascii") + b"\n")
    sys.stdout.buffer.flush()


def run():
    if bpy.app.version < (5, 0, 0):
        raise RuntimeError("AssetLoom Animation requires Blender 5 or newer.")
    source, take_module, *transport = sys.argv[sys.argv.index("--") + 1:]
    bpy.ops.wm.open_mainfile(filepath=source, load_ui=False, use_scripts=False)
    animation_turns.steady()
    refreshed = None
    if transport:
        refresh = Path(transport[0]).with_name("refresh.json")
        if refresh.exists():
            import animation_design
            refreshed = animation_design.bind(refresh, rig=json.loads(refresh.read_text("utf-8"))["rig"])
            bpy.context.view_layer.update()
        with open(transport[0], "r+b") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_WRITE) as shared:
            _serve(source, take_module, shared, Path(transport[0]).with_suffix(".extra"), refreshed=refreshed)
    else:
        _serve(source, take_module, None)


def _dials(request):
    """The rig controls the window shows now: dial -> value. None when it sent none."""
    raw = request.get("dials")
    if raw is None:
        return None
    if not isinstance(raw, dict) or len(raw) > 400:
        raise ValueError("Invalid rig controls.")
    return {str(dial): min(2.0, max(-2.0, float(value))) for dial, value in raw.items() if float(value) == float(value)}


def _follow_hands(preview, request, live):
    """The things that are held go with the hands, after everybody has the pose of this moment."""
    import animation_hold
    holds = request.get("holds") or {}
    if not isinstance(holds, dict) or len(holds) > 8:
        raise ValueError("Invalid held things.")
    others = [(who.preview, getattr(who.take, "holds", None) or {}) for who in (preview.cast.playing() if live else ())]
    preview.things.hold({name for mine in (holds, *(theirs for _, theirs in others)) for name, hold in mine.items()
                         if not (isinstance(hold, dict) and hold.get("carried"))})     # a picked up thing is not held for good
    animation_hold.follow(preview, holds, preview.things)
    for actor, theirs in others:
        animation_hold.follow(actor, theirs, preview.things)


def _pieces(preview, request, live):
    """Hats and glasses, after the hands have the pose of this moment."""
    wardrobe = preview.wardrobe
    if preview._first and wardrobe.pieces:      # the meshes are listed now: the pieces and their copies
        preview._choose_meshes(bpy.context.evaluated_depsgraph_get())
        preview._first, preview.chosen = True, True
        wardrobe.choose()
    if live is None:
        wardrobe.states = {}
        wardrobe.leave()
        return
    time, dials = float(request["time"]), _dials(request)
    cast = preview.cast.playing()

    def pose(one, when):
        member = next((who for who in cast if who.performance is one), None)
        if member is None:
            one.evaluate(when, None, dials)
        else:
            member.show(when)
        preview.layer.update()
    players = [live, *(who.performance for who in cast if who.performance)]
    if wardrobe.show(players, time, pose):      # some were put into the pose of another moment to see how they hold it
        live.evaluate(time, request.get("draft"), dials)
        preview.cast.show(time)
        _follow_hands(preview, request, True)
        wardrobe.show(players, time, pose)


def _take_loader(path):
    name = "_assetloom_animation_take"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _performance(preview, request, model, publish_progress):
    """The doll for this request's take. The take is only sent again after it changed."""
    live = getattr(preview, "performance", None)
    if live is None:
        live = preview.performance = Performance(preview)
    if "take" in request:
        cancel = Path(request["cancel"]) if request.get("cancel") else None
        cancelled = lambda: bool(cancel and cancel.exists())
        preview.things.use(request["take"].get("things"))
        preview.doors.tell([(whole := model.from_dict(request["take"])), *whole.others])
        live.use(model.from_dict({**request["take"], "others": []}), model, publish_progress, cancelled)
        preview.cast.use(request["take"].get("others", ()), model, live, publish_progress, cancelled)
    return live


def _serve(source, take_module, shared, overflow=None, refreshed=None):
    preview = None
    publish("ready", {"blender": bpy.app.version_string, "refreshed": refreshed})
    for line in sys.stdin:
        serial = 0
        try:
            request = json.loads(line)
            serial = request.get("serial", 0)
            command = request["command"]
            if command == "close":
                break
            if command == "select":
                if preview:
                    preview.cast.close()
                    preview.restore()
                    preview.stand(None)
                    preview.configure_preview(False)
                    preview.doors.close()
                    preview.wardrobe.leave()
                scene = bpy.data.scenes.get(request.get("scene", "")) or bpy.context.scene     # both before its meshes are listed
                if bpy.context.window.scene != scene:
                    bpy.context.window.scene = scene
                animation_repeats.real(scene, bpy.context.view_layer)
                doors = Doors(scene)
                wardrobe = Wardrobe(scene, bpy.context.view_layer)
                preview = ScenePreview(request.get("scene", ""), request.get("rig", ""), request.get("mesh", True),
                                       request.get("responsive", True))
                preview.doors, preview.wardrobe = doors, wardrobe
                rocks = RockPreview(preview.height)
                preview.cast = Cast(preview)
                preview.things = Things(preview, stage_point)
                publish("selection", {**preview.metadata(), "missing": missing(preview), "cast": preview.cast.about(),
                                      "things": preview.things.about(), "wears": wardrobe.about()}, serial=serial)
            elif command == "frame":
                extra = {}
                import animation_hold
                preview.stays = animation_hold.stays(request.get("holds"), request.get("time", request.get("moment")))
                if "time" in request:
                    live = _performance(preview, request, _take_loader(take_module),
                                        lambda text: publish("progress", {"message": text}, serial=serial))
                    extra = live.play(float(request["time"]), request.get("draft"), _dials(request))
                    preview.cast.show(float(request["time"]))
                    preview.things.play(float(request["time"]),
                                        [live, *(who.performance for who in preview.cast.playing() if who.performance)])
                    animation_hold.carried(preview, live, float(request["time"]), preview.things)     # picked up: in the hand by its shape
                    for who in preview.cast.playing():
                        if who.performance:
                            animation_hold.carried(who.preview, who.performance, float(request["time"]), preview.things)
                else:
                    preview.evaluate(float(request["frame"]), request.get("controls", {}),
                                     request.get("clips", ()), float(request.get("clock", 0.0)))
                    preview.dials(_dials(request) or {})
                _follow_hands(preview, request, bool(extra))
                _pieces(preview, request, live if extra else None)
                payload, data = preview.capture(request.get("focus_bone", ""))
                preview.things.handles(payload)
                payload.update(extra)
                if extra:
                    state = preview.performance.body(min(float(request["time"]), preview.performance.duration))[1]
                    payload["facing"], payload["stands"] = float(state.heading), float(preview.performance.doll.track.floor + state.level)
                payload["wears"] = {name: state for (rig, name), state in preview.wardrobe.states.items() if rig == preview.rig.name}
                others = preview.cast.playing() if extra else ()
                if others:
                    preview.cast.add(payload)
                data += rocks.add(payload, preview.performance.take if extra else None,
                                  preview.performance.doll.ground if extra else None,
                                  (lambda cue: preview.performance.rolled(cue, float(request["time"]))) if extra else None,
                                  [(who.take, lambda cue, who=who: who.performance.rolled(cue, float(request["time"])))
                                   for who in others if who.performance])
                if shared is None:
                    publish("frame", payload, serial=serial, data=data)
                else:
                    # Windows cannot grow a mapped file while Qt has a view
                    # of it. Finish large frames beside it before notification.
                    head = min(len(data), len(shared))
                    shared[:head] = memoryview(data)[:head]
                    if len(data) > head:
                        with overflow.open("wb") as rest:
                            rest.write(memoryview(data)[head:])
                    publish("frame", {**payload, "bytes": len(data)}, serial=serial)
            elif command == "hold":
                import animation_hold
                try:
                    hold, dials = animation_hold.take_hold(preview, str(request["thing"]), request.get("hand"),
                                                           request.get("kind"), _dials(request) or {}, bool(request.get("both")))
                    publish("held", {"thing": request["thing"], "hold": hold, "dials": dials, "both": bool(request.get("both"))},
                            serial=serial)
                except ValueError as exc:       # too big, or no hand: the scene stays as it was
                    preview.things.hold(preview.things.held | {request["thing"]})
                    preview.things.hold(preview.things.held - {request["thing"]})
                    publish("held", {"thing": request["thing"], "error": str(exc)}, serial=serial)
            elif command == "lift":
                import animation_hold
                try:
                    hold = request.get("hold") or {}
                    if hold.get("carried"):     # picked up by a cue: how the hand holds it was worked out then
                        live = getattr(preview, "performance", None)
                        found = live.grips.get(str(request["thing"])) if live is not None and live.doll is not None else None
                        both = live is not None and live.doll is not None and any(
                            cue.enabled and cue.kind == "rock" and cue.live.get("carry") and cue.live.get("thing") == str(request["thing"])
                            and live._both(cue) for cue in live.take.cues)
                        part = dict(live.in_hand(float(request.get("time", 0.0)))).get(str(request["thing"]), 0.0) if found or both else 0.0
                        if both and part >= 0.99:   # no grip of one hand to lift it by: the page raises both arms
                            raise ValueError("both hands carry it.")
                        if part < 0.99:
                            raise ValueError("it is not in the hand at this moment. Go to a moment after it was picked up.")
                        hand = live.hand_of(str(request["thing"]), float(request.get("time", 0.0)))
                        found = live.grip_in(str(request["thing"]), hand) or found     # how the hand that has it now holds it
                        hold = {"hand": hand, "kind": "", "carried": True, "grip": [round(v, 6) for row in found[0] for v in row]}
                    dials, away, arm, top = animation_hold.lift(preview, str(request["thing"]), hold,
                                                                request.get("to"), _dials(request) or {})
                    publish("lifted", {"thing": request["thing"], "to": request.get("to"), "dials": dials, "away": away, "arm": arm,
                                       "aim": top, **({"grip": hold["grip"], "hand": hold["hand"]} if hold.get("carried") else {})},
                            serial=serial)
                except ValueError as exc:       # the arm can't: nothing changes
                    publish("lifted", {"thing": request["thing"], "to": request.get("to"), "error": str(exc)}, serial=serial)
            elif command == "spot":
                live = _performance(preview, request, _take_loader(take_module),
                                    lambda text: publish("progress", {"message": text}, serial=serial))
                result = live.spot(float(request["time"]), float(request["size"]), bool(request.get("slick")), request.get("jump"))
                publish("spot", result, serial=serial)
            elif command == "meet":
                live = _performance(preview, request, _take_loader(take_module),
                                    lambda text: publish("progress", {"message": text}, serial=serial))
                publish("meet", preview.cast.suggest(live, request["with"], float(request["time"])), serial=serial)
            elif command == "export":
                from animation_export import export_take
                take = _take_loader(take_module).from_dict(request["take"])
                preview.cast.leave()
                preview.things.use(request["take"].get("things"))
                released = export_take(preview, take, source, request, publish)
                publish("exported", {"path": request["path"], "released_recovery_frames": released}, serial=serial)
            elif command == "contact":
                from animation_contacts import find_contact
                model = _take_loader(take_module)
                take = model.from_dict(request["take"])
                contact = find_contact(preview, take, request, publish, model)
                publish("contact", {"contact": contact}, serial=serial)
            else:
                raise ValueError("Unknown animation request.")
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            publish("error", {"error": str(exc)}, serial=serial)


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        publish("error", {"error": str(exc)})
        raise
