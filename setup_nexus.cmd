@echo off
title NEXUS TRADING TERMINAL - INITIAL SETUP
echo ===================================================
echo   NEXUS TRADING TERMINAL - ENVIRONMENT SETUP
echo ===================================================
echo.

:: Check if Python is installed
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in your PATH!
    echo Please install Python 3.10 or 3.11 from python.org and try again.
    pause
    exit /b 1
)

echo [1/3] Creating Python Virtual Environment in ml-backend...
cd ml-backend
python -m venv .venv
if %errorlevel% neq 0 (
    echo [ERROR] Failed to create virtual environment!
    pause
    exit /b 1
)
echo.

echo [2/3] Upgrading pip and installing required packages...
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install requirements!
    pause
    exit /b 1
)
echo.

echo [3/3] Running mathematical indicators sanity tests...
python -m pytest tests/test_parity.py
if %errorlevel% neq 0 (
    echo [WARNING] Test suite did not pass perfectly, but environment is set up.
) else (
    echo [SUCCESS] All indicator tests passed with 100%% parity!
)
echo.

echo ===================================================
echo   SETUP COMPLETED SUCCESSFULLY!
echo   You can now run 'start_nexus.cmd' to boot the bot.
echo ===================================================
pause
