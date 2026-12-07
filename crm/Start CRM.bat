@echo off
rem Windows: double-click this file to start the CRM.
cd /d "%~dp0"
py -3 server.py || python server.py
pause
