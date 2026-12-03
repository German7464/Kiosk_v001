[Setup]
AppId={{888758C5-FEAE-4554-8B60-D54B25CBADBD}
AppName=Kiosk MVP
AppVersion=3.0.19-automation.1
AppVerName=Kiosk MVP 3.0.19-automation.1
DefaultDirName={localappdata}\Programs\Kiosk MVP
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
MinVersion=10.0.17763
AllowNetworkDrive=no
AllowUNCPath=no
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\Kiosk.exe
OutputBaseFilename=KioskSetup
OutputDir={#KitOutput}
Compression=lzma2/fast
SolidCompression=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#KitFiles}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Kiosk MVP"; Filename: "{app}\Kiosk.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\Kiosk.exe"; Description: "Kiosk"; Flags: nowait postinstall skipifsilent
