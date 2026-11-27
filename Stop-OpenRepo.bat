@echo off
setlocal EnableExtensions
title OpenRepo Stopper

echo Stopping OpenRepo servers on ports 8000 and 3000...
set "FOUND=0"

for /f "tokens=5" %%p in ('netstat -ano ^| findstr /R /C:"LISTENING" ^| findstr /C:":8000" /C:":3000"') do (
  taskkill /PID %%p /T /F >nul 2>nul
  if not errorlevel 1 (
    echo    stopped PID %%p
    set "FOUND=1"
  )
)

if "%FOUND%"=="0" (
  echo    nothing was listening on 8000 or 3000.
) else (
  echo    done.
)
timeout /t 3 >nul 2>nul || ping -n 4 127.0.0.1 >nul
exit /b 0
