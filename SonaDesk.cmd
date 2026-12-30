@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not defined SONADESK_PYTHON set "SONADESK_PYTHON=python"
"%SONADESK_PYTHON%" -B -X utf8 "ui\app.py" %*
if errorlevel 1 (
    echo Sona failed to start. Check Python 3.11+ or set SONADESK_PYTHON.
    pause
    popd
    exit /b 1
)
popd
exit /b 0
