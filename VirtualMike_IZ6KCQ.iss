; Script Inno Setup 6 per HAM RADIO VIRTUAL MIKE by IZ6KCQ
; Si compila con COMPILA_INSTALLER.bat oppure aprendo questo file in Inno Setup e premendo F9.
; Prerequisito: dist\VirtualMike_IZ6KCQ.exe (creato da PyInstaller).

#define MyAppName "HAM RADIO VIRTUAL MIKE by IZ6KCQ"
#define MyAppVersion "1.1"
#define MyAppExe "VirtualMike_IZ6KCQ.exe"

[Setup]
AppId={{6F1B7C52-3A4E-4D9B-8E21-5C0A7D3B9F14}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=IZ6KCQ
AppPublisherURL=https://ko-fi.com/iz6kcq
AppSupportURL=mailto:iz6kcq@gmail.com
DefaultDirName={autopf}\VirtualMike_IZ6KCQ
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExe}
SetupIconFile=VirtualMike_IZ6KCQ.ico
OutputDir=installer
OutputBaseFilename=VirtualMike_IZ6KCQ_Setup_{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Installazione per tutti gli utenti (chiede l'amministratore); la finestra iniziale permette di scegliere "solo per me"
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\{#MyAppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "VirtualMike_IZ6KCQ.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; IconFilename: "{app}\VirtualMike_IZ6KCQ.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; IconFilename: "{app}\VirtualMike_IZ6KCQ.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent shellexec

; Le impostazioni dell'utente stanno in %APPDATA%\VirtualMike_IZ6KCQ e NON vengono cancellate
; dalla disinstallazione ne' toccate dagli aggiornamenti.
