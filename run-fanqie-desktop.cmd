@echo off
setlocal
python -B -c "import tkinter, cv2" >nul 2>nul
if errorlevel 1 (
    echo Python 3.10+ with tkinter and opencv-python is required.
    echo Run: python -m pip install opencv-python
    pause
    exit /b 1
)
where pythonw.exe >nul 2>nul
if errorlevel 1 (
    python -B "%~dp0fanqie_desktop.py" %*
) else (
    start "" pythonw.exe -B "%~dp0fanqie_desktop.py" %*
)
