@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not defined SONADESK_PYTHON set "SONADESK_PYTHON=python"
if /i "%~1"=="--check" (
    "%SONADESK_PYTHON%" -B -X utf8 "ui\check_setup.py" %~2 %~3
    goto finish
)
"%SONADESK_PYTHON%" -B -X utf8 "ui\feedback.py"
if errorlevel 1 (
    echo SonaDesk failed. Check Python and PySide6 or set SONADESK_PYTHON to a trusted python.exe.
    "%SONADESK_PYTHON%" -B -X utf8 "ui\check_setup.py"
    pause
    popd
    exit /b 1
)
:finish
set "result=%errorlevel%"
popd
exit /b %result%
