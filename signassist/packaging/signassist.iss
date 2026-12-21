; Inno Setup 6 script for SignAssist Windows Desktop Application
; Per-user installation to %LOCALAPPDATA%\Programs\SignAssist\ (no admin prompt required)
; User data under %LOCALAPPDATA%\SignAssist\ is NEVER overwritten or deleted on upgrade/uninstall.

#define MyAppName "SignAssist"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppPublisher "SignAssist"
#define MyAppURL "https://app.yourdomain.example"
#define MyAppExeName "SignAssist.exe"

[Setup]
AppId={{8C7E2D41-6F1B-4A92-B53E-91D4A0F8C207}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist_installer
OutputBaseFilename=SignAssist-Setup-{#MyAppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Exclude any local DB, model artifacts, or secret files if accidentally present
Source: "..\dist\SignAssist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "*.db,*.db-wal,*.db-shm,*.pkl,*.npz,.env*,*.key"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only remove application binaries/caches inside {app}.
; Intentionally NEVER delete {localappdata}\SignAssist\ (user DB, models, settings, logs).
Type: dirifempty; Name: "{app}"
