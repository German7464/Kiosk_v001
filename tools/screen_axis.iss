[Setup]
AppId={#ProductId}
AppName={#Title}
AppVersion={#Version}
AppVerName={#Title} {#Version}
VersionInfoProductName={#Title}
VersionInfoProductVersion={#NumericVersion}
VersionInfoVersion={#NumericVersion}
OutputBaseFilename=WindowsSetup
SetupIconFile={#Icon}
DefaultDirName={localappdata}\Programs\{#ProductId}
DefaultGroupName={#Title}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupArchitecture=x64
MinVersion=10.0.17763
PrivilegesRequired=lowest
UsePreviousAppDir=no
UsePreviousTasks=no
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
ShowLanguageDialog=no
UsePreviousLanguage=no
WizardStyle=modern
UninstallDisplayName={#Title}
UninstallDisplayIcon={app}\ScreenAxis.exe
UninstallLogMode=append
Uninstallable=yes
CloseApplications=no
RestartApplications=no
AlwaysRestart=no
ChangesAssociations=no
AllowCancelDuringInstall=yes
Compression=lzma2/fast

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Messages]
ru.ConfirmUninstall=Удалить программу %1 с выбранными параметрами?
en.ConfirmUninstall=Remove %1 with the selected options?
de.ConfirmUninstall=%1 mit den ausgewählten Optionen entfernen?
ru.UninstalledAll=Программа %1 удалена. Если вы выбрали сохранение данных, установите тот же комплект в прежнюю папку, чтобы продолжить работу.
en.UninstalledAll=%1 has been removed. If you kept your data, reinstall the same package in the original folder to continue.
de.UninstalledAll=%1 wurde entfernt. Falls Sie Ihre Daten behalten haben, installieren Sie dasselbe Paket im ursprünglichen Ordner, um fortzufahren.

[CustomMessages]
ru.Broken=Не удалось проверить эту установку. Сначала восстановите программу из исходного установщика. Данные не удалены.
en.Broken=This installation could not be verified. Repair it with the original installer first. No data was removed.
de.Broken=Diese Installation konnte nicht geprüft werden. Reparieren Sie sie zuerst mit dem ursprünglichen Installationsprogramm. Die Daten bleiben erhalten.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
#include "runtime.iss"
Source: "{src}\payload\first-run.json"; DestDir: "{app}"; Flags: external onlyifdoesntexist ignoreversion
Source: "{src}\payload\windows-install.json"; DestDir: "{app}"; Flags: external ignoreversion

[Icons]
Name: "{userprograms}\{#Title}"; Filename: "{app}\ScreenAxis.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\{#Title}"; Filename: "{app}\ScreenAxis.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\ScreenAxis\Installations"; ValueName: "{#ProductId}"; ValueType: string; ValueData: "{app}"

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Code]
var
  Removal: Integer;

function InitializeSetup(): Boolean;
begin
  Result := WizardSilent and FileExists(ExpandConstant('{src}\payload\windows-install.json'));
end;

procedure InitializeWizard();
begin
  WizardForm.FilenameLabel.Visible := False;
end;

function RunMaintenance(Action: String; var Status: Integer): Boolean;
var
  ProgramFile: String;
begin
  ProgramFile := ExpandConstant('{app}\ScreenAxis.exe');
  Result := False;
  if not FileExists(ProgramFile) then exit;
  if CompareText(GetSHA256OfFile(ProgramFile), '{#ProgramHash}') <> 0 then exit;
  Result := Exec(ProgramFile, '--axis-maintenance ' + Action, ExpandConstant('{app}'), SW_SHOWNORMAL, ewWaitUntilTerminated, Status);
end;

function InitializeUninstall(): Boolean;
begin
  Result := False;
  if CheckForMutexes('Local\{#ProductId}_Maintenance') then exit;
  CreateMutex('Local\{#ProductId}_Maintenance');
  if not RunMaintenance('review', Removal) then begin
    MsgBox(CustomMessage('Broken'), mbError, MB_OK);
    exit;
  end;
  if Removal = 1 then exit;
  Result := (Removal = 10) or (Removal = 11);
  if not Result then MsgBox(CustomMessage('Broken'), mbError, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Status: Integer;
  Action: String;
begin
  if CurUninstallStep = usUninstall then begin
    Action := 'keep';
    if Removal = 11 then Action := 'confirm';
    if not RunMaintenance(Action, Status) then RaiseException(CustomMessage('Broken'));
    if Status = 1 then Abort;
    if Status = 10 then Removal := 10
    else if Status <> 11 then RaiseException(CustomMessage('Broken'));
  end;
end;
