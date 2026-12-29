@echo off
cd /d "%~dp0"
if exist "venv\Scripts\pythonw.exe" if not exist "venv\installing.txt" goto start

echo First start: installing Jarvis, it takes a few minutes...
set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>nul
if errorlevel 1 (
    echo.
    echo Python is not installed. Get it from https://www.python.org/downloads/
    pause
    exit /b 1
)
%PY% -m venv venv
if errorlevel 1 goto failed
echo installing> "venv\installing.txt"
"venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
"venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-deps piper-tts==1.9.2
if errorlevel 1 goto failed
del "venv\installing.txt"

:start
start "" "venv\Scripts\pythonw.exe" jarvis.py
exit /b 0

:failed
echo.
echo Something went wrong. Check the internet and run this file again.
pause
exit /b 1