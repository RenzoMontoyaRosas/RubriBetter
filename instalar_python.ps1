# Instala un Python PORTABLE dentro de la carpeta del proyecto (carpeta python\) con todas las librerias.
# No toca el sistema: no usa el registro de Windows, ni PATH, ni carpetas de usuario (sin cache de pip).
# Se ejecuta con instalar_python.bat (doble clic). Para reinstalar desde cero, borra la carpeta python\ y vuelve a ejecutar.
$ErrorActionPreference = "Continue"     # los errores se revisan a mano ($LASTEXITCODE / try)
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Version = "3.12.10"
$Raiz    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py      = Join-Path $Raiz "python"
$Exe     = Join-Path $Py "python.exe"
$env:PIP_NO_CACHE_DIR = "1"          # nada de cache en AppData
$env:PYTHONNOUSERSITE = "1"          # nada de librerias del usuario
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"

Write-Host ""
Write-Host "=== Python portable para RubriBetter ===" -ForegroundColor Green
Write-Host "Carpeta: $Py"

# 1) Python embebible oficial (python.org)
if (-not (Test-Path $Exe)) {
    New-Item -ItemType Directory -Force -Path $Py | Out-Null
    $zip = Join-Path $Py "python-embed.zip"
    $url = "https://www.python.org/ftp/python/$Version/python-$Version-embed-amd64.zip"
    Write-Host "1/4 Descargando Python $Version ..."
    try {
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -ErrorAction Stop
        Expand-Archive -Path $zip -DestinationPath $Py -Force -ErrorAction Stop
    } catch { Write-Host "No se pudo descargar/descomprimir Python: $_" -ForegroundColor Red; exit 1 }
    Remove-Item $zip -Force
} else {
    Write-Host "1/4 Python ya esta en la carpeta python\ (se reutiliza)"
}

# 2) Que use su propia carpeta de librerias (python\Lib\site-packages) y la carpeta del proyecto
$pth = Get-ChildItem -Path $Py -Filter "python3*._pth" | Select-Object -First 1
$zipStd = (Get-ChildItem -Path $Py -Filter "python3*.zip" | Select-Object -First 1).Name
@($zipStd, ".", "Lib\site-packages", "..", "import site") | Set-Content -Path $pth.FullName -Encoding ASCII
New-Item -ItemType Directory -Force -Path (Join-Path $Py "Lib\site-packages") | Out-Null
Write-Host "2/4 Configurado $($pth.Name)"

# 3) pip dentro del Python portable
if (-not (Test-Path (Join-Path $Py "Lib\site-packages\pip"))) {
    Write-Host "3/4 Instalando pip ..."
    $getpip = Join-Path $Py "get-pip.py"
    try { Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getpip -UseBasicParsing -ErrorAction Stop }
    catch { Write-Host "No se pudo descargar get-pip.py: $_" -ForegroundColor Red; exit 1 }
    & $Exe $getpip --no-warn-script-location --no-cache-dir
    if ($LASTEXITCODE -ne 0) { Write-Host "No se pudo instalar pip" -ForegroundColor Red; exit 1 }
    Remove-Item $getpip -Force
} else {
    Write-Host "3/4 pip ya esta instalado"
}

# 4) Librerias del proyecto (requirements.txt) DENTRO de python\Lib\site-packages
Write-Host "4/4 Instalando librerias (fastapi, uvicorn, pymupdf, openpyxl, ...) ..."
& $Exe -m pip install --no-warn-script-location --no-cache-dir --upgrade -r (Join-Path $Raiz "requirements.txt")
if ($LASTEXITCODE -ne 0) { Write-Host "No se pudieron instalar las librerias" -ForegroundColor Red; exit 1 }

& $Exe -c "import sys, fastapi, uvicorn, pymupdf, openpyxl, pypdf, httpx, multipart, sqlite3; print('OK  Python', sys.version.split()[0], '| SQLite', sqlite3.sqlite_version, '| en', sys.prefix)"
if ($LASTEXITCODE -ne 0) { Write-Host "La verificacion fallo" -ForegroundColor Red; exit 1 }
Write-Host ""
Write-Host "Listo. Para abrir la app: doble clic en iniciar.bat" -ForegroundColor Green
