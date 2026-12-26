"""AssetLoom MCP server: lets AI assistants (Claude Desktop, Claude Code, Cursor...)
search your 3D library, organise it, create textures, fetch CC0 assets and send
them into Blender or DAZ Studio.

Run:   python -m assetloom.mcp_server          (stdio transport)

Claude Desktop config (Settings > Developer > Edit Config):
    {"mcpServers": {"assetloom": {"command": "<path to python>",
                                   "args": ["-m", "assetloom.mcp_server"],
                                   "cwd": "<AssetLoom folder>"}}}
"""
from __future__ import annotations

import os
import re

try:                                    # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:                     # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import bases, bridge, config, create_textures, missing, online, services
from .query import __doc__ as QUERY_HELP

INSTRUCTIONS = (
    "AssetLoom is the user's local library of 3D assets (PBR materials, models, HDRIs, "
    "DAZ Studio content). Use search_assets first; its query supports this syntax:\n"
    + (QUERY_HELP or "") +
    "\nSending an asset to Blender or DAZ only works while the AssetLoom bridge add-on / "
    "listener script is running there; jobs wait in a queue otherwise.")

mcp = _Server("AssetLoom", instructions=INSTRUCTIONS)
_index = None


def idx():
    global _index
    if _index is None:
        _index = services.open_index()
    return _index


def _row(asset_id: str):
    r = idx().get(asset_id)
    if r is None:
        raise ValueError("No asset with id %s. Use search_assets to find ids." % asset_id)
    return r


@mcp.tool()
def search_assets(query: str = "", asset_type: str = "", limit: int = 25) -> list[dict]:
    """Search the local asset library.

    query: free words plus Pro Search filters, e.g. 'oak type:material res:4k',
           'type:daz cat:pose -sitting', 'has:normal color:red', 'tag:hero is:fav',
           'type:image', 'is:tileable'.
    asset_type: optional material | model | hdri | image | daz | poser.
    """
    types = [asset_type] if asset_type else None
    rows = idx().search(query, types=types, limit=max(1, min(limit, 200)))
    return [services.row_dict(r) for r in rows]


@mcp.tool()
def get_asset(asset_id: str) -> dict:
    """Full details of one asset, including every file and texture map path."""
    r = _row(asset_id)
    d = services.row_dict(r)
    d["files"] = r.files
    d["map_files"] = r.maps
    d["preview"] = r.preview
    d["resolutions"] = {k: v for k, v in (r.meta.get("res_maps") or {}).items()}
    d["related"] = [{"id": x.id, "name": x.name, "type": x.type} for x in idx().related(r)]
    return d


@mcp.tool()
def list_libraries() -> list[dict]:
    """Library folders AssetLoom indexes, with asset counts per type."""
    out = []
    for lib in idx().libraries():
        n = idx().conn.execute("SELECT type, COUNT(*) FROM assets WHERE library_id=? GROUP BY type",
                               (lib["id"],)).fetchall()
        out.append({"id": lib["id"], "name": lib["name"], "path": lib["path"],
                    "counts": {t: c for t, c in n}})
    return out


@mcp.tool()
def list_collections() -> list[dict]:
    """User collections (named groups of assets)."""
    return [{"id": c["id"], "name": c["name"], "assets": c["n"]} for c in idx().collections()]


@mcp.tool()
def send_to_blender(asset_id: str, assign_to_selection: bool = True, resolution: str = "",
                    mapping: str = "UV", displacement: str = "NORMAL", scale: float = 1.0) -> str:
    """Import an asset into the running Blender (materials, models, HDRIs, DAZ .duf items).
    A DAZ material brings the clothing or hair it is made for along when that isn't in the scene.
    Materials go onto the selected objects when assign_to_selection is true.
    resolution: '1K', '2K'... when the material has several sets (see get_asset).
    mapping: UV | BOX | OBJECT. displacement: NORMAL | BUMP | DISPLACE."""
    r = _row(asset_id)
    if r.type not in ("material", "model", "hdri", "daz"):
        return "Blender can't import %s assets; use send_to_daz." % r.type
    opts = {"assign": "selected" if assign_to_selection else "none",
            "mapping": mapping.upper(), "displacement": displacement.upper(), "scale": scale}
    if resolution and resolution.upper() in (r.meta.get("res_maps") or {}):
        opts["resolution"] = resolution.upper()
    opts.update(bases.for_blender(idx(), [r]).get(r.id, {}))
    bridge.send(r, "blender", opts)
    idx().touch(r.id)
    return "Queued %s for Blender." % r.name


