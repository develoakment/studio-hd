# Test instalatora na czystym Windows (Windows Sandbox - bez Pythona, bez sterownikow karty).
# Wymaga funkcji "Windows Sandbox" (Windows 10/11 Pro: Wlacz lub wylacz funkcje systemu Windows).
# Uzycie (po packaging\build.ps1):  powershell -ExecutionPolicy Bypass -File packaging\sandbox_test.ps1 [-Network]
# Wynik: build\sandbox\ (install.log, st_auto\selftest.txt, st_mf\selftest.txt, rc_*.txt) - Sandbox zamknij recznie.
# Instalacja z /MODELS=tiny (etap 31): bez sieci (domyslnie) - model nie pobrany, instalacja konczy sie (kod 0);
# z -Network - model w %LOCALAPPDATA%\StudioHD\models\whisper\tiny\ (z .ok), selftest uzywa go do rozpoznawania mowy.
param([switch]$Network)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$setup = Get-ChildItem (Join-Path $root "build\installer\Studio-HD-Setup-*.exe") | Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $setup) { throw "Brak instalatora - najpierw packaging\build.ps1" }
if (-not (Test-Path "$env:WINDIR\System32\WindowsSandbox.exe")) { throw "Windows Sandbox nie jest wlaczony" }
$res = Join-Path $root "build\sandbox"
if (Test-Path $res) { Remove-Item -Recurse -Force $res }
New-Item -ItemType Directory $res | Out-Null

# W Sandboksie: instalacja dla biezacego uzytkownika (bez pytan), selftest automatyczny + x264, osobno Media Foundation.
$exe = '%LOCALAPPDATA%\Programs\Studio-HD\Studio-HD.exe'
@"
C:\setup\$($setup.Name) /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /MODELS=tiny /LOG=C:\result\install.log
echo %ERRORLEVEL% > C:\result\rc_install.txt
if exist "%LOCALAPPDATA%\StudioHD\models\whisper\tiny\.ok" (echo tak > C:\result\model_tiny.txt) else (echo nie > C:\result\model_tiny.txt)
start "" /wait "$exe" --selftest C:\result\st_auto auto,libx264
echo %ERRORLEVEL% > C:\result\rc_auto.txt
start "" /wait "$exe" --selftest C:\result\st_mf h264_mf
echo %ERRORLEVEL% > C:\result\rc_mf.txt
echo done > C:\result\done.txt
"@ | Set-Content (Join-Path $res "run.cmd") -Encoding ASCII

$wsb = Join-Path $res "studio-hd.wsb"
@"
<Configuration>
  <Networking>$(if ($Network) { "Default" } else { "Disable" })</Networking>
  <MappedFolders>
    <MappedFolder><HostFolder>$($setup.DirectoryName)</HostFolder><SandboxFolder>C:\setup</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$res</HostFolder><SandboxFolder>C:\result</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>cmd /c C:\result\run.cmd</Command></LogonCommand>
</Configuration>
"@ | Set-Content $wsb -Encoding UTF8

Start-Process $wsb
"Sandbox uruchomiony. Czekam na wynik w $res ..."
$deadline = (Get-Date).AddMinutes(15)
while (-not (Test-Path (Join-Path $res "done.txt")) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
foreach ($n in "install", "auto", "mf") {
    $f = Join-Path $res "rc_$n.txt"
    "$n : kod " + $(if (Test-Path $f) { (Get-Content $f).Trim() } else { "brak" })
}
$m = Join-Path $res "model_tiny.txt"
"model tiny pobrany: " + $(if (Test-Path $m) { (Get-Content $m).Trim() } else { "brak" }) + $(if ($Network) { " (oczekiwane: tak)" } else { " (oczekiwane: nie - brak sieci)" })
foreach ($d in "st_auto", "st_mf") {
    $f = Join-Path $res "$d\selftest.txt"
    if (Test-Path $f) { "--- $d"; Get-Content $f -Encoding UTF8 }
}
"Dalej recznie w Sandboksie: uruchom Studio-HD, Tryb Wideo, import MP4, odtwarzanie z dzwiekiem, eksport, zapis/odczyt projektu."
