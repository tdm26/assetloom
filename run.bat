@echo off
rem AssetLoom launcher for Windows: creates a private Python environment on first run.
cd /d "%~dp0"
if not exist .venv (
    echo Setting up AssetLoom for the first time...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Python 3.10+ is required. Install it from https://www.python.org/downloads/ and tick "Add to PATH".
        pause
        exit /b 1
    )
    .venv\Scripts\python -m pip install --upgrade pip
    .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw -m assetloom
