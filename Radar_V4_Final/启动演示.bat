@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist "..\.venv\Scripts\python.exe" set "PY=..\.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "runtime\python.exe" set "PY=runtime\python.exe"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
echo Radar V4 - http://127.0.0.1:8540
echo Press Ctrl+C to stop the local server.
"%PY%" -B run_demo.py --server.address 127.0.0.1 --server.port 8540 --server.headless false --server.fileWatcherType none
if errorlevel 1 pause
