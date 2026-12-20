@echo off
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo Python non trovato. Installa Python 3.8 o superiore da https://www.python.org/downloads/
  pause
  exit /b 1
)
%PY% main.py
if errorlevel 1 pause
