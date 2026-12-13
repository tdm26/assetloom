# AssetLoom

A local 3D asset library for **Blender** and **DAZ Studio**. Point it at the folders where your downloads pile up and it finds the materials, models, HDRIs and DAZ content inside them. Then you can search, preview, tag and favorite them, and send any of them into Blender or DAZ Studio with one click.

Files stay where they are. AssetLoom only builds an index in `~/.assetloom`.

## Features

- **Scans any folder**, including Downloads, external drives and network shares, and indexes the files in place.
- **Groups PBR texture sets** into one material, whatever the naming scheme: `_Albedo/_BaseColor/_diff/_COL/_d`, `_Normal/_nor_gl/_NRM`, `_Roughness/_rough`, `_Metallic`, `_AO`, `_Height/_disp`, `_Opacity`, `_Emission`, `_Gloss`, `_Specular` and packed `_ARM/_ORM`. Resolution tags (1K–16K) and Poliigon-style `_METALNESS` suffixes are handled.
- **Recognizes models** (`.blend .fbx .obj .glb .gltf .usd* .abc .stl .ply .dae .3ds .x3d`). It merges one mesh shipped in several formats into a single asset and attaches its textures, whether they sit next to it or in a `textures/` or `maps/` subfolder.
- **Recognizes HDRIs** (`.hdr`, `.exr`) and pairs them with their tonemapped preview JPGs.
- **Understands DAZ Studio content libraries.** It reads each `.duf` (plain or gzipped) to get its real type: Figure, Wardrobe, Pose, Material Preset, Light, Camera, Scene, Morph and so on. It uses DAZ's own `.duf.png` / `.tip.png` thumbnails and skips the `data/` support files unless you ask for them. It also picks up Poser files (`.pz2 .cr2 .pp2 .hr2 .mc6 ...`).
- **Builds previews automatically.** It uses the asset's own preview image if there is one. Otherwise it renders a lit swatch sphere for materials, tonemaps HDRIs, or draws a labeled placeholder.
- **Search and filters:** full-text search (SQLite FTS5) across names, folders and tags, and filters by type, DAZ category, file extension, library folder and favorites. You can sort by name, newest, size, type or recently used.
- **Details panel** with preview, size, resolution, maps, location and the file list, plus tags and favorites. Tags and favorites survive rescans.
- **Send to Blender:** the add-on builds a complete Principled BSDF node tree. It covers AO multiply, gloss→roughness inversion, DirectX→OpenGL normal flip, displacement, alpha and emission. It imports models and textures any untextured meshes, and sets an HDRI up as the world.
- **Send to DAZ Studio:** merges `.duf` files into the scene (presets apply to the current selection), imports OBJ/FBX, and applies PBR maps to the selected surfaces (Iray Uber).
- **Drag and drop** tiles straight into Blender, the DAZ viewport or Explorer.

## Install and run (Windows)

1. Install Python 3.10 or newer from python.org and tick **Add python.exe to PATH**.
2. Unzip AssetLoom anywhere and double-click **`run.bat`**. The first launch takes a minute while it installs PySide6, Pillow and numpy into a private `.venv` folder.
3. Click **Add folder** (or **File > Find DAZ content libraries**).

On macOS or Linux, use `./run.sh` instead.

To build a standalone `.exe`, run `run.bat` once, then run `build_exe.bat`.

## Connect Blender (4.2 or newer)

1. In AssetLoom: **Tools > Save Blender add-on (.zip)**.
2. In Blender: **Edit > Preferences > Add-ons > ▾ > Install from Disk**, pick the zip, and enable **AssetLoom Bridge**.
3. That's it. While Blender is open, anything you send with **Send to Blender** (or by double-clicking a tile) is imported within a second. The **N sidebar > AssetLoom** tab shows status and has a manual "Import Pending Assets" button.

Materials are assigned to the selected mesh objects. If nothing is selected, the material is created with a fake user so you can pick it from any material slot.

## Connect DAZ Studio (4.x)

1. In AssetLoom: **Tools > Save DAZ Studio scripts** and pick a folder. Your DAZ library's `Scripts` folder makes them show up in the Content Library.
2. In DAZ Studio, run **`AssetLoom Listener.dsa`** once per session (double-click it in the Content Library, or File > Open). Anything you **Send to DAZ** then loads automatically.
3. **`AssetLoom Import Queue.dsa`** imports whatever is waiting on demand. Give it a keyboard shortcut (Window > Workspace > Customize) as a reliable one-key fallback.

You can also drag a DAZ tile into the DAZ viewport, or use **Open with app**, which uses the `.duf` file association.

## How the bridge works

AssetLoom writes one small JSON job per asset into `~/.assetloom/queue/blender` or `~/.assetloom/queue/daz`, using an atomic rename. The host-side script imports the job and deletes it. Failed jobs are moved to `failed/` and the error is printed to the host's console. No network ports are used, and jobs wait safely if the host app isn't open yet.

## Project layout

```
assetloom/            desktop app (Python, PySide6, SQLite)
  classify.py         texture-map / DAZ type recognition
  scanner.py          folder walking and grouping into assets
  db.py               SQLite index, FTS5 search, favorites/tags
  thumbs.py           thumbnails (incl. a small Radiance .hdr decoder)
  bridge.py           job queue writer
  ui/main_window.py   the UI
hosts/blender/assetloom_bridge/   Blender add-on
hosts/daz/                        DAZ Studio scripts
tests/                            pytest suite (python -m pytest)
```

## Roadmap

- Rendered thumbnails for models and materials via headless Blender
- Built-in 3D preview viewer
- Collections and duplicate finder
- Reading DAZ product names from `Runtime/Support/*.dsx`
- Installer and auto-update
