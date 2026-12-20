@echo off
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo Python non trovato.
  pause
  exit /b 1
)
%PY% -m pip install --upgrade playwright
%PY% -m playwright install chromium
echo.
echo Fatto: il downloader ora usa il browser headless.
pause
