@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
chcp 65001 >nul
title SCREEN AXIS - Android PKCS12
set "action=%~1"
if not defined action set "action=setup"
set "result=1"
for %%P in ("build\screen-axis14\venv\Scripts\python.exe" ".venv\Scripts\python.exe") do (
    if exist "%%~fP" (
        "%%~fP" -I -B -X utf8 tools\android_key.py "%action%"
        goto finished
    )
)
echo Required Python environment missing. See docs\BUILD_AND_RELEASE.md
goto stop
:finished
set "result=%errorlevel%"
:stop
popd
pause
exit /b %result%
