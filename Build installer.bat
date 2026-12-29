@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo Run "Start Jarvis.bat" first.
    pause
    exit /b 1
)
"venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q pyinstaller==6.22.3
"venv\Scripts\python.exe" -X utf8 installer\build.py
pause
