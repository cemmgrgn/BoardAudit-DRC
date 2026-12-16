@echo off
rem BoardAudit-DRC
rem  Double-click : starts the local web UI server and opens it in your browser. Close this window to stop.
rem  Drag & drop  : drop a project folder / .PrjPcb / .kicad_pro / .kicad_pcb file to generate a report directly.
chcp 65001 >nul
title BoardAudit-DRC
cd /d "%~dp0"
python -m boardaudit_drc %*
if errorlevel 1 pause
