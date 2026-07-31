@echo off
cd /d "%~dp0"

@REM uv run python -m nuitka --standalone main.py --enable-plugin=tk-inter --windows-disable-console
uv run python -m nuitka --standalone main.py --enable-plugin=tk-inter --windows-console-mode=disable
