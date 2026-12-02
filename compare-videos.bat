@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 compare_videos.py %*
if errorlevel 1 pause
popd
