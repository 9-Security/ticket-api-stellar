@echo off
setlocal
set ROOT=%~dp0
cd /d %ROOT%
if not exist .venv\Scripts\python.exe (
  echo Run setup.ps1 first
  exit /b 1
)
set PY=.venv\Scripts\python.exe
if "%1"=="" goto help
if "%1"=="verify" (
  %PY% scripts\verify_connection.py %2 %3 %4 %5 %6 %7 %8 %9
  exit /b %ERRORLEVEL%
)
if "%1"=="monthly" (
  shift
  %PY% scripts\generate_monthly_report.py %1 %2 %3 %4 %5 %6 %7 %8 %9
  exit /b %ERRORLEVEL%
)
if "%1"=="report" (
  shift
  %PY% scripts\generate_monthly_report.py %1 %2 %3 %4 %5 %6 %7 %8 %9
  exit /b %ERRORLEVEL%
)
:help
echo darktrace-report: run.bat verify ^| run.bat monthly --start 2026-05-01 --end 2026-05-31
exit /b 0
