# PyInstaller spec: builds dist/AssetLoom/AssetLoom.exe (one folder, starts fast).
# Run from the repo root:  pyinstaller packaging/assetloom.spec --noconfirm
import os
from PyInstaller.utils.hooks import collect_submodules

root = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = [(os.path.join(root, "hosts"), "hosts"), (os.path.join(root, "README.md"), "."),
         (os.path.join(root, "assetloom", "animation_take.py"), "assetloom"),     # Blender reads this file too
         (os.path.join(root, "assetloom", "animation_rig.py"), "assetloom"),      # and this one
         (os.path.join(root, "assetloom", "resources"), "assetloom/resources")]
datas = [d for d in datas if os.path.exists(d[0])]

a = Analysis([os.path.join(root, "assetloom", "__main__.py")],
             pathex=[root], datas=datas,
             hiddenimports=collect_submodules("assetloom") + ["watchdog.observers.read_directory_changes"],
             excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AssetLoom",
          console=False, icon=os.path.join(root, "packaging", "assetloom.ico")
          if os.path.exists(os.path.join(root, "packaging", "assetloom.ico")) else None)
coll = COLLECT(exe, a.binaries, a.datas, name="AssetLoom")
