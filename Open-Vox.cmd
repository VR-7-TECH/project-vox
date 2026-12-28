@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist "app\tools\phone_window.py" cd /d app
if not exist "tools\phone_window.py" goto missing
echo Opening Project Vox. No typing needed here.
echo Windows will close this window when the form launches.
if not exist ".venv\Scripts\pythonw.exe" (
  echo Preparing the local Python environment...
  py -3.12 -I -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -I -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r requirements.lock
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -I -B tools\phone_window.py --check
if errorlevel 1 goto failed
start "" ".venv\Scripts\pythonw.exe" -I -B tools\phone_window.py
if errorlevel 1 goto failed
exit /b 0
:missing
echo Right-click the Vox ZIP in Downloads and choose Extract All. Open the extracted folder.
pause
exit /b 1
:failed
echo Vox could not open. Check the internet connection and Python 3.12 with Tk.
echo Do not dial or share any credentials.
pause
exit /b 1
