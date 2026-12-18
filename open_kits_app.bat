@echo off
rem Opens the FlowPilot kit pages as their own app window: no tabs, no address bar, its own taskbar icon.
rem It is the same page as http://127.0.0.1:8002/kits/ (docs\UI_ARCHITECTURE.md, "Browser or desktop app").
rem FlowPilot must be running (start_flowpilot.bat in FlowPilot-Extension). Chrome first, else Edge.
set "URL=http://127.0.0.1:8002/kits/%~1"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if exist "%CHROME%" (
  start "" "%CHROME%" --app="%URL%" --window-size=1680,1020
  exit /b
)
if exist "%EDGE%" (
  start "" "%EDGE%" --app="%URL%" --window-size=1680,1020
  exit /b
)
start "" "%URL%"
