"""Sharpen pictures with AI Motion Studio's Image Studio, for AssetLoom's "Fix picture".

Run by the AssetLoom app with Blender's own Python (Blender itself does not have to be open):
    python -I aimotion_picture_fix.py <add-on folder> <add-on data folder>

Reads one JSON job per line from stdin: {"id": "...", "input": "a.png", "output": "b.png", "side": 1024}
and answers with JSON lines: {"id", "message"} while working, then {"id", "ok", "width", "height"} or
{"id", "ok": false, "error"}. Only Image Studio's faithful upscaler is used: it never repaints or
invents parts of the picture. Nothing in the add-on is changed.
"""
import json
import os
import shutil
import sys
import time


def say(**values):
    sys.stdout.write(json.dumps(values) + "\n")
    sys.stdout.flush()


def fix(studio, job):
    from pathlib import Path
    project = studio.create_from_file(Path(job["input"]), "AssetLoom " + str(job.get("name") or "picture") + ".png")
    pid = project["id"]
    try:
        meta = studio.project(pid)
        first = meta["versions"][-1]
        longest = max(first["width"], first["height"], 1)
        # "photo" always: the art model gives 3D renders on plain backdrops a painted look
        scale = max(1.0, float(job.get("side") or 1024) / longest)
        queued = studio.queue_step(pid, "upscale", {"scale": scale, "kind": "photo",
                                                    "max_side": int(job.get("side") or 1024)})
        last = ""
        while True:
            state = next((j for j in studio.project(pid)["jobs"] if j["id"] == queued["id"]), None)
            if state is None:
                raise RuntimeError("Image Studio lost the job.")
            if state["state"] == "done":
                break
            if state["state"] in ("failed", "cancelled"):
                raise RuntimeError(state.get("error") or "Image Studio stopped.")
            if state.get("message") != last:
                last = state.get("message")
                say(id=job["id"], message=last)
            time.sleep(0.4)
        meta = studio.project(pid)
        done = meta["versions"][-1]
        shutil.copyfile(str(studio.version_path(pid, done["n"])), job["output"])
        return done["width"], done["height"]
    finally:
        try:
            studio.remove_project(pid)
        except Exception:
            pass


def main():
    addon, data = sys.argv[1], sys.argv[2]
    os.environ["AMS_CREATIVE_TOOLS_ROOT"] = data
    sys.path.insert(0, addon)
    try:
        from creative_tools import comfy_client, image_studio
        was_running = bool(comfy_client.running())
    except Exception as exc:
        say(fatal="AI Motion's Image Studio could not be started: %s" % exc)
        return 1
    used = False
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = json.loads(line)
        try:
            w, h = fix(image_studio, job)
            used = True
            say(id=job["id"], ok=True, width=w, height=h)
        except Exception as exc:
            say(id=job["id"], ok=False, error=str(exc)[:500] or type(exc).__name__)
    if used and not was_running:      # we started ComfyUI: give the graphics memory back
        try:
            comfy_client._post("/free", b'{"unload_models": true, "free_memory": true}', "application/json", 15)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
