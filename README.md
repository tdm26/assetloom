# AssetLoom 0.2

AssetLoom is a local 3D asset library for **Blender** and **DAZ Studio**. Point it at the folders where your downloads pile up. It finds the materials, models, HDRIs and DAZ content inside them and lets you search, preview, organize, create and share them. Any asset goes into Blender or DAZ Studio with one click.

Your files stay where they are. AssetLoom keeps its index in `~/.assetloom`.

## Features

### Library and search
- **Automatic asset identification.** PBR texture sets are grouped into one material, whatever naming scheme they use (Poliigon, Poly Haven, ambientCG, Unreal-style `T_*`, Substance exports). AssetLoom also recognizes models (`.blend .fbx .obj .glb .gltf .usd* .abc .stl .ply .dae .3ds .x3d`), HDRIs (`.hdr .exr`), DAZ `.duf` content (it reads each file's real type: Figure, Wardrobe, Pose, Material Preset and so on) and Poser files.
- **Smart preview detection.** It uses the author's own previews, DAZ `.duf.png`/`.tip.png` thumbnails and HDRI preview JPGs. When there is no preview, it generates a lit material swatch or a tonemapped HDRI image.
- **Thumbnail generation.** *Tools > Render thumbnails* starts background Blender and renders a studio shot of each model, a material sphere, or chrome and white balls lit by the HDRI. It uses EEVEE and falls back to Cycles.
- **Fast local search** with **Pro Search** filters: `type:` `cat:` `ext:` `res:` `has:normal` `tag:` `author:` `in:` `coll:` `color:red` `size>50mb` `newer:7d` `is:fav` `"exact phrase"` `-exclude`. You can save any search to the sidebar. Click **?** next to the search box for the full syntax.
- **Filters** by asset type, DAZ category, file extension, folder, collection and favorites. You can sort by name, newest, size, type or recently used.
- **Optimized network drive browsing.** Folders are listed in parallel (16 at a time on network drives), file sizes come from the directory listing rather than one request per file, and `.duf` metadata is cached locally. Thumbnails are built once and kept on your PC, so a NAS library browses as fast as a local one. Network libraries show a 🌐 icon.
- **Cross-platform:** Windows, macOS and Linux (Python with Qt).

### Organize
- **Folder management.** The sidebar shows a folder tree for every library. You can create, rename and delete folders, and rename or move assets. Drag tiles onto a folder to move them; all of an asset's files move together, textures subfolder included. Deletes always go to the Recycle Bin.
- **Collections**, which work like playlists for assets: drag tiles onto a collection, then send a whole collection to Blender or DAZ, or export it.
- **Tags and favorites.** Both survive rescans and are searchable.

### Preview
- **Realtime 3D viewer.** Open the **3D view** tab in the details panel. It shows models with their textures, materials on a sphere, cube, plane, cylinder or torus with tiling, and HDRIs as an environment with chrome and white balls. *Use as 3D lighting* lights everything with any HDRI. Controls: orbit, pan and zoom with the mouse, plus wireframe (W), grid (G), spin (R) and frame (F). FBX, .blend, USD and Alembic files are converted once through Blender.

### Create
- **Create > PBR texture.** Turn a photo into a tileable PBR set (seamless blending, light removal, height, normal, roughness and AO), or generate one procedurally: noise, bricks, tiles, wood, scratched metal, fabric or concrete. Live preview, up to 4K, PNG or JPG.
- **Create > Model.** Seven primitives (plane, cube, rounded cube, sphere, cylinder, cone, torus) with UVs and any library material, plus heightmap reliefs and image cards (cut-outs and posters). Models are written as OBJ with their textures, ready for Blender or DAZ Studio (File > Import).

### Online libraries
- **Online > Browse.** Search **Poly Haven** and **ambientCG** (free CC0 assets, through their official public APIs), then download any resolution straight into your library, or download and send to Blender or DAZ in one click. Downloads keep an `assetloom-source.json` that records where they came from. As Poly Haven's API terms require, the browser shows "Powered by Poly Haven".
- **Poliigon** has no public API for third-party apps, so AssetLoom doesn't scrape it. The Poliigon option opens poliigon.com searches in your browser. Add the folder your Poliigon downloads go to as a library and they're recognized automatically.

### Share
- **Cloud syncing.** In *Settings > Sync and team*, pick a folder that OneDrive, Dropbox, Google Drive or iCloud already syncs. Favorites, tags, collections and saved searches then follow you to every computer, matched by each file's path inside its library. Syncs never remove anything. *Copy files to cloud folder* sends asset files along too.
- **Team sharing.** Use a shared folder on a NAS, network drive or shared cloud folder (*Tools > Set up team folder*). Members publish assets into it with right-click > *Publish to team folder*, and tags and collections are shared through per-member files, so nobody overwrites anyone else.
- **Asset packs (`.alpack`).** Zip up a selection or collection with its tags for anyone outside the team. *File > Import asset pack* restores it.

### AI assistants (MCP)
- AssetLoom ships an **MCP server** (`python -m assetloom.mcp_server`). Claude Desktop, Claude Code, Cursor or any other MCP client can use it to search your library with Pro Search, read asset details, tag, favorite and collect assets, create procedural or photo-based materials, search and download from Poly Haven and ambientCG, rescan, and send assets to Blender or DAZ Studio. *Tools > Connect AI assistants (MCP)* shows the config to paste.

### Blender and DAZ Studio
- **Send to Blender** (add-on for Blender 4.2+, tested on 5.0). Materials get a full Principled BSDF node tree with AO multiply, gloss→roughness, DirectX→OpenGL normal fix, displacement, alpha and emission. Models are imported in any format Blender supports, and untextured meshes get their textures. HDRIs are set up as the world.
- **Send to DAZ Studio** (DAZ Script). `.duf` files merge into the scene (presets apply to the selection), OBJ/FBX are imported, and texture maps are applied to the selected surfaces (Iray Uber).
- **Drag and drop** tiles straight into Blender, the DAZ viewport or Explorer.

## Install and run (Windows)

1. Install Python 3.10 or newer from python.org and tick **Add python.exe to PATH**.
2. Unzip AssetLoom and double-click **`run.bat`**. The first launch installs its requirements into a private `.venv` folder. After an update, run.bat installs any new requirements automatically.
3. Click **Add folder**, use **File > Find DAZ content libraries**, or click **Online**.

On macOS or Linux, use `./run.sh`. To build a standalone `.exe`, run `run.bat` once, then run `build_exe.bat`.

To get rendered thumbnails and FBX/.blend previews in 3D, install Blender. AssetLoom finds it automatically; if it doesn't, set the path in *Settings > Blender*.

## Connect Blender (4.2 or newer)

1. In AssetLoom: **Tools > Save Blender add-on (.zip)**.
2. In Blender: **Edit > Preferences > Add-ons > ▾ > Install from Disk**, pick the zip, and enable **AssetLoom Bridge**.
3. While Blender is open, anything you send is imported within a second. The **N sidebar > AssetLoom** tab shows status and has a manual import button.

## Connect DAZ Studio (4.x)

1. In AssetLoom: **Tools > Save DAZ Studio scripts** and pick a folder. Your DAZ library's `Scripts` folder works well.
2. In DAZ Studio, run **`AssetLoom Listener.dsa`** once per session. Anything you send then loads automatically.
3. **`AssetLoom Import Queue.dsa`** imports whatever is waiting, on demand. Give it a keyboard shortcut as a fallback.

## How the bridge works

AssetLoom writes one small JSON job per asset into `~/.assetloom/queue/blender` or `~/.assetloom/queue/daz`. The host script imports it and deletes it; failed jobs move to `failed/`. No network ports are used.

## Project layout

```
assetloom/
  classify.py        texture-map / DAZ type recognition
  scanner.py         parallel, network-friendly folder walking and grouping
  db.py              SQLite index, FTS5 + Pro Search, collections, colours, .duf cache
  query.py           Pro Search parser
  thumbs.py          thumbnails, HDR decoding, dominant colour
  render.py          background-Blender thumbnail renders and GLB conversion
  fileops.py         folder management (Recycle Bin deletes)
  sync.py            cloud sync, team sharing, asset packs
  online.py          Poly Haven and ambientCG clients
  create_textures.py PBR from photo / procedural
  create_models.py   primitives, reliefs, image cards (OBJ writer)
  mcp_server.py      MCP server for AI assistants
  services.py        shared operations
  ui/                main window, 3D viewer, online browser, dialogs
hosts/blender/       Blender add-on, thumbnail renderer, GLB converter
hosts/daz/           DAZ Studio scripts
tests/               pytest suite (python -m pytest)
```
