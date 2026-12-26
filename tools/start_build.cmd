@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0.." || exit /b 1
set "result=1"
set "runtime="
set "compatible="
set "interactive="
if "%~2"=="" set "interactive=1"
for /f "tokens=2 delims=:" %%C in ('chcp') do set "original=%%C"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
if not defined VIRTUAL_ENV set "VIRTUAL_ENV=.venv"
for %%P in ("build\qt-env\Scripts\python.exe" ".venv\Scripts\python.exe" "build\screen-axis14\venv\Scripts\python.exe" "venv\Scripts\python.exe" "%VIRTUAL_ENV%\Scripts\python.exe") do (
    if not defined runtime if exist "%%~fP" (
        "%%~fP" -B -X utf8 -m tools.build_runner probe >nul 2>nul
        if errorlevel 10 set "compatible=%%~fP"
        if not errorlevel 1 set "runtime=%%~fP"
    )
)
if not defined runtime goto missing
"%runtime%" -B -X utf8 -m tools.build_runner %*
set "result=%errorlevel%"
goto finish
:missing
if defined compatible "%compatible%" -B -X utf8 -m tools.build_runner probe
echo Нужен CPython 3.14.5 x64 в build\qt-env или .venv с зависимостями из requirements.txt.
echo Инструкция — docs\BUILD_AND_RELEASE.md
:finish
if defined interactive pause
if defined original chcp %original% >nul
popd
exit /b %result%
