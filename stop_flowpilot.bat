@echo off
rem Stops FlowPilot-Extension when it was started from the desktop app "FlowPilot" (it has no console window to close).
rem Closes its supervisor and its server; your Chrome and the Flow tabs are left alone. Same as: launch_flowpilot.pyw --stop
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" launch_flowpilot.pyw --stop
