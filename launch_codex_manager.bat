@echo off
setlocal

cd /d "%~dp0"

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
  "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%~dp0codex_session_manager.py"
  exit /b %errorlevel%
)

py -3 --version >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0codex_session_manager.py"
  exit /b %errorlevel%
)

python --version >nul 2>&1
if not errorlevel 1 (
  python "%~dp0codex_session_manager.py"
  exit /b %errorlevel%
)

echo Python 3.10 or newer was not found on this machine.
echo.
echo Install Python 3.10 or newer from https://www.python.org/downloads/windows/
echo During install, enable "Add python.exe to PATH".
echo.
echo After that, run this file again:
echo %~f0
pause
exit /b 1
