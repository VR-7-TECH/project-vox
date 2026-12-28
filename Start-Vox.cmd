@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "VOX_MODE=local"
set "VOX_MIC=0"
set "REQ=requirements.lock"
if /i "%~1"=="voice" (
  set "VOX_MIC=1"
  set "REQ=requirements-voice.lock"
)
set "VOX_OPERATOR="
set "VOX_OPEN=1"
set "PORT=0"
echo Project Vox - The first setup downloads Python packages.
echo Keep this window open. No phone call or paid service will start.
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto pythonerror
)
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r "%REQ%"
if errorlevel 1 goto error
if /i "%~1"=="connection" (
  ".venv\Scripts\python.exe" -m tools.private_pilot --check-only
  if errorlevel 1 goto connectionerror
  pause
  exit /b 0
)
".venv\Scripts\python.exe" -m unittest discover -s tests -t .
if errorlevel 1 goto error
if /i "%~1"=="check" (
  echo LOCAL CHECK PASSED. No Twilio call, tunnel or account access.
  pause
  exit /b 0
)
if /i "%~1"=="pilot" (
  ".venv\Scripts\python.exe" -m tools.private_pilot --phone
  if errorlevel 1 goto error
  pause
  exit /b 0
)
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto error
exit /b 0
:connectionerror
echo Please share only the VOX- code. Leave Twilio disconnected.
pause
exit /b 1
:pythonerror
echo Install Python 3.12 using the Python install manager. See README.md.
:error
echo Start stopped. Read the first error above. Never share the private link.
pause
exit /b 1
