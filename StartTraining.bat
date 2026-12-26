@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "station=%~dp0build\axis-training\bundle\station-v2\ScreenAxisTraining\ScreenAxisTraining.exe"
if not exist "%station%" goto missing
start "" "%station%"
exit /b %errorlevel%

:missing
chcp 65001 >nul
echo Нужна лабораторная сборка ScreenAxisTraining. См. docs\TESTING.md.
pause
exit /b 1
