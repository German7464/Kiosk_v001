@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
chcp 65001 >nul
set "result=1"
for %%P in ("build\screen-axis14\venv\Scripts\python.exe" ".venv\Scripts\python.exe") do (
    if exist "%%~fP" (
        "%%~fP" -E -s -B -X utf8 -m tools.build_backup_check
        goto finished
    )
)
echo Нужен Python проекта. См. docs\BUILD_AND_RELEASE.md
goto stop
:finished
set "result=%errorlevel%"
:stop
popd
if /i not "%~1"=="--batch" pause
exit /b %result%
