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
from animation_doll_rig import Performance, RockPreview, missing
from animation_scene import ScenePreview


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
    if transport:
        with open(transport[0], "r+b") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_WRITE) as shared:
            _serve(source, take_module, shared, Path(transport[0]).with_suffix(".extra"))
    else:
        _serve(source, take_module, None)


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
        live.use(model.from_dict(request["take"]), model, publish_progress, lambda: bool(cancel and cancel.exists()))
    return live


def _serve(source, take_module, shared, overflow=None):
    preview = None
    publish("ready", {"blender": bpy.app.version_string})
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
                    preview.restore()
                    preview.configure_preview(False)
                preview = ScenePreview(request.get("scene", ""), request.get("rig", ""), request.get("mesh", True),
                                       request.get("responsive", True))
                rocks = RockPreview(preview.height)
                publish("selection", {**preview.metadata(), "missing": missing(preview)}, serial=serial)
            elif command == "frame":
                extra = {}
                if "time" in request:
                    live = _performance(preview, request, _take_loader(take_module),
                                        lambda text: publish("progress", {"message": text}, serial=serial))
                    extra = live.play(float(request["time"]), request.get("draft"))
                else:
                    preview.evaluate(float(request["frame"]), request.get("controls", {}),
                                     request.get("clips", ()), float(request.get("clock", 0.0)))
                payload, data = preview.capture(request.get("focus_bone", ""))
                payload.update(extra)
                data += rocks.add(payload, preview.performance.take if extra else None,
                                  preview.performance.doll.ground if extra else None,
                                  (lambda cue: preview.performance.rolled(cue, float(request["time"]))) if extra else None)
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
            elif command == "spot":
                live = _performance(preview, request, _take_loader(take_module),
                                    lambda text: publish("progress", {"message": text}, serial=serial))
                result = live.spot(float(request["time"]), float(request["size"]), bool(request.get("slick")), request.get("jump"))
                publish("spot", result, serial=serial)
            elif command == "export":
                from animation_export import export_take
                take = _take_loader(take_module).from_dict(request["take"])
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
