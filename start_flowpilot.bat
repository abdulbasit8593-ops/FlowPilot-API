@echo off
rem Start FlowPilot-Extension under its supervisor. It drives Google Flow in your own Chrome through the FlowPilot
rem extension. If a legacy FlowPilot instance is running on port 8001, this one starts in TEST mode with its own data folder;
rem when the old one is closed, this one uses your real kits and projects and also answers on port 8001.
cd /d "%~dp0"
title FlowPilot-Extension (supervised)
".venv\Scripts\python.exe" supervise.py
pause
