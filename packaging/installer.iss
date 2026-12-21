; Per-user installer: no administrator rights. User data in %LOCALAPPDATA%\AI Video Studio\data is never touched.
#define AppVersion "0.1.1"
[Setup]
AppId={{6F0A6C1E-6C1B-4B7E-9B0B-5B0E6D1F2A77}
AppName=AI Video Studio
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\AI Video Studio
DefaultGroupName=AI Video Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=AIVideoStudio-Setup-{#AppVersion}
Compression=lzma2/fast
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes
UninstallDisplayIcon={app}\AIVideoStudio.exe
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "Tạo biểu tượng ngoài màn hình (Desktop shortcut)"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\AIVideoStudio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\AI Video Studio"; Filename: "{app}\AIVideoStudio.exe"
Name: "{group}\Hướng dẫn sử dụng"; Filename: "{app}\HUONG_DAN.txt"
Name: "{userdesktop}\AI Video Studio"; Filename: "{app}\AIVideoStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AIVideoStudio.exe"; Description: "Mở AI Video Studio"; Flags: nowait postinstall skipifsilent
