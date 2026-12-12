@echo off
chcp 65001 >nul
title Pharmacy / ፋርማሲ
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Download it from https://www.python.org/downloads/
  echo During setup, tick "Add Python to PATH", then run this file again.
  pause
  exit /b 1
)

if not exist venv (
  echo First run: setting up, this needs internet once...
  python -m venv venv
  call venv\Scripts\activate
  pip install -r requirements.txt waitress
) else (
  call venv\Scripts\activate
)

echo.
echo Pharmacy is starting at http://localhost:5000  (close this window to stop it)
start "" http://localhost:5000
waitress-serve --listen=0.0.0.0:5000 --call pharmacy:create_app
pause
