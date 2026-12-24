; Inno Setup 安装包脚本（Windows 客户端）
;
; 构建顺序：
;   powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -Version 1.0.63
; 或手动：
;   python -m PyInstaller --noconfirm --clean bidredact-windows.spec
;   ISCC.exe /DMyAppVersion=1.0.63 .\windows\BidRedact.iss
;
; 产物：dist\BidRedact-Setup-<版本>.exe

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

#define MyAppName "BidRedact"
#define MyAppNameZh "遂新脱敏"
#define MyAppPublisher "遂新脱敏"
#define MyAppURL "https://sxwork.top"
#define MyAppExeName "BidRedact.exe"

[Setup]
AppId={{7A0F4F1C-9D14-4B3C-9A0B-B0D1F7F5A551}
AppName={#MyAppNameZh}
AppVersion={#MyAppVersion}
AppVerName={#MyAppNameZh} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppNameZh}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=BidRedact-Setup-{#MyAppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppNameZh} {#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no

#ifdef ChineseLang
[Languages]
Name: "chinesesimplified"; MessagesFile: "{#ChineseLang}"
#else
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "..\dist\BidRedact\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppNameZh}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppNameZh}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppNameZh}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\BidRedact\workspace"
