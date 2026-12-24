@echo off
rem AssetLoom launcher for Windows: creates a private Python environment on first run
rem and installs new requirements automatically after an update.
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
)
fc /b requirements.txt .venv\installed-requirements.txt >nul 2>&1
if errorlevel 1 (
    echo Installing AssetLoom requirements...
    .venv\Scripts\python -m pip install -r requirements.txt && copy /y requirements.txt .venv\installed-requirements.txt >nul
)
rem Offline during an update: start with what is there, and try again at the next start.
if not exist .venv\installed-requirements.txt (pause & exit /b 1)
start "" .venv\Scripts\pythonw -m assetloom %*
