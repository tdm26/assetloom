# AssetLoom 0.4

AssetLoom is a local 3D asset library for **Blender** and **DAZ Studio**. Point it at the folders where your downloads pile up. It finds the materials, models, HDRIs and DAZ content inside them and lets you search, preview, organize, create and share them. Any asset goes into Blender or DAZ Studio with one click.

Your files stay where they are. AssetLoom keeps its index in `~/.assetloom`.

## New in 0.4: DAZ Studio gets the same features

- **AssetLoom Browser inside DAZ Studio.** Search your whole library from DAZ (name, folder, tag, type, library, favorites) with thumbnails. Then:
  - apply materials with the resolution you pick (1K/2K/4K);
  - choose selected surfaces or all, optionally convert to Iray Uber first, and set tiles and height as bump or displacement;
  - load .duf content, import OBJ models at the right scale (meters, cm or Poser units), optionally at the selected item;
  - set HDRIs as the Iray environment.
  The window stays open so you can apply one asset after another, and every apply can be undone.
- **Drag into DAZ.** Set **Drag to: DAZ Studio** in the toolbar and drop tiles anywhere on the DAZ window. Materials go on the selected item's surfaces; models and HDRIs load into the scene. .duf content drops straight in. (DAZ Script can't tell which surface is under the mouse, so materials use the selection.)
- **One-click install.** **DAZ scripts** in the toolbar puts the Browser, Listener and Import Queue (with icons) into your DAZ library's *Scripts > AssetLoom* folder.
- **DAZ options** in *Settings > DAZ Studio*: target surfaces, Iray Uber conversion, height as bump or displacement, tiles, OBJ units, placement. Send to DAZ and drag and drop use them. HDRIs and loose images can now go to DAZ too.
- **Works with filter.** Next to Type, Extension and Tiling: **Blender**, **DAZ Studio**, **Blender only** or **DAZ only**. In search: `for:blender`, `for:daz`, `for:daz-only`.

## New in 0.3

- **Drag and drop into Blender.** Drag a material onto an object in the 3D viewport and it lands on that object (on the material slot under the mouse). Drag a model and it's placed on the surface you dropped it on. Drag an HDRI and it becomes the world. Afterwards, the **Import AssetLoom Asset** panel (bottom left, or F9) changes mapping (UV, Box, Object), displacement (Normal only, Bump, Displacement), scale and **Reuse material**.
- **Your library inside Blender.** The N sidebar > AssetLoom tab now has search, type and library filters, favorites and thumbnails, with **Apply 1K / 2K / 4K**, **Import FBX/GLB/...** and **Set World** buttons.
- **One-step add-on install.** Click **Blender add-on** in the toolbar and drag the zip into Blender (installs as a Blender 4.2+ extension).
- **Resolution sets.** 1K, 2K and 4K files of the same texture are one asset ("Texture · 1K, 2K, 4K · 12 Files"). Pick the resolution in the details panel or in Blender.
- **Model previews without Blender.** glTF/GLB, OBJ, STL, PLY, OFF and 3MF models get a shaded 3D thumbnail automatically. FBX and .blend still use Blender.
- **New layout.** A Local / Online / Create rail on the left; breadcrumbs; asset counts on every folder; **Type**, **Extension** and **Tiling** filters; a separate **Search folder** box (the top box searches everything); tiles that say what they are ("PBR Material · 7 Files", "Model · GLB"); and a progress bar while assets sync and previews build.
- **Details panel.** Files listed with what they are ("Ambient Occlusion Map (2K) · 4.1 MB"), the maps an asset has, whether it tiles, cycling through all of an author's previews, and **Related assets** (a model and its materials, other variants).
- **Images and seamless check.** Loose images (decals, single maps) are listed as **Images**. Textures are checked for seams; filter with **Tiling** or `is:tileable`.
- **Right-click menus.** Show in Explorer, Copy path, **Copy asset name**, Cut, Copy and Paste for assets and folders, and **Refresh folder**.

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
- **Drag and drop** tiles straight onto objects in Blender, or into the DAZ viewport. Hold Shift while dragging to drag the original files (for Explorer or other apps).

## Install and run (Windows)

1. Install Python 3.10 or newer from python.org and tick **Add python.exe to PATH**.
2. Unzip AssetLoom and double-click **`run.bat`**. The first launch installs its requirements into a private `.venv` folder. After an update, run.bat installs any new requirements automatically.
3. Click **Add folder**, use **File > Find DAZ content libraries**, or click **Online**.

On macOS or Linux, use `./run.sh`. To build a standalone `.exe`, run `run.bat` once, then run `build_exe.bat`.

To get rendered thumbnails and FBX/.blend previews in 3D, install Blender. AssetLoom finds it automatically; if it doesn't, set the path in *Settings > Blender*.

## Connect Blender (4.2 or newer)

1. In AssetLoom, click **Blender add-on** in the toolbar and drag the zip into your Blender window. Blender installs it as an extension. (Or in Blender: **Edit > Preferences > Get Extensions > ⌄ > Install from Disk** and pick the zip.)
2. Drag tiles from AssetLoom onto objects in the viewport, or browse in the **N sidebar > AssetLoom** tab.
3. **Send to Blender** still works too: while Blender is open, anything you send is imported within a second.

## Connect DAZ Studio (4.x)

1. In AssetLoom, click **DAZ scripts** in the toolbar and **Install**. The scripts appear in DAZ Studio's Content Library under *Scripts > AssetLoom*.
2. **AssetLoom Browser**: open it whenever you want to pick assets inside DAZ.
3. **AssetLoom Listener**: double-click once per session. Then **Send to DAZ** and dragging tiles onto DAZ (with *Drag to: DAZ Studio*) load straight into your scene.
4. **AssetLoom Import Queue** loads whatever is waiting, on demand. Right-click any of them > *Create Custom Action* for a menu item or toolbar button.

## How the bridge works

AssetLoom writes one small JSON job per asset into `~/.assetloom/queue/blender` or `~/.assetloom/queue/daz`. The host script imports it and deletes it; failed jobs move to `failed/`. No network ports are used.

## Project layout

```
assetloom/
  classify.py        texture-map / DAZ type recognition
  scanner.py         parallel, network-friendly folder walking and grouping
  db.py              SQLite index, FTS5 + Pro Search, collections, colours, .duf cache
  query.py           Pro Search parser
  thumbs.py          thumbnails, HDR decoding, dominant colour, seamless check
  model_preview.py   shaded model thumbnails without Blender
  render.py          background-Blender thumbnail renders and GLB conversion
  fileops.py         folder management (Recycle Bin deletes)
  sync.py            cloud sync, team sharing, asset packs
  online.py          Poly Haven and ambientCG clients
  create_textures.py PBR from photo / procedural
  create_models.py   primitives, reliefs, image cards (OBJ writer)
  mcp_server.py      MCP server for AI assistants
  services.py        shared operations
  ui/                main window, 3D viewer, online browser, dialogs
hosts/blender/       Blender add-on (extension: drag and drop, sidebar browser), thumbnail renderer, GLB converter
hosts/daz/           DAZ Studio scripts (shared core + Browser, Listener, Import Queue)
tests/               pytest suite (python -m pytest)
```
