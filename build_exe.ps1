# Genera Verto.exe (un solo archivo, sin instalar Python) en dist\
# Builds Verto.exe (single file, no Python needed) into dist\
# Uso / Usage: .\build_exe.ps1
#   Requiere / Requires: python -m venv .venv; .venv\Scripts\pip install -e .[dev] pyinstaller
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Los tests han fallado / tests failed' }

& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\verto.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller ha fallado / failed' }

$version = (& $py -c "import verto; print(verto.__version__)").Trim()
Copy-Item dist\Verto.exe "dist\Verto-$version-windows.exe" -Force
Write-Host "Listo / Done: dist\Verto-$version-windows.exe"