@mcp.tool()
def send_to_daz(asset_id: str, resolution: str = "", all_surfaces: bool = False,
                height: str = "bump", tiles: float = 1.0, units: str = "m") -> str:
    """Load an asset into the running DAZ Studio: .duf/Poser content, OBJ/FBX models,
    HDRIs as the Iray environment, or PBR materials onto the selected item's surfaces
    (converted to Iray Uber). resolution: '1K', '2K'... height: bump | displacement | none.
    units: OBJ units m (Blender) | cm | in."""
    r = _row(asset_id)
    if r.type not in ("daz", "poser", "model", "material", "hdri", "image"):
        return "DAZ Studio can't use %s assets." % r.type
    opts = {"target": "all" if all_surfaces else "selected", "convertUber": True,
            "height": height, "tiles": tiles, "units": units}
    if resolution and resolution.upper() in (r.meta.get("res_maps") or {}):
        opts["resolution"] = resolution.upper()
    old = services.old_daz_listener()
    if old:
        return ("Not sent: DAZ Studio is still running the AssetLoom Listener from version %s. Run 'AssetLoom "
                "Listener (stay running)' there once to stop it and once more to start the new one." % old)
    if bases.is_variation(r):
        groups, _plain = bases.plan(idx(), [r], missing.Resolver(services.daz_roots(idx())))
        if groups:
            g = groups[0]
            if g.status == "missing":
                need = ", ".join(missing.describe(p) for p in g.products)
                get = next((e for p in g.products for e in [missing.to_get(idx(), (g.bases[0] if g.bases else r).id, p)] if e), None)
                return "Not sent: %s belongs to an item that is not installed. Needed: %s.%s" % (
                    r.name, need, " It comes with %s%s." % (get["name"], " (%s)" % get["page"] if get["page"] else "") if get else "")
            bases.send(g, g.variations, False, opts)
            idx().touch(r.id)
            if g.status == "unknown":
                return ("Queued %s for DAZ Studio. Which item it belongs to is not known, so it is only applied "
                        "to an item that is selected in the scene." % r.name)
            return "Queued %s for DAZ Studio, with %s (loaded first if it is not in the scene)." % (
                r.name, " + ".join(b.name for b in g.bases))
    bridge.send(r, "daz", opts)
    idx().touch(r.id)
    return "Queued %s for DAZ Studio." % r.name


@mcp.tool()
def tag_assets(asset_ids: list[str], tags: str, replace: bool = False) -> str:
    """Add comma-separated tags to assets (or replace their tags)."""
    n = 0
    for aid in asset_ids:
        r = _row(aid)
        new = [t.strip() for t in tags.split(",") if t.strip()]
        cur = [] if replace else [t.strip() for t in r.tags.split(",") if t.strip()]
        merged = cur + [t for t in new if t.lower() not in {c.lower() for c in cur}]
        idx().set_tags(aid, ", ".join(merged))
        n += 1
    return "Tagged %d asset(s)." % n


@mcp.tool()
def set_favorite(asset_ids: list[str], favorite: bool = True) -> str:
    """Mark or unmark assets as favorites."""
    for aid in asset_ids:
        idx().set_favorite(_row(aid).id, favorite)
    return "Updated %d asset(s)." % len(asset_ids)


@mcp.tool()
def add_to_collection(asset_ids: list[str], collection: str) -> str:
    """Add assets to a collection, creating it if needed."""
    cid = idx().add_collection(collection)
    idx().add_to_collection(cid, [_row(a).id for a in asset_ids])
    return "Added %d asset(s) to '%s'." % (len(asset_ids), collection)


