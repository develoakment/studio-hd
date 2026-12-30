; Instalator Studio-HD (Inno Setup 6.5+)
; Budowanie: packaging\build.ps1  (albo: python tools\stt_models_iss.py && ISCC.exe packaging\installer.iss)
;
; Strona „Rozpoznawanie mowy” (etap 31): modele Whisper z manifestu programu (stt_models.iss – generowany z
; studio_hd\resources\stt\models.json) pobierane w trakcie instalacji do folderu, którego używa program
; (%LOCALAPPDATA%\StudioHD\models\whisper\<id>\ + znacznik .ok). Parametry wiersza poleceń:
;   /MODELS=small,medium,cuda   – co pobrać (przy cichej instalacji domyślnie nic; „none” = nic)
;   /NVIDIA=0|1                 – wymusza wynik wykrywania karty NVIDIA (testy)
;   /MODELSROOT=folder          – inny folder modeli (testy; działa też w deinstalatorze)
;
; Aktualizacja (jest już zainstalowany Studio-HD o tym samym AppId): bez strony wyboru folderu, nic nie jest
; zaznaczone do pobrania poza modelami, których poprzednia instalacja nie zdążyła pobrać (brak sieci, przerwanie).
; Modele pobrane wcześniej (instalatorem albo w programie) zostają i nie pobierają się drugi raz; model usunięty
; w Ustawieniach programu nie wraca. Dziennik (/LOG): „Aktualizacja: X → Y” albo „Nowa instalacja”.
;
; „Aktualizuj” w programie (studio_hd\update_check.py) uruchamia instalator z /SILENT /RELAUNCH=1:
;   /RELAUNCH=1 – po cichej instalacji uruchom program; gdy otwarte są inne okna Studio-HD (muteks
;                 StudioHD-Running), najpierw poproś o ich zamknięcie, zamiast zamykać je samemu

#ifndef AppName
  #define AppName "Studio-HD"
#endif
#ifndef AppGuid
  #define AppGuid "6F2B8C1E-4D7A-4B6E-9C21-5A1D3E7F9B42"
#endif
#define AppVersion "2.3.11"
#define AppExe "Studio-HD.exe"
; Testy instalatora bez ruszania prawdziwej instalacji: ISCC /DAppName=Studio-HD-Test /DAppGuid=<inny GUID> …

