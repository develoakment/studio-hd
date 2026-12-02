# Buduje Studio-HD.exe (PyInstaller) i instalator (Inno Setup 6).
# Uzycie (z katalogu projektu):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install --disable-pip-version-check -q pyinstaller
python packaging\make_icon.py
python -m PyInstaller packaging\studio_hd.spec --noconfirm --distpath build\dist --workpath build\work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller nie powiodl sie" }

# Test zbudowanej aplikacji: grafika + Tryb Wideo (probka, napis, przejscie, eksport 2 s, wyjscie dzwieku).
# Dane programu ida do build\selftest\data - biblioteka uzytkownika nie jest ruszana.
$st = Join-Path $root "build\selftest"
if (Test-Path $st) { Remove-Item -Recurse -Force $st }
$p = Start-Process -FilePath "build\dist\Studio-HD\Studio-HD.exe" -ArgumentList "--selftest", "`"$st`"" -Wait -PassThru
Get-Content (Join-Path $st "selftest.txt") -Encoding UTF8
if ($p.ExitCode -ne 0) { throw "Selftest zbudowanej aplikacji nie powiodl sie (kod $($p.ExitCode))" }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Brak Inno Setup 6 - zainstaluj: winget install JRSoftware.InnoSetup" }
if (Test-Path build\installer) { Remove-Item build\installer\* -Force }   # stare wersje nie trafiaja do sum
# Strona modeli mowy w instalatorze (etap 31): stt_models.iss z manifestu programu (resources\stt\models.json)
python tools\stt_models_iss.py
if ($LASTEXITCODE -ne 0) { throw "Generowanie packaging\stt_models.iss nie powiodlo sie" }
& $iscc packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Budowanie instalatora nie powiodlo sie" }
$sums = @()
Get-ChildItem build\installer\Studio-HD-Setup-*.exe | ForEach-Object {
    $h = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
    $sums += "$h  $($_.Name)"
    "Gotowe: $($_.FullName)  ($([math]::Round($_.Length / 1MB, 1)) MB)  SHA-256 $h"
}
$sums | Set-Content build\installer\SHA256SUMS.txt -Encoding ASCII
