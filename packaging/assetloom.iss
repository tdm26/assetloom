; Inno Setup script: wraps dist\AssetLoom into AssetLoom-Setup-<version>.exe
; Build: iscc /DMyVersion=0.11.35 packaging\assetloom.iss
#ifndef MyVersion
  #define MyVersion "0.11.35"
#endif

[Setup]
AppId={{6B0E7A43-5C2E-4F0B-9B7B-2B7D4A1E7A11}
AppName=AssetLoom
AppVersion={#MyVersion}
AppPublisher=AssetLoom
DefaultDirName={autopf}\AssetLoom
DefaultGroupName=AssetLoom
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=AssetLoom-Setup-{#MyVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assetloom.ico
UninstallDisplayIcon={app}\AssetLoom.exe
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start AssetLoom when Windows starts (watches your folders)"; Flags: unchecked

[Files]
Source: "..\dist\AssetLoom\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\AssetLoom"; Filename: "{app}\AssetLoom.exe"
Name: "{group}\Uninstall AssetLoom"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AssetLoom"; Filename: "{app}\AssetLoom.exe"; Tasks: desktopicon
Name: "{userstartup}\AssetLoom"; Filename: "{app}\AssetLoom.exe"; Parameters: "--minimized"; Tasks: startup

[Run]
Filename: "{app}\AssetLoom.exe"; Description: "Start AssetLoom"; Flags: nowait postinstall skipifsilent
