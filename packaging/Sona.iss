[Setup]
AppId={{FE178786-D034-4E40-A575-20437E8490EB}
AppName=Sona
AppVersion={#SonaVersion}
AppPublisher=Sona
AppPublisherURL=https://github.com/ljiajie631-lee/Sona
AppSupportURL=https://github.com/ljiajie631-lee/Sona/issues
AppUpdatesURL=https://github.com/ljiajie631-lee/Sona/releases
VersionInfoVersion={#SonaVersion}.0
DefaultDirName={localappdata}\Programs\Sona
DefaultGroupName=Sona
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableDirPage=auto
UsePreviousTasks=yes
CloseApplications=yes
RestartApplications=no
SetupIconFile={#Payload}\ui\sona.ico
UninstallDisplayIcon={app}\Sona.exe
OutputBaseFilename=Sona-Setup-x64
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupLogging=no

[Languages]
Name: "zhcn"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Messages]
WelcomeLabel1=安装 Sona
WelcomeLabel2=此安装包已包含本地语音识别模型和运行环境，默认输出简体中文。%n%n桌面助手需要自行连接模型服务。使用时，指令和相关屏幕内容可能发送至你选择的服务。%n%n更新前请从系统托盘退出 Sona，原有设置和登录信息会保留。

[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "快捷方式"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Excludes: "\ui\icon-size.txt,\ui\asr_hotwords.json"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Payload}\ui\icon-size.txt"; DestDir: "{app}\ui"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#Payload}\ui\asr_hotwords.json"; DestDir: "{app}\ui"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{userprograms}\Sona"; Filename: "{app}\Sona.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\Sona"; Filename: "{app}\Sona.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Sona.exe"; WorkingDir: "{app}"; Description: "启动 Sona"; Flags: nowait postinstall skipifsilent
