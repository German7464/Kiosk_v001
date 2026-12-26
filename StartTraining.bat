@echo off
setlocal EnableExtensions DisableDelayedExpansion
if exist "%~dp0build\axis-training\use-adb-5041.local" (
    set "ADB_SERVER_SOCKET=tcp:127.0.0.1:5041"
    set "ANDROID_ADB_SERVER_PORT=5041"
)
set "station=%~dp0build\axis-training\bundle\station-v2\ScreenAxisTraining\ScreenAxisTraining.exe"
if not exist "%station%" goto missing
start "" "%station%"
exit /b %errorlevel%

:missing
chcp 65001 >nul
echo Нужна лабораторная сборка ScreenAxisTraining. См. docs\TESTING.md.
pause
exit /b 1
