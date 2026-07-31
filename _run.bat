@echo off
cd /d "%~dp0"

@REM check if uv is installed
where uv >nul 2>&1
if errorlevel 1 (
    echo uv is not installed.
    echo Please install uv from https://docs.astral.sh/uv/getting-started/installation/ and ensure it is in your PATH.
    pause
    exit /b 1
)

start "" uv run main.py
