@echo off
cd /d "%~dp0"
python -B workspace.py
if errorlevel 1 pause
