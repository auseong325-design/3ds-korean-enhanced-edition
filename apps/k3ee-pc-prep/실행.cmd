@echo off
setlocal
set "K3EE_PREP_PY=%~dp0..\..\.venv\Scripts\pythonw.exe"
if not exist "%K3EE_PREP_PY%" (
    echo Project Python environment is missing. See README.md in this folder.
    pause
    exit /b 1
)
start "" "%K3EE_PREP_PY%" "%~dp0app.py"
