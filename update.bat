@echo off
rem Orch update: update every queue of an existing Orch install in one run. Asks for Administrator rights (UAC).
rem Run it from the folder of the new zip. It backs up orch.db, waits for running runs, runs setup.ps1 for each
rem installed queue (web page and screen helper included) and checks the result. Details: update.ps1, docs\MANUAL.md 1.3
rem Options: update.bat [-TestJob NAME] [-NoWait] [-Yes] [-Web]
setlocal
fltmc >nul 2>&1
if not errorlevel 1 goto elevated
echo Requesting Administrator rights...
if "%~1"=="" goto elevate_noargs
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
exit /b
:elevate_noargs
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
exit /b
:elevated
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
