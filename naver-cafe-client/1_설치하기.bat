@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Installing required packages...
python -m pip install --upgrade pip
python -m pip install "requests>=2.31"
if errorlevel 1 (
  echo.
  echo [ERROR] Install failed. Check that Python is installed with "Add python.exe to PATH".
  pause
  exit /b 1
)
rem Optional: reading cookies straight from Chrome. Failure here is fine.
python -m pip install "rookiepy>=0.5" "browser_cookie3>=0.20"
echo.
echo Done. Now put cookie.txt in this folder and run the start file.
pause
