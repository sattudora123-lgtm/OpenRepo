@echo off
setlocal EnableExtensions
title OpenRepo Launcher
cd /d "%~dp0"

set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
set "BACKEND=%ROOT%\backend"
set "FRONTEND=%ROOT%\frontend"
set "PY=python"

if exist "%ROOT%\.venv\Scripts\python.exe" set "PY=%ROOT%\.venv\Scripts\python.exe"
if exist "%BACKEND%\.venv\Scripts\python.exe" set "PY=%BACKEND%\.venv\Scripts\python.exe"

where "%PY%" >nul 2>nul
if errorlevel 1 (
  echo [OpenRepo] Python was not found. Install it or create .venv in the project root.
  pause
  exit /b 1
)

echo ============================================
echo    OpenRepo  -  backend :8000   UI :3000
echo ============================================
echo.

call :portopen 8000
if errorlevel 1 (
  echo [1/3] Starting backend...
  start "OpenRepo Backend" /D "%BACKEND%" cmd /k "%PY% -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
) else (
  echo [1/3] Backend already listening on :8000 - reusing it.
)

call :waitfor "http://127.0.0.1:8000/health" 90
if errorlevel 1 (
  echo.
  echo [ERROR] Backend did not become healthy within 90s.
  echo         Check the "OpenRepo Backend" window for the traceback.
  pause
  exit /b 1
)
echo       Backend healthy at http://127.0.0.1:8000

call :portopen 3000
if errorlevel 1 (
  echo [2/3] Starting frontend...
  if exist "%FRONTEND%\node_modules" (
    start "OpenRepo Frontend" /D "%FRONTEND%" cmd /k "npm run dev"
  ) else (
    echo       node_modules missing - installing dependencies first...
    start "OpenRepo Frontend" /D "%FRONTEND%" cmd /k "npm install && npm run dev"
  )
) else (
  echo [2/3] Frontend already listening on :3000 - reusing it.
)

call :waitfor "http://localhost:3000" 180
if errorlevel 1 (
  echo       [WARN] UI still compiling; opening the browser anyway.
) else (
  echo       Frontend ready at http://localhost:3000
)

echo [3/3] Opening browser...
start "" "http://localhost:3000"

echo.
echo OpenRepo is running:
echo    UI  -^> http://localhost:3000
echo    API -^> http://127.0.0.1:8000/docs
echo.
echo Close the two server windows, or run Stop-OpenRepo.bat, to shut down.
timeout /t 6 >nul 2>nul || ping -n 7 127.0.0.1 >nul
exit /b 0

:portopen
powershell -NoProfile -Command "try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1',%1); $c.Close(); exit 0 } catch { exit 1 }"
exit /b %errorlevel%

:waitfor
powershell -NoProfile -Command "$d=(Get-Date).AddSeconds(%2); while((Get-Date) -lt $d){ try { $r=Invoke-WebRequest -UseBasicParsing -Uri '%1' -TimeoutSec 3; if($r.StatusCode -ge 200 -and $r.StatusCode -lt 500){ exit 0 } } catch {}; Start-Sleep -Milliseconds 500 }; exit 1"
exit /b %errorlevel%
