# Buduje Studio-HD.exe (PyInstaller) i instalator (Inno Setup 6).
# Uzycie (z katalogu projektu):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install --disable-pip-version-check -q pyinstaller
python packaging\make_icon.py
python -m PyInstaller packaging\studio_hd.spec --noconfirm --distpath build\dist --workpath build\work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller nie powiodl sie" }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Brak Inno Setup 6 - zainstaluj: winget install JRSoftware.InnoSetup" }
& $iscc packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Budowanie instalatora nie powiodlo sie" }
Get-ChildItem build\installer\*.exe | ForEach-Object { "Gotowe: $($_.FullName)  ($([int]($_.Length / 1MB)) MB)" }
