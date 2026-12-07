@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "APP_DIR=%~dp0"
if not exist "%APP_DIR%runtime\python.exe" goto incomplete
if not exist "%APP_DIR%runtime\python313.dll" goto incomplete
if not exist "%APP_DIR%app\bootstrap.py" goto incomplete
set "PATH=%APP_DIR%runtime;%APP_DIR%adb;%SystemRoot%\System32;%SystemRoot%"
"%APP_DIR%runtime\python.exe" -B -I -X utf8 "%APP_DIR%app\bootstrap.py" --check
set "CHECK_RC=%errorlevel%"
if /i not "%~1"=="--no-pause" pause
exit /b %CHECK_RC%

:incomplete
echo Incomplete portable package. Extract all files before running the check.
if /i not "%~1"=="--no-pause" pause
exit /b 1
