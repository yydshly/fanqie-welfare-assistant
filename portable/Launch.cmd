@echo off
setlocal DisableDelayedExpansion
set "APP_DIR=%~dp0"
if not exist "%APP_DIR%runtime\pythonw.exe" goto incomplete
if not exist "%APP_DIR%runtime\python313.dll" goto incomplete
if not exist "%APP_DIR%app\bootstrap.py" goto incomplete
set "PATH=%APP_DIR%runtime;%APP_DIR%adb;%SystemRoot%\System32;%SystemRoot%"
start "" "%APP_DIR%runtime\pythonw.exe" -B -I "%APP_DIR%app\bootstrap.py"
exit /b %errorlevel%

:incomplete
echo Incomplete portable package. Extract all files before launching.
pause
exit /b 1
