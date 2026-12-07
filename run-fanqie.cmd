@echo off
setlocal
set "PYTHONIOENCODING=utf-8"
if "%~1"=="" (
    python -B "%~dp0fanqie_tasks.py" run-all
) else (
    python -B "%~dp0fanqie_tasks.py" %*
)
exit /b %errorlevel%
