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
CloseApplications=yes
CloseApplicationsFilter=langhar.exe
RestartApplications=no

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

[InstallDelete]
; Remove stale PyInstaller and Firebase runtime files before installing
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\firebase-runtime"

[UninstallDelete]
; Clean up any runtime-generated files inside the install directory
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\firebase-runtime"
Type: filesandordirs; Name: "{app}"

[Code]
procedure StopRunningLangharProcesses(const AppDir: string);
var
  ResultCode: Integer;
  PsCmd: string;
begin
  { Kill langhar.exe and its child process tree (bundled node/java emulator) }
  Exec('taskkill.exe', '/F /T /IM langhar.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);

  { Also stop any orphaned node.exe/java.exe processes running out of the install dir }
  if AppDir <> '' then
  begin
    PsCmd :=
      '-NoProfile -NonInteractive -WindowStyle Hidden -Command "' +
      'Get-CimInstance Win32_Process | ' +
      'Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith(''' + AppDir + ''', [System.StringComparison]::OrdinalIgnoreCase) } | ' +
      'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }' +
      '"';
    Exec('powershell.exe', PsCmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;

  Sleep(500);
end;

function GetUninstallString(): string;
var
  RegKey: string;
  UninstallStr: string;
begin
  Result := '';
  RegKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8D6B4A7E-4B1C-4E7D-9F6A-3E1B8C9D2E4F}_is1';
  if RegQueryStringValue(HKEY_CURRENT_USER, RegKey, 'UninstallString', UninstallStr) then
    Result := UninstallStr
  else if RegQueryStringValue(HKEY_LOCAL_MACHINE, RegKey, 'UninstallString', UninstallStr) then
    Result := UninstallStr;
end;

function PrepareToInstall(var NeedsRestart: Boolean): string;
var
  UninstallStr: string;
  ResultCode: Integer;
begin
  Result := '';
  StopRunningLangharProcesses(ExpandConstant('{app}'));

  { Silently uninstall any existing version before installing the new one }
  UninstallStr := RemoveQuotes(GetUninstallString());
  if (UninstallStr <> '') and FileExists(UninstallStr) then
  begin
    if Exec(UninstallStr, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      Sleep(500);
  end;
end;

function InitializeUninstall(): Boolean;
begin
  StopRunningLangharProcesses(ExpandConstant('{app}'));
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\Langhar');
    if DirExists(DataDir) and (not UninstallSilent) then
    begin
      if MsgBox('Do you also want to remove local Langhar data, logs, and settings (' + DataDir + ')?',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
