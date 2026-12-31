@echo off
:: CapsuleMail web app, windowless, http://localhost:8480/ (loopback only). Re-running replaces it.
:: Usage: run-app.bat [--no-browser]     run-app.bat --stop
cd /d "%~dp0.."
if "%1"=="--stop" goto stop
python src\web.py --launch %*
if errorlevel 1 goto failed
exit /b 0
:stop
python src\web.py --stop
exit /b %ERRORLEVEL%
:failed
echo CapsuleMail did not start. See data\logs\
pause
exit /b 1
