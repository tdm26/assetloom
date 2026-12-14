"""Automatic tags.

Offline tags come from facts AssetLoom already knows (colour, maps,
resolution, tiling, DAZ figure/product, words in the name). They are free,
instant and private.

AI tags are optional: a 256px thumbnail is sent to Claude, which returns a
short list of descriptive tags. They only run when the user asks and an
Anthropic credential is available (``ant auth login`` or an API key).
"""
from __future__ import annotations

import base64
import json
import os
import re

from .query import NAMED_COLORS

STOP = {"the", "and", "with", "for", "of", "a", "an", "v1", "v2", "v3", "new", "final", "copy",
        "texture", "textures", "material", "materials", "model", "duf", "dsf", "pbr", "map",
        "maps", "set", "pack", "free", "hd", "lod", "lod0", "lod1", "var", "preview"}
MAP_TAGS = {"height": "displacement", "normal": "normal map", "opacity": "transparent",
            "emission": "emissive", "metallic": "metal", "sss": "subsurface"}


def color_name(rgb) -> str | None:
    if not rgb:
        return None
    r, g, b = rgb
    best, bd = None, 1e9
    for name, (cr, cg, cb) in NAMED_COLORS.items():
        if name == "gray":
            continue
        d = (r - cr) ** 2 * 2 + (g - cg) ** 2 * 4 + (b - cb) ** 2 * 3
        if d < bd:
            best, bd = name, d
    return best


def name_words(name: str) -> list[str]:
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    out = []
    for w in re.split(r"[^A-Za-z]+", name):
        w = w.lower()
        if len(w) >= 3 and w not in STOP and not re.fullmatch(r"\d*k", w):
            out.append(w)
    return out[:6]


def offline_tags(row, rgb=None, tileable=None) -> list[str]:
    tags: list[str] = []
    add = lambda t: t and t.lower() not in {x.lower() for x in tags} and tags.append(t)
    add(row.type)
    if row.subtype:
        add(row.subtype.split("/")[-1].strip().lower())
    for m in (row.maps or {}):
        add(MAP_TAGS.get(m))
    for r in (row.resolution or "").replace(" ", "").split(","):
        if re.fullmatch(r"\d+K", r.upper()):
            add(r.upper())
    if tileable:
        add("seamless")
    add(color_name(rgb))
    meta = row.meta or {}
    add(meta.get("figure"))
    if meta.get("store"):
        add(meta["store"])
    for w in name_words(row.name):
        add(w)
    return tags


# ------------------------------------------------------------------ AI tags
SCHEMA = {
    "type": "object",
    "properties": {"tags": {"type": "array", "items": {"type": "string"}}},
    "required": ["tags"],
    "additionalProperties": False,
}
PROMPT = ("This is the thumbnail of a 3D asset ({kind}) named \"{name}\" from a Blender / "
          "DAZ Studio library. Give 5 to 10 short lowercase search tags that describe what it "
          "shows: subject, material, style, colour, use. No tags that only repeat the file name.")


class AITagError(RuntimeError):
    pass


def make_client(api_key: str = ""):
    try:
        import anthropic
    except ImportError as e:
        raise AITagError("The 'anthropic' package is not installed (pip install anthropic).") from e
    # With no key the SDK uses ANTHROPIC_API_KEY or the `ant auth login` profile.
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def ai_tags(client, thumb_file: str, name: str, kind: str,
            model: str = "claude-opus-5-5") -> list[str]:
    with open(thumb_file, "rb") as fh:
        data = base64.standard_b64encode(fh.read()).decode("ascii")
    media = "image/png" if thumb_file.lower().endswith(".png") else "image/jpeg"
    resp = client.beta.messages.create(
        model=model,
        max_tokens=1024,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",          # rerouted by the API if the model declines
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}},
            {"type": "text", "text": PROMPT.format(kind=kind, name=name)},
        ]}],
    )
    if resp.stop_reason == "refusal":
        raise AITagError("Claude declined to tag this image.")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        tags = json.loads(text).get("tags", [])
    except ValueError as e:
        raise AITagError("Unexpected reply: %s" % text[:120]) from e
    clean = []
    for t in tags:
        t = re.sub(r"\s+", " ", str(t)).strip().lower()[:32]
        if t and t not in clean:
            clean.append(t)
    return clean[:10]
