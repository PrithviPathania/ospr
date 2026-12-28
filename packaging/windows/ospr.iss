; SPDX-License-Identifier: GPL-3.0-only
; Inno Setup per-user Windows installer for OSPR (ADR 10)
;
; Installs to %LOCALAPPDATA%\Programs\OSPR without requesting UAC elevation.
; Upgrades overwrite binaries while preserving %LOCALAPPDATA%\OSPR\ (settings,
; presets, and logs). Uninstalling prompts (defaulting to Keep) before deleting
; user data.

#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

#ifndef DistDir
  #define DistDir "..\..\dist\OSPR"
#endif

#ifndef OutputDir
  #define OutputDir "..\..\dist\installers"
#endif

#define MyAppName "OSPR"
#define MyAppFullName "OSPR (On Screen Pen Ruler)"
#define MyAppPublisher "Prithvi Pathania"
#define MyAppURL "https://ospr-web.vercel.app/"
#define MyAppSupportURL "https://github.com/PrithviPathania/ospr/issues"
#define MyAppExeName "OSPR.exe"

[Setup]
AppId={{8F9C3E5B-2C9E-4F26-9B83-3F5D2A6C4A19}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppFullName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppSupportURL}
AppUpdatesURL=https://github.com/PrithviPathania/ospr/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
OutputDir={#OutputDir}
OutputBaseFilename=ospr-{#MyAppVersion}-windows-x86_64-setup
SetupIconFile=..\icons\ospr.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\ospr\assets\legal\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Comment: "On Screen Pen Ruler"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; Comment: "On Screen Pen Ruler"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserDataDir: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    UserDataDir := ExpandConstant('{localappdata}\OSPR');
    if DirExists(UserDataDir) and (not UninstallSilent) then
    begin
      if MsgBox(
        'Do you also want to remove your OSPR settings, saved presets, and diagnostic logs?' + #13#10 + #13#10 +
        'Folder: ' + UserDataDir + #13#10 + #13#10 +
        'Choose No (recommended) to keep your preferences and presets for a future install.',
        mbConfirmation,
        MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
      begin
        DelTree(UserDataDir, True, True, True);
      end;
    end;
  end;
end;
