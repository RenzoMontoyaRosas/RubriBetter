@echo off
rem Asistente del proyecto solo (sin la app): http://localhost:8003. Ctrl+C para detener.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONNOUSERSITE=1
set PYTHONUTF8=1
if not exist "python\python.exe" call "%~dp0instalar_python.bat" /sinpausa || goto :fin
"python\python.exe" chatbot.py
:fin
pause
