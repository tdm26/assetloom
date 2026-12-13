@echo off
rem Starts the AssetLoom MCP server (stdio). AI assistants launch this themselves;
rem see Tools > Connect AI assistants (MCP) in the app for the config to paste.
cd /d "%~dp0"
.venv\Scripts\python -m assetloom.mcp_server
