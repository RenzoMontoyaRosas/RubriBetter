@echo off
rem Abre RubriBetter con el Python portable de la carpeta python\ (http://localhost:8002). Ctrl+C para detener.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONNOUSERSITE=1
set PYTHONUTF8=1
if not exist "python\python.exe" (
    echo No esta el Python portable: se instala una sola vez...
    call "%~dp0instalar_python.bat" /sinpausa || goto :fin
)
"python\python.exe" app\main.py
:fin
pause
