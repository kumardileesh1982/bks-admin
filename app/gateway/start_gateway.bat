@echo off
cd /d "%~dp0"
:again
py -3 bks_gateway.py
echo The gateway stopped. It starts again in 10 seconds. Close this window to stop it.
timeout /t 10
goto again