def _created_folder(name: str) -> str:
    settings = config.load()
    safe = re.sub(r"[^\w\- ]+", "_", name).strip() or "Material"
    return os.path.join(settings["created_dir"], "Materials", safe), safe


@mcp.tool()
def create_procedural_material(kind: str, name: str, size: int = 1024, seed: int = 1,
                               scale: float = 8.0, color_a: str = "", color_b: str = "",
                               roughness: float = 0.7) -> dict:
    """Generate a tileable PBR material and add it to the library.

    kind: noise | bricks | tiles | wood | scratched metal | fabric | concrete.
    Colours are hex like '#8a4a32'. Returns the new asset."""
    if kind not in create_textures.PROCEDURAL:
        raise ValueError("kind must be one of: " + ", ".join(create_textures.PROCEDURAL))
    ca, cb = create_textures.PRESET_COLORS[kind]
    pbr = create_textures.procedural(kind, size=max(128, min(size, 4096)), seed=seed,
                                     scale=scale, color_a=color_a or ca, color_b=color_b or cb,
                                     roughness_base=roughness)
    folder, safe = _created_folder(name)
    create_textures.save(pbr, folder, safe)
    services.rescan_path(idx(), folder)
    rows = idx().search(dir_prefix=folder, types=["material"])
    return services.row_dict(rows[0]) if rows else {"folder": folder}


@mcp.tool()
def create_material_from_photo(image_path: str, name: str, size: int = 1024,
                               seamless: bool = True) -> dict:
    """Turn a photo into a tileable PBR material (colour, normal, roughness, height, AO)."""
    if not os.path.isfile(image_path):
        raise ValueError("File not found: " + image_path)
    pbr = create_textures.from_photo(image_path, size=max(128, min(size, 4096)), seamless=seamless)
    folder, safe = _created_folder(name)
    create_textures.save(pbr, folder, safe)
    services.rescan_path(idx(), folder)
    rows = idx().search(dir_prefix=folder, types=["material"])
    return services.row_dict(rows[0]) if rows else {"folder": folder}


@mcp.tool()
def search_online(query: str, source: str = "polyhaven", asset_type: str = "material",
                  limit: int = 20) -> list[dict]:
    """Search free CC0 online libraries. source: polyhaven | ambientcg.
    asset_type: material | model | hdri."""
    src = online.SOURCES.get(source)
    if src is None:
        raise ValueError("source must be polyhaven or ambientcg")
    items = src.search(query, asset_type, limit=max(1, min(limit, 100)))
    return [{"source": source, "id": a.id, "name": a.name, "type": a.type,
             "resolutions": a.resolutions, "tags": a.tags[:10], "page": a.page_url}
            for a in items[:limit]]


@mcp.tool()
def download_online(source: str, online_id: str, asset_type: str = "material",
                    resolution: str = "") -> dict:
    """Download a CC0 asset from Poly Haven or ambientCG into the library.
    resolution: e.g. '2k' (Poly Haven) or '2K-JPG' (ambientCG); empty picks a 2K default."""
    src = online.SOURCES.get(source)
    if src is None:
        raise ValueError("source must be polyhaven or ambientcg")
    match = [a for a in src.search(online_id, asset_type, limit=200) if a.id == online_id]
    if not match:
        raise ValueError("Not found on %s: %s" % (source, online_id))
    a = match[0]
    res = resolution or next((r for r in a.resolutions if r.lower().startswith("2k")),
                             a.resolutions[0] if a.resolutions else "2k")
    folder = src.download(a, res, config.load()["downloads_dir"])
    services.rescan_path(idx(), folder)
    rows = idx().search(dir_prefix=folder)
    return services.row_dict(rows[0]) if rows else {"folder": folder}


@mcp.tool()
def rescan(library_id: int = 0) -> str:
    """Rescan one library (by id) or all libraries for new and changed files."""
    libs = [l for l in idx().libraries() if not library_id or l["id"] == library_id]
    total = sum(services.rescan_library(idx(), l["id"]) for l in libs)
    return "Rescanned %d librar%s, %d assets indexed." % (len(libs), "y" if len(libs) == 1 else "ies", total)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
