@echo off
rem Set the timeout of every job in a queue at once:  set_timeout.bat [SECONDS] [QUEUE or all]
rem Default: 18000 seconds (5 hours) for queue "ui". 0 = unlimited.
cd /d "%~dp0"
set "SECS=%~1"
if "%SECS%"=="" set "SECS=18000"
set "QUEUE=%~2"
if "%QUEUE%"=="" set "QUEUE=ui"
if /i "%QUEUE%"=="all" (set "SCOPE=--all") else (set SCOPE=--queue "%QUEUE%")
echo Set timeout = %SECS% seconds for every job in queue: %QUEUE%
echo Runs that are already Running keep their old timeout.
choice /m "Continue"
if errorlevel 2 exit /b 1
python "%~dp0tools\set_timeout.py" %SECS% %SCOPE%
set "RC=%errorlevel%"
echo.
if not "%RC%"=="0" echo Failed (exit code %RC%).
pause
exit /b %RC%
