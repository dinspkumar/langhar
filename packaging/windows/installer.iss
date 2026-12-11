; Inno Setup script for Langhar Windows Installer (with bundled local Firebase runtime)
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{8D6B4A7E-4B1C-4E7D-9F6A-3E1B8C9D2E4F}
AppName=Langhar
AppVersion={#AppVersion}
AppPublisher=Langhar
DefaultDirName={localappdata}\Programs\Langhar
DefaultGroupName=Langhar
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=langhar-windows-x64-setup
SetupIconFile=..\..\frontend\public\favicon.ico
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\langhar.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\langhar\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#if DirExists("..\..\dist\firebase-runtime")
Source: "..\..\dist\firebase-runtime\*"; DestDir: "{app}\firebase-runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{group}\Langhar"; Filename: "{app}\langhar.exe"
Name: "{group}\Uninstall Langhar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Langhar"; Filename: "{app}\langhar.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\langhar.exe"; Description: "{cm:LaunchProgram,Langhar}"; Flags: nowait postinstall skipifsilent
