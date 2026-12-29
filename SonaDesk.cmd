@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not defined SONADESK_PYTHON set "SONADESK_PYTHON=python"
"%SONADESK_PYTHON%" -B -X utf8 "ui\app.py" %*
if errorlevel 1 (
    echo SonaDesk failed to start. Check Python/PySide6 or run SonaDesk-Codex.cmd --check.
    pause
    popd
    exit /b 1
)
popd
exit /b 0
