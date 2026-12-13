@echo off
rem Builds a standalone AssetLoom.exe folder in dist\AssetLoom (needs run.bat to have run once).
cd /d "%~dp0"
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name AssetLoom ^
  --add-data "hosts;hosts" --collect-submodules OpenGL --collect-submodules trimesh ^
  --collect-submodules mcp --hidden-import assetloom.mcp_server assetloom\__main__.py
echo Built dist\AssetLoom\AssetLoom.exe
pause
