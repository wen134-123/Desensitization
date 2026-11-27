; Inno Setup script for BidRedact Windows Beta.
; Build first:
;   powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
; Then compile:
;   ISCC.exe .\windows\BidRedact.iss

#define MyAppName "BidRedact"
#define MyAppNameZh "标书脱敏工作台"
#define MyAppVersion "1.0.4"
#define MyAppPublisher "BidRedact"
#define MyAppURL "https://bidredact.example"

[Setup]
AppId={{7A0F4F1C-9D14-4B3C-9A0B-B0D1F7F5A551}
AppName={#MyAppNameZh}
AppVersion={#MyAppVersion}
AppVerName={#MyAppNameZh} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppNameZh}
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=BidRedactSetup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\BidRedact.exe

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Files]
Source: "..\dist\BidRedact\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppNameZh}"; Filename: "{app}\BidRedact.exe"
Name: "{autodesktop}\{#MyAppNameZh}"; Filename: "{app}\BidRedact.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\BidRedact.exe"; Description: "启动 {#MyAppNameZh}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\BidRedact\workspace"
