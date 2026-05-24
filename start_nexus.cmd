@echo off
title NEXUS TRADING TERMINAL - CONTROLLER
echo ===================================================
echo   STARTING NEXUS PYTHON-CORE ENGINE...
echo ===================================================
echo.

:: Launch the FastAPI server in a new window so logs are visible
start "NEXUS TRADING CORE SERVER" cmd /k "cd ml-backend && .venv\Scripts\activate && python -m uvicorn main:app --host localhost --port 8000"

echo Waiting for server to boot...
timeout /t 3 >nul

echo Opening live dashboard in default web browser...
start http://localhost:8000/

echo.
echo ===================================================
echo   NEXUS IS NOW ONLINE!
echo   - Web Dashboard: http://localhost:8000/
echo   - Heartbeat SSE: Active
echo.
echo   To stop the server at any time, close the other 
echo   window or run the 'stop_nexus.cmd' script.
echo ===================================================
