@echo off
rem Instala el Python portable en la carpeta python\ de este proyecto (con todas las librerias). Doble clic.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_python.ps1"
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" echo. & echo *** Hubo un error en la instalacion (revisa el mensaje de arriba y tu conexion a internet). ***
if /i not "%~1"=="/sinpausa" pause
exit /b %ERR%
