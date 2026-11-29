@echo off
rem Ollama LAN Manager launcher
cd /d "%~dp0"
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
