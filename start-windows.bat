@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo Python 3.10 or newer with the Windows Python launcher is required.
    goto failed
)
py -3 -c "import openpyxl; from reporter import make_duration_reader; make_duration_reader()" >nul 2>&1
if errorlevel 1 (
    echo Installing Python dependencies for this app. Internet access may be needed.
    py -3 -m pip install -r requirements.txt
    if errorlevel 1 goto failed
)
py -3 web_app.py
if errorlevel 1 goto failed
popd
exit /b 0

:failed
popd
pause
exit /b 1