[Setup]
AppId={{{#AppGuid}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Studio-HD
AppPublisherURL=https://github.com/develoakment/studio-hd
AppSupportURL=https://github.com/develoakment/studio-hd/issues
AppUpdatesURL=https://github.com/develoakment/studio-hd/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; aktualizacja – do folderu poprzedniej instalacji, bez pytania o folder
DisableDirPage=auto
; instalacja dla bieżącego użytkownika (bez uprawnień administratora) lub dla wszystkich – wybór w oknie
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\build\installer
OutputBaseFilename=Studio-HD-Setup-{#AppVersion}
SetupIconFile=studio_hd.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; wyższe okno (modern ma domyślnie 120) – opisy modeli na stronie „Rozpoznawanie mowy” mają po 3 linie
WizardSizePercent=120,150
ChangesAssociations=yes
CloseApplications=yes
; pakiet przyspieszenia NVIDIA to koła Pythona (ZIP) – wypakowanie wymaga pełnej obsługi archiwów
ArchiveExtraction=full

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
polish.AssocShd=Otwieraj projekty .shd w Studio-HD
english.AssocShd=Open .shd projects with Studio-HD
polish.ShdDesc=Projekt Studio-HD
english.ShdDesc=Studio-HD project

; --- rozpoznawanie mowy (etap 31)
polish.SttPageTitle=Rozpoznawanie mowy (napisy z głosu)
english.SttPageTitle=Speech recognition (captions from voice)
polish.SttPageDesc=Modele Whisper do tworzenia napisów z komentarza – nieobowiązkowe.
english.SttPageDesc=Whisper models for creating captions from your commentary – optional.
polish.SttIntro=Napisy z Twojego głosu powstają na tym komputerze – offline, bez konta i bez opłat. Potrzebny jest model Whisper, pobierany raz. Możesz pominąć ten krok: modele pobierzesz lub usuniesz później w Ustawieniach → Mowa i napisy.
english.SttIntro=Captions from your voice are created on this computer – offline, no account, free of charge. A Whisper model is needed, downloaded once. You can skip this step: download or remove models later in Settings → Speech and captions.
polish.SttGpuYes=Wykryto kartę %1 – polecany model: %2.
english.SttGpuYes=Detected %1 – recommended model: %2.
polish.SttGpuNo=Nie wykryto karty NVIDIA – polecany model: %1.
english.SttGpuNo=No NVIDIA card detected – recommended model: %1.
polish.SttAllUsers=Instalujesz program dla wszystkich użytkowników z innego konta – modele pobierzesz po uruchomieniu programu: Ustawienia → Mowa i napisy.
english.SttAllUsers=You are installing for all users from another account – download models after starting the program: Settings → Speech and captions.
polish.SttRecommended=polecany
english.SttRecommended=recommended
polish.SttInstalled=✓ zainstalowany
english.SttInstalled=✓ installed
polish.SttQuality1=słaba
english.SttQuality1=weak
polish.SttQuality2=słaba / średnia
english.SttQuality2=weak / fair
polish.SttQuality3=średnia
english.SttQuality3=fair
polish.SttQuality4=dobra
english.SttQuality4=good
polish.SttQuality5=bardzo dobra
english.SttQuality5=very good
polish.SttSpeed1=bardzo wolny
english.SttSpeed1=very slow
polish.SttSpeed2=wolny
english.SttSpeed2=slow
polish.SttSpeed3=średni
english.SttSpeed3=medium
polish.SttSpeed4=szybki
english.SttSpeed4=fast
polish.SttSpeed5=bardzo szybki
english.SttSpeed5=very fast
polish.SttHwAny=każdy komputer
english.SttHwAny=any computer
polish.SttHwCpu=każdy komputer
english.SttHwCpu=any computer
polish.SttHwStrong=mocny procesor albo karta NVIDIA
english.SttHwStrong=fast CPU or an NVIDIA card
polish.SttHwNvidia=karta NVIDIA
english.SttHwNvidia=NVIDIA card
polish.SttDetails=Polski: %1 · na procesorze: %2 · %3
english.SttDetails=Polish: %1 · on a CPU: %2 · %3
polish.SttTranslates=tłumaczy na EN
english.SttTranslates=translates to EN
polish.SttNoTranslate=nie tłumaczy na EN
english.SttNoTranslate=no translation to EN
polish.SttPackDetails=Na dysku %1 · tylko karty NVIDIA (GeForce / RTX) · tylko z modelem
english.SttPackDetails=On disk %1 · NVIDIA cards only (GeForce / RTX) · needs a model
polish.SttTotal=Do pobrania: %1 · wolne miejsce na dysku %2 %3
english.SttTotal=To download: %1 · free space on drive %2 %3
polish.SttNoSpace=Za mało miejsca na dysku %1 – odznacz któryś model.
english.SttNoSpace=Not enough space on drive %1 – unselect a model.
polish.SttDecimal=,
english.SttDecimal=.
polish.SttReadyMemo=Modele rozpoznawania mowy do pobrania:
english.SttReadyMemo=Speech recognition models to download:
polish.SttDlTitle=Pobieranie modeli rozpoznawania mowy
english.SttDlTitle=Downloading speech recognition models
polish.SttDlDesc=Możesz przerwać – brakujące modele pobierzesz później w Ustawieniach → Mowa i napisy.
english.SttDlDesc=You can abort – download missing models later in Settings → Speech and captions.
polish.SttExtracting=Rozpakowywanie: %1
english.SttExtracting=Extracting: %1
polish.SttFailed=Nie udało się pobrać: %1.%n%n%2%n%nSpróbować ponownie? (Anuluj – instalacja trwa dalej, model pobierzesz później w Ustawieniach → Mowa i napisy.)
english.SttFailed=Could not download: %1.%n%n%2%n%nTry again? (Cancel – the installation continues, download the model later in Settings → Speech and captions.)
polish.SttLater=Nie pobrano: %1.%n%nPobierzesz to później w programie: Ustawienia → Mowa i napisy.
english.SttLater=Not downloaded: %1.%n%nYou can download it later in the program: Settings → Speech and captions.
polish.SttUpdateIntro=Aktualizacja: pobrane modele zostają i nie pobierają się drugi raz. Zaznacz model tylko wtedy, gdy chcesz dodać nowy – modele pobierzesz lub usuniesz też w programie: Ustawienia → Mowa i napisy.
english.SttUpdateIntro=Update: downloaded models stay and are not downloaded again. Tick a model only if you want to add a new one – you can also download or remove models in the program: Settings → Speech and captions.
polish.UpdateCloseOthers=Studio-HD jest jeszcze otwarte. Zapisz projekty i zamknij wszystkie okna programu, a potem kliknij OK. Anuluj – aktualizacja się nie zainstaluje.
english.UpdateCloseOthers=Studio-HD is still open. Save your projects and close all of its windows, then click OK. Cancel – the update will not be installed.
polish.UpdateMemo=Aktualizacja Studio-HD %1 → %2 (projekty, ustawienia i pobrane modele mowy zostają).
english.UpdateMemo=Studio-HD update %1 → %2 (projects, settings and downloaded speech models are kept).
polish.SttUninstallAsk=Usunąć też pobrane modele rozpoznawania mowy (%1)?%n%n%2%n%nZostaw je, jeśli zainstalujesz Studio-HD ponownie – nie trzeba będzie pobierać ich drugi raz.
english.SttUninstallAsk=Also remove the downloaded speech recognition models (%1)?%n%n%2%n%nKeep them if you will install Studio-HD again – they will not need to be downloaded a second time.

#include "stt_models.iss"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assoc"; Description: "{cm:AssocShd}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build\dist\Studio-HD\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "..\THIRD-PARTY-LICENSES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autoprograms}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.shd"; ValueType: string; ValueName: ""; ValueData: "StudioHD.Project"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\StudioHD.Project"; ValueType: string; ValueName: ""; ValueData: "{cm:ShdDesc}"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\StudioHD.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\StudioHD.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: UpdateFromApp

[Code]
// ---------------------------------------------------------------- modele rozpoznawania mowy (etap 31)
// Manifest (SttItems / SttFiles / SttExtracts, SttLoadManifest) – w stt_models.iss.
// Zainstalowany model = komplet plików o właściwych rozmiarach + .ok (JSON: id, revision, files {nazwa: sha256}) –
// dokładnie jak studio_hd.video.stt_models (_ok_data, is_installed).

const
  SttMargin = 67108864;           // 64 MB zapasu ponad rozmiar (jak MARGIN w programie)
  SttQtKey = 'Software\StudioHD\StudioHD\stt';   // QSettings("StudioHD", "StudioHD"), klucz stt/models_dir

var
  SttPage: TWizardPage;
  SttList: TNewCheckListBox;
  SttTotalLabel: TNewStaticText;
  SttRowItem: array of Integer;   // wiersz listy → pozycja manifestu
  SttSelected: array of Boolean;  // pozycja manifestu → do pobrania
  SttInstalled: array of Boolean;
  SttRecommendedId: String;
  SttHasNvidia: Boolean;
  SttGpuName: String;
  SttCanDownload: Boolean;        // False: instalacja „dla wszystkich” z innego konta (inny %LOCALAPPDATA%)
  SttRoot: String;
  SttDownloadPage: TDownloadWizardPage;
  IsUpdate: Boolean;              // jest już zainstalowany Studio-HD (ten sam AppId)
  PrevVersion: String;
  SttPrevPending: String;         // modele niepobrane przez poprzednią instalację

// Poprzednia instalacja: klucz deinstalacji Inno „<AppId>_is1” – dla bieżącego użytkownika albo dla wszystkich
// (64- i 32-bitowy widok rejestru). AppId to „{GUID” bez zamykającego nawiasu (AppId={{… w [Setup]), więc klucz
// też go nie ma. DisplayVersion – wersja poprzedniej instalacji.
function DetectPrevInstall: Boolean;
var
  Key: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#AppGuid}' + '_is1';
  PrevVersion := '';
  Result := RegKeyExists(HKCU, Key) or (IsWin64 and RegKeyExists(HKLM64, Key)) or RegKeyExists(HKLM32, Key);
  if Result then
    if not RegQueryStringValue(HKCU, Key, 'DisplayVersion', PrevVersion) then
      if not (IsWin64 and RegQueryStringValue(HKLM64, Key, 'DisplayVersion', PrevVersion)) then
        RegQueryStringValue(HKLM32, Key, 'DisplayVersion', PrevVersion);
  if PrevVersion = '' then PrevVersion := '?';
  if Result then
    Log('Aktualizacja: ' + PrevVersion + ' → {#AppVersion}')
  else
    Log('Nowa instalacja {#AppVersion}');
end;

// aktualizacja uruchomiona przyciskiem „Aktualizuj” w programie
function UpdateFromApp: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if UpdateFromApp then
    while Result and CheckForMutexes('StudioHD-Running') do
      Result := SuppressibleMsgBox(CustomMessage('UpdateCloseOthers'), mbInformation, MB_OKCANCEL, IDCANCEL) = IDOK;
end;

function SttFormatSize(Bytes: Int64): String;
var
  T: Int64;
begin
  if Bytes >= 1000000000 then begin
    T := (Bytes + 50000000) div 100000000;
    Result := IntToStr(T div 10) + CustomMessage('SttDecimal') + IntToStr(T mod 10) + ' GB';
  end else
    Result := IntToStr((Bytes + 500000) div 1000000) + ' MB';
end;

function SttName(I: Integer): String;
begin
  Result := CustomMessage('SttName' + IntToStr(I));
end;

function SttIndexOf(const Id: String): Integer;
var
  I: Integer;
begin
  Result := -1;
  for I := 0 to SttItemCount - 1 do
    if CompareText(SttItems[I].Id, Trim(Id)) = 0 then begin
      Result := I;
      exit;
    end;
end;

function SttDetectNvidia: Boolean;
var
  Locator, Service, Found, Item: Variant;
  I: Integer;
  N, Forced: String;
begin
  Result := False;
  SttGpuName := '';
  Forced := ExpandConstant('{param:NVIDIA|}');
  if Forced <> '' then begin
    Result := Forced = '1';
    if Result then SttGpuName := 'NVIDIA';
    exit;
  end;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\CIMV2');
    Found := Service.ExecQuery('SELECT Name FROM Win32_VideoController');
    for I := 0 to Found.Count - 1 do begin
      Item := Found.ItemIndex(I);
      N := Item.Name;
      if Pos('NVIDIA', Uppercase(N)) > 0 then begin
        SttGpuName := N;
        Result := True;
        exit;
      end;
    end;
  except
    Log('Wykrywanie karty graficznej (WMI) nie powiodło się: ' + GetExceptionMessage);
  end;
end;

function SttDefaultRoot: String;
begin
  Result := ExpandConstant('{param:MODELSROOT|}');
  if Result = '' then
    Result := ExpandConstant('{localappdata}\StudioHD\models');
end;

// Folder modeli programu: ustawienie stt/models_dir (zmiana folderu w Ustawieniach) albo domyślny.
function SttModelsRoot: String;
begin
  if (ExpandConstant('{param:MODELSROOT|}') <> '') or
     not RegQueryStringValue(HKCU, SttQtKey, 'models_dir', Result) or (Trim(Result) = '') then
    Result := SttDefaultRoot;
  Result := RemoveBackslashUnlessRoot(Result);
end;

function SttItemDir(I: Integer): String;
begin
  if SttItems[I].Pack then
    Result := SttRoot + '\' + SttItems[I].Id
  else
    Result := SttRoot + '\whisper\' + SttItems[I].Id;
end;

function SttFileSize(const Path: String): Int64;
var
  R: TFindRec;
begin
  Result := -1;
  if FindFirst(Path, R) then begin
    try
      if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then
        Result := Int64(R.SizeHigh) * 4294967296 + R.SizeLow;
    finally
      FindClose(R);
    end;
  end;
end;

function SttDirSize(const Dir: String): Int64;
var
  R: TFindRec;
begin
  Result := 0;
  if FindFirst(Dir + '\*', R) then begin
    try
      repeat
        if (R.Name <> '.') and (R.Name <> '..') then begin
          if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            Result := Result + SttDirSize(Dir + '\' + R.Name)
          else
            Result := Result + Int64(R.SizeHigh) * 4294967296 + R.SizeLow;
        end;
      until not FindNext(R);
    finally
      FindClose(R);
    end;
  end;
end;

function SttOkJson(I: Integer): String;
var
  K: Integer;
begin
  Result := '{"id": "' + SttItems[I].Id + '", "revision": "' + SttItems[I].Revision + '", "files": {';
  for K := SttItems[I].FirstFile to SttItems[I].FirstFile + SttItems[I].FileCount - 1 do begin
    if K > SttItems[I].FirstFile then Result := Result + ', ';
    Result := Result + '"' + SttFiles[K].Name + '": "' + SttFiles[K].Sha256 + '"';
  end;
  Result := Result + '}}';
end;

// Wypakowane pliki pakietu z koła K są na miejscu (rozmiary jak w manifeście).
function SttExtractedOk(const Dir: String; K: Integer): Boolean;
var
  E: Integer;
begin
  Result := True;
  for E := SttFiles[K].FirstExtract to SttFiles[K].FirstExtract + SttFiles[K].ExtractCount - 1 do
    if SttFileSize(Dir + '\' + SttExtracts[E].Name) <> SttExtracts[E].Size then begin
      Result := False;
      exit;
    end;
end;

// Pliki pozycji I na miejscu, o rozmiarach z manifestu (dla pakietu – wypakowane DLL i licencje).
function SttFilesOk(I: Integer): Boolean;
var
  Dir: String;
  K: Integer;
begin
  Result := False;
  Dir := SttItemDir(I);
  for K := SttItems[I].FirstFile to SttItems[I].FirstFile + SttItems[I].FileCount - 1 do begin
    if SttFiles[K].ExtractCount > 0 then begin
      if not SttExtractedOk(Dir, K) then exit;
    end else if SttFileSize(Dir + '\' + SttFiles[K].Name) <> SttFiles[K].Size then
      exit;
  end;
  Result := True;
end;

// Jak stt_models.is_installed: .ok z sumami z manifestu + pliki o właściwych rozmiarach.
function SttIsInstalled(I: Integer): Boolean;
var
  Ok: AnsiString;
  K: Integer;
begin
  Result := False;
  if not LoadStringFromFile(SttItemDir(I) + '\.ok', Ok) then exit;
  if Pos('"' + SttItems[I].Id + '"', Ok) = 0 then exit;
  for K := SttItems[I].FirstFile to SttItems[I].FirstFile + SttItems[I].FileCount - 1 do
    if Pos('"' + SttFiles[K].Sha256 + '"', Ok) = 0 then exit;
  Result := SttFilesOk(I);
end;

// Przy instalacji „dla wszystkich” {localappdata} to profil konta, które podniosło uprawnienia. Pobieramy tylko,
// gdy to ten sam profil, co użytkownika uruchamiającego instalator (zwykle: to samo konto z UAC).
function SttSameUser: Boolean;
var
  Code: Integer;
begin
  Result := True;
  if not IsAdminInstallMode then exit;
  Result := ExecAsOriginalUser(ExpandConstant('{cmd}'),
    '/c if /i "%LOCALAPPDATA%"=="' + ExpandConstant('{localappdata}') + '" (exit 0) else (exit 1)',
    '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if not Result then
    Log('Instalacja dla wszystkich z innego konta – modele mowy tylko opisane.');
end;

procedure SttSelectList(const List: String);
var
  S, Id: String;
  P, I: Integer;
begin
  S := List + ',';
  while S <> '' do begin
    P := Pos(',', S);
    Id := Trim(Copy(S, 1, P - 1));
    Delete(S, 1, P);
    I := SttIndexOf(Id);
    if I >= 0 then
      SttSelected[I] := not SttInstalled[I]
    else if (Id <> '') and (CompareText(Id, 'none') <> 0) then
      Log('/MODELS: nieznany model „' + Id + '”');
  end;
end;

function SttSelectedIds: String;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to SttItemCount - 1 do
    if SttSelected[I] then begin
      if Result <> '' then Result := Result + ',';
      Result := Result + SttItems[I].Id;
    end;
end;

// Zaznaczone, ale niepobrane (brak sieci, przerwanie) – następna aktualizacja zaproponuje je ponownie. Pobrane
// tu nie trafiają: model usunięty potem w programie nie wraca przy aktualizacji.
function SttPendingIds: String;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to SttItemCount - 1 do
    if SttSelected[I] and not SttInstalled[I] then begin
      if Result <> '' then Result := Result + ',';
      Result := Result + SttItems[I].Id;
    end;
end;

function SttSelectedBytes(Installed: Boolean): Int64;
var
  I: Integer;
begin
  Result := 0;
  for I := 0 to SttItemCount - 1 do
    if SttSelected[I] then begin
      if Installed then
        Result := Result + SttItems[I].InstalledBytes
      else
        Result := Result + SttItems[I].SizeBytes;
    end;
end;

function SttDrive: String;
begin
  Result := ExtractFileDrive(SttRoot);
  if Result = '' then Result := ExtractFileDrive(ExpandConstant('{localappdata}'));
end;

function SttEnoughSpace: Boolean;
var
  Free, Total: Int64;
begin
  Result := True;
  if SttSelectedBytes(True) = 0 then exit;
  if GetSpaceOnDisk64(AddBackslash(SttDrive), Free, Total) then
    Result := Free >= SttSelectedBytes(True) + SttMargin;
end;

procedure SttInitSelection;
var
  I: Integer;
  Param: String;
  AnyModel: Boolean;
begin
  SetArrayLength(SttSelected, SttItemCount);
  SetArrayLength(SttInstalled, SttItemCount);
  AnyModel := False;
  for I := 0 to SttItemCount - 1 do begin
    SttInstalled[I] := SttIsInstalled(I);
    SttSelected[I] := False;
    if SttInstalled[I] and not SttItems[I].Pack then AnyModel := True;
  end;
  if SttHasNvidia then SttRecommendedId := SttDefaultGpu else SttRecommendedId := SttDefaultCpu;
  if not SttCanDownload then exit;
  Param := ExpandConstant('{param:MODELS|*}');
  if Param <> '*' then
    SttSelectList(Param)                        // /MODELS=… – zawsze wygrywa
  else if WizardSilent then
    exit                                        // cicha instalacja bez /MODELS – nic
  else if IsUpdate then
    // aktualizacja: tylko to, czego poprzednia instalacja nie pobrała (2.3.0 zapisywała pełny wybór
    // w „SttModels” – pomijany, bo zawiera też modele pobrane i potem usunięte w programie)
    SttSelectList(SttPrevPending)
  else if not AnyModel then
    SttSelectList(SttRecommendedId);            // pierwsza instalacja: polecany wg karty graficznej
  Log('Modele mowy do pobrania: ' + SttSelectedIds);
end;

procedure SttUpdateTotal;
var
  Free, Total: Int64;
  FreeText, Text: String;
begin
  if SttTotalLabel = nil then exit;
  if not SttCanDownload then begin
    SttTotalLabel.Caption := '';
    exit;
  end;
  FreeText := '?';
  if GetSpaceOnDisk64(AddBackslash(SttDrive), Free, Total) then FreeText := SttFormatSize(Free);
  // (linia kodu nie może zaczynać się od „[” – Inno bierze ją za nagłówek sekcji)
  Text := FmtMessage(CustomMessage('SttTotal'), [SttFormatSize(SttSelectedBytes(False)), SttDrive, FreeText]);
  if SttEnoughSpace then begin
    SttTotalLabel.Font.Color := clWindowText;
    SttTotalLabel.Caption := Text;
  end else begin
    SttTotalLabel.Font.Color := clRed;
    SttTotalLabel.Caption := Text + '   ' + FmtMessage(CustomMessage('SttNoSpace'), [SttDrive]);
  end;
end;

procedure SttListClickCheck(Sender: TObject);
var
  R: Integer;
begin
  for R := 0 to SttList.Items.Count - 1 do
    if SttRowItem[R] >= 0 then
      if not SttInstalled[SttRowItem[R]] then
        SttSelected[SttRowItem[R]] := SttList.Checked[R];
  SttUpdateTotal;
end;

function SttCaption(I: Integer): String;
var
  Line1, Line2: String;
begin
  Line1 := SttName(I);
  if SttItems[I].Id = SttRecommendedId then
    Line1 := Line1 + '  (' + CustomMessage('SttRecommended') + ')';
  if SttInstalled[I] then
    Line1 := Line1 + '   ' + CustomMessage('SttInstalled');
  if SttItems[I].Pack then
    Line2 := FmtMessage(CustomMessage('SttPackDetails'), [SttFormatSize(SttItems[I].InstalledBytes)])
  else begin
    Line2 := FmtMessage(CustomMessage('SttDetails'), [
      CustomMessage('SttQuality' + IntToStr(SttItems[I].Quality)),
      CustomMessage('SttSpeed' + IntToStr(SttItems[I].Speed)),
      CustomMessage('SttHw' + SttItems[I].Hw)]);
    if SttItems[I].Translate then
      Line2 := Line2 + ' · ' + CustomMessage('SttTranslates')
    else
      Line2 := Line2 + ' · ' + CustomMessage('SttNoTranslate');
  end;
  Result := Line1 + #13#10 + Line2 + #13#10 + CustomMessage('SttDesc' + IntToStr(I));
end;

procedure SttCreatePage;
var
  Intro, Gpu: TNewStaticText;
  I, R, Rec, Top: Integer;
  RecName: String;
begin
  SttPage := CreateCustomPage(wpSelectTasks, CustomMessage('SttPageTitle'), CustomMessage('SttPageDesc'));

  Intro := TNewStaticText.Create(SttPage);
  Intro.Parent := SttPage.Surface;
  Intro.WordWrap := True;
  Intro.AutoSize := True;
  Intro.Width := SttPage.SurfaceWidth;
  if IsUpdate then
    Intro.Caption := CustomMessage('SttUpdateIntro')
  else
    Intro.Caption := CustomMessage('SttIntro');
  Top := Intro.Top + Intro.Height + ScaleY(6);

  RecName := SttName(SttIndexOf(SttRecommendedId));
  Gpu := TNewStaticText.Create(SttPage);
  Gpu.Parent := SttPage.Surface;
  Gpu.WordWrap := True;
  Gpu.AutoSize := True;
  Gpu.Top := Top;
  Gpu.Width := SttPage.SurfaceWidth;
  if not SttCanDownload then
    Gpu.Caption := CustomMessage('SttAllUsers')
  else if SttHasNvidia then
    Gpu.Caption := FmtMessage(CustomMessage('SttGpuYes'), [SttGpuName, RecName])
  else
    Gpu.Caption := FmtMessage(CustomMessage('SttGpuNo'), [RecName]);
  Gpu.Font.Style := [fsBold];
  Top := Gpu.Top + Gpu.Height + ScaleY(6);

  SttTotalLabel := TNewStaticText.Create(SttPage);
  SttTotalLabel.Parent := SttPage.Surface;
  SttTotalLabel.AutoSize := True;
  SttTotalLabel.Caption := 'X';
  SttTotalLabel.Top := SttPage.SurfaceHeight - SttTotalLabel.Height;

  SttList := TNewCheckListBox.Create(SttPage);
  SttList.Parent := SttPage.Surface;
  SttList.Top := Top;
  SttList.Width := SttPage.SurfaceWidth;
  SttList.Height := SttTotalLabel.Top - Top - ScaleY(4);
  SttList.Flat := True;
  SttList.OnClickCheck := @SttListClickCheck;

  SetArrayLength(SttRowItem, SttItemCount);
  Rec := -1;
  for I := 0 to SttItemCount - 1 do begin
    // pakiet NVIDIA – tylko przy wykrytej karcie (albo już pobrany / wskazany w /MODELS)
    if SttItems[I].Pack and not (SttHasNvidia or SttInstalled[I] or SttSelected[I]) then continue;
    R := SttList.AddCheckBox(SttCaption(I), SttFormatSize(SttItems[I].SizeBytes), 0, SttSelected[I] or SttInstalled[I],
      SttCanDownload and not SttInstalled[I], False, False, nil);
    SttRowItem[R] := I;
    if SttItems[I].Id = SttRecommendedId then Rec := R;
  end;
  if Rec >= 0 then SttList.ItemIndex := Rec;          // polecany widoczny bez przewijania
  SetArrayLength(SttRowItem, SttList.Items.Count);
  SttUpdateTotal;
end;

// --- pobieranie

function SttExtractProgress(const ArchiveName, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  SttDownloadPage.SetText(FmtMessage(CustomMessage('SttExtracting'), [ExtractFileName(ArchiveName)]), FileName);
  if ProgressMax > 0 then
    SttDownloadPage.SetProgress(Integer(Progress div 1024), Integer(ProgressMax div 1024));
  Result := True;
end;

procedure SttMoveFile(const Src, Dst: String);
begin
  DeleteFile(Dst);
  if not RenameFile(Src, Dst) then begin
    // inny dysk niż {tmp} (folder modeli zmieniony w programie) – kopia
    if not FileCopy(Src, Dst, False) then
      RaiseException('Nie można zapisać ' + Dst);
    DeleteFile(Src);
  end;
end;

// Nazwa w {tmp} (widoczna na stronie pobierania): „small_model.bin”; koło NVIDIA jako .zip – ExtractArchive
// rozpoznaje format po rozszerzeniu, a .whl nie zna.
function SttTmpName(I, K: Integer): String;
begin
  Result := SttItems[I].Id + '_' + SttFiles[K].Name;
  if SttFiles[K].ExtractCount > 0 then Result := Result + '.zip';
end;

procedure SttDownloadItem(I: Integer);
var
  Dir, Tmp, Base, X, Member: String;
  K, E, Added: Integer;
  Need: array of Boolean;
begin
  Dir := SttItemDir(I);
  if not ForceDirectories(Dir) then RaiseException('Nie można utworzyć ' + Dir);
  DeleteFile(Dir + '\.ok');
  Tmp := ExpandConstant('{tmp}');
  SetArrayLength(Need, SttFileCount);
  SttDownloadPage.Clear;
  Added := 0;
  for K := SttItems[I].FirstFile to SttItems[I].FirstFile + SttItems[I].FileCount - 1 do begin
    Need[K] := True;
    if SttFiles[K].ExtractCount > 0 then
      Need[K] := not SttExtractedOk(Dir, K)
    else if SttFileSize(Dir + '\' + SttFiles[K].Name) = SttFiles[K].Size then
      Need[K] := GetSHA256OfFile(Dir + '\' + SttFiles[K].Name) <> SttFiles[K].Sha256;
    if Need[K] then begin
      SttDownloadPage.Add(SttFiles[K].Url, SttTmpName(I, K), SttFiles[K].Sha256);
      Added := Added + 1;
    end;
  end;
  if Added > 0 then
    SttDownloadPage.Download;          // do {tmp}, z kontrolą SHA-256 – wyjątek przy błędzie / przerwaniu
  for K := SttItems[I].FirstFile to SttItems[I].FirstFile + SttItems[I].FileCount - 1 do begin
    if not Need[K] then continue;
    Base := Tmp + '\' + SttTmpName(I, K);
    if SttFiles[K].ExtractCount = 0 then
      SttMoveFile(Base, Dir + '\' + SttFiles[K].Name)
    else begin
      // koło NVIDIA (ZIP): wypakuj całe do {tmp}, przenieś tylko potrzebne DLL i licencję
      X := Tmp + '\x_' + IntToStr(K);
      DelTree(X, True, True, True);
      ExtractArchive(Base, X, '', True, @SttExtractProgress);
      for E := SttFiles[K].FirstExtract to SttFiles[K].FirstExtract + SttFiles[K].ExtractCount - 1 do begin
        Member := SttExtracts[E].Member;
        StringChangeEx(Member, '/', '\', True);
        SttMoveFile(X + '\' + Member, Dir + '\' + SttExtracts[E].Name);
      end;
      DelTree(X, True, True, True);
      DeleteFile(Base);
    end;
  end;
  if not SttFilesOk(I) then
    RaiseException('Niekompletne pliki w ' + Dir);
  if not SaveStringToFile(Dir + '\.ok', SttOkJson(I), False) then
    RaiseException('Nie można zapisać ' + Dir + '\.ok');
  SttInstalled[I] := True;
end;

procedure SttAddFailed(var Failed: String; I: Integer);
begin
  if Failed <> '' then Failed := Failed + ', ';
  Failed := Failed + SttName(I);
end;

// Pobiera zaznaczone pozycje. Błąd / przerwanie nigdy nie zatrzymuje instalacji.
procedure SttDownloadSelected;
var
  I: Integer;
  Failed: String;
  Aborted, Retry: Boolean;
begin
  if not SttCanDownload or (SttSelectedIds = '') then exit;
  Failed := '';
  Aborted := False;
  SttDownloadPage.Show;
  try
    for I := 0 to SttItemCount - 1 do begin
      if not SttSelected[I] or SttInstalled[I] then continue;
      if Aborted then begin
        SttAddFailed(Failed, I);
        continue;
      end;
      repeat
        Retry := False;
        try
          SttDownloadItem(I);
          Log('Model mowy pobrany: ' + SttItems[I].Id);
        except
          Log('Model mowy ' + SttItems[I].Id + ': ' + GetExceptionMessage);
          if SttDownloadPage.AbortedByUser then begin
            Aborted := True;
            SttAddFailed(Failed, I);
          end else if SuppressibleMsgBox(FmtMessage(CustomMessage('SttFailed'), [SttName(I),
              GetExceptionMessage]), mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY then
            Retry := True
          else
            SttAddFailed(Failed, I);
        end;
      until not Retry;
    end;
  finally
    SttDownloadPage.Hide;
  end;
  if Failed <> '' then
    SuppressibleMsgBox(FmtMessage(CustomMessage('SttLater'), [Failed]), mbInformation, MB_OK, IDOK);
end;

// --- zdarzenia kreatora

procedure InitializeWizard;
var
  I: Integer;
begin
  SttLoadManifest;
#ifdef SttTestOffline
  // test „brak sieci” (ISCC /DSttTestOffline): każdy adres nieosiągalny
  for I := 0 to SttFileCount - 1 do
    SttFiles[I].Url := 'https://127.0.0.1:9/' + SttFiles[I].Name;
#endif
  IsUpdate := DetectPrevInstall;
  SttPrevPending := GetPreviousData('SttPending', '');
  SttRoot := SttModelsRoot;
  SttHasNvidia := SttDetectNvidia;
  SttCanDownload := SttSameUser;
  SttInitSelection;
  SttCreatePage;
  SttDownloadPage := CreateDownloadPage(CustomMessage('SttDlTitle'), CustomMessage('SttDlDesc'), nil);
  SttDownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

#ifdef SttTestPage
// zrzuty strony modeli (ISCC /DSttTestPage): kreator zaczyna od tej strony
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpSelectDir) or (PageID = wpSelectTasks);
end;
#endif

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (SttPage <> nil) and (CurPageID = SttPage.ID) and not SttEnoughSpace then begin
    SuppressibleMsgBox(FmtMessage(CustomMessage('SttNoSpace'), [SttDrive]), mbError, MB_OK, IDOK);
    Result := False;
  end else if CurPageID = wpReady then
    SttDownloadSelected;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  if UpdateFromApp then                         // o modele nie pyta – zaproponuje je następna zwykła aktualizacja
    SetPreviousData(PreviousDataKey, 'SttPending', SttPrevPending)
  else if SttCanDownload then
    SetPreviousData(PreviousDataKey, 'SttPending', SttPendingIds);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  I: Integer;
  S: String;
begin
  Result := '';
  if IsUpdate then
    Result := Result + FmtMessage(CustomMessage('UpdateMemo'), [PrevVersion, '{#AppVersion}']) + NewLine + NewLine;
  if MemoUserInfoInfo <> '' then Result := Result + MemoUserInfoInfo + NewLine + NewLine;
  if MemoDirInfo <> '' then Result := Result + MemoDirInfo + NewLine + NewLine;
  if MemoTypeInfo <> '' then Result := Result + MemoTypeInfo + NewLine + NewLine;
  if MemoComponentsInfo <> '' then Result := Result + MemoComponentsInfo + NewLine + NewLine;
  if MemoGroupInfo <> '' then Result := Result + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then Result := Result + MemoTasksInfo + NewLine + NewLine;
  S := '';
  if SttCanDownload then
    for I := 0 to SttItemCount - 1 do
      if SttSelected[I] and not SttInstalled[I] then
        S := S + Space + SttName(I) + ' (' + SttFormatSize(SttItems[I].SizeBytes) + ')' + NewLine;
  if S <> '' then
    Result := Result + CustomMessage('SttReadyMemo') + NewLine + S + Space + SttRoot + NewLine;
end;

// --- odinstalowanie: pytanie o modele w folderze domyślnym (folder zmieniony w programie – nie ruszamy)

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Root: String;
  Size: Int64;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  Root := SttDefaultRoot;
  Size := SttDirSize(Root + '\whisper') + SttDirSize(Root + '\cuda');
  if Size <= 0 then exit;
  if SuppressibleMsgBox(FmtMessage(CustomMessage('SttUninstallAsk'), [SttFormatSize(Size), Root]),
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then begin
    DelTree(Root + '\whisper', True, True, True);
    DelTree(Root + '\cuda', True, True, True);
    RemoveDir(Root);                                   // tylko gdy pusty
    if ExpandConstant('{param:MODELSROOT|}') = '' then
      RemoveDir(ExtractFileDir(Root));                 // %LOCALAPPDATA%\StudioHD, gdy pusty
    Log('Usunięto modele mowy: ' + Root);
  end;
end;
