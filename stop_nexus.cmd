@echo off
title NEXUS TRADING TERMINAL - SHUTDOWN
echo ===================================================
echo   SHUTTING DOWN NEXUS PYTHON-CORE SERVER...
echo ===================================================
echo.

:: Terminate any uvicorn/python process running on port 8000
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do (
    taskkill /f /pid %%a >nul 2>&1
    echo [SUCCESS] Terminated running server process with PID %%a
)

echo.
echo ===================================================
echo   NEXUS SERVER STOPPED SUCCESSFULLY.
echo ===================================================
timeout /t 3 >nul
