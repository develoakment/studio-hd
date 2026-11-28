; Instalator Studio-HD (Inno Setup 6)
; Budowanie: packaging\build.ps1  (albo: ISCC.exe packaging\installer.iss)

#define AppName "Studio-HD"
#define AppVersion "2.2.0"
#define AppExe "Studio-HD.exe"

[Setup]
AppId={{6F2B8C1E-4D7A-4B6E-9C21-5A1D3E7F9B42}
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
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
polish.AssocShd=Otwieraj projekty .shd w Studio-HD
english.AssocShd=Open .shd projects with Studio-HD
polish.ShdDesc=Projekt Studio-HD
english.ShdDesc=Studio-HD project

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
