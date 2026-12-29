; Рецепт установщика для Inno Setup. Запускает его build.py, он же передаёт версию
#ifndef AppVersion
  #error Запускай через build.py
#endif

[Setup]
AppId={{6B1E5C0A-3F52-4B0E-9C1D-7A2D5E8F4C31}
AppName=Мой Джарвис
AppVersion={#AppVersion}
AppVerName=Мой Джарвис {#AppVersion}
AppPublisher=MyJarvis
AppPublisherURL=https://t.me/myjarvis_news
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Установка Джарвиса
; «Только для меня» ставит в папку пользователя, «Для всех» в Program Files
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\MyJarvis
DisableDirPage=no
DisableProgramGroupPage=yes
DisableWelcomePage=no
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\design\icon.ico
UninstallDisplayIcon={app}\MyJarvis.exe
UninstallDisplayName=Мой Джарвис
WizardStyle=modern dark
WizardImageFile=..\design\installer-side.png
WizardSmallImageFile=..\design\installer-top.png
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
LZMAUseSeparateProcess=yes
OutputDir=..\dist
OutputBaseFilename=MyJarvis_Setup_{#AppVersion}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktop"; Description: "Создать ярлык на рабочем столе"
Name: "autostart"; Description: "Запускать вместе с Windows"; Flags: unchecked

[InstallDelete]
; При обновлении убираем библиотеки прошлой версии
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\model"
Type: filesandordirs; Name: "{app}\voices"

[Files]
Source: "..\build\program\MyJarvis\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Мой Джарвис"; Filename: "{app}\MyJarvis.exe"; AppUserModelID: "MyJarvis"
Name: "{autodesktop}\Мой Джарвис"; Filename: "{app}\MyJarvis.exe"; AppUserModelID: "MyJarvis"; Tasks: desktop; Check: DesktopAllowed

[Run]
Filename: "{app}\MyJarvis.exe"; Description: "Запустить Джарвиса"; Flags: nowait postinstall; Check: MayStart

[Code]
var
  ModelPage: TInputOptionWizardPage;
  Upgrade: Boolean;

procedure InitializeWizard;
begin
  ModelPage := CreateInputOptionPage(wpSelectTasks, 'Распознавание речи',
    'Как Джарвису тебя слушать?',
    'Для быстрого распознавания интернет не нужен. Потом выбор можно поменять в настройках Джарвиса.',
    True, False);
  ModelPage.Add('Быстрое (маленькая модель). Уже внутри, скачивать ничего не надо');
  ModelPage.Add('Точное (большая модель). Скачается около 2 ГБ, нужно 5 ГБ на диске');
  if CompareText(ExpandConstant('{param:MODEL|' + GetPreviousData('Model', 'small') + '}'), 'big') = 0 then
    ModelPage.SelectedValueIndex := 1
  else
    ModelPage.SelectedValueIndex := 0;
end;

function ChosenModel: String;
begin
  if ModelPage.SelectedValueIndex = 1 then Result := 'big' else Result := 'small';
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'Model', ChosenModel);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + 'Распознавание речи:' + NewLine + Space;
  if ChosenModel = 'big' then
    Result := Result + 'Точное, большая модель'
  else
    Result := Result + 'Быстрое, маленькая модель';
end;

function DesktopAllowed: Boolean;
{ Бывает, что Windows не разрешает писать на рабочий стол. Установку это срывать не должно }
var
  Trial: String;
begin
  Trial := ExpandConstant('{autodesktop}\MyJarvis-проверка.tmp');
  Result := FileExists(ExpandConstant('{autodesktop}\Мой Джарвис.lnk')) or SaveStringToFile(Trial, '', False);
  DeleteFile(Trial);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Upgrade := FileExists(ExpandConstant('{app}\MyJarvis.exe'));
  if Upgrade then
    ExecAsOriginalUser(ExpandConstant('{app}\MyJarvis.exe'), '--quit', '', SW_SHOW,
      ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Options: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  if Upgrade and WizardSilent then
    Options := 'keep'  { обновление ничего не меняет в настройках человека }
  else begin
    Options := ChosenModel;
    if WizardIsTaskSelected('autostart') then
      Options := Options + ' --autostart on'
    else
      Options := Options + ' --autostart off';
  end;
  if WizardIsTaskSelected('desktop') and not DesktopAllowed then
    SuppressibleMsgBox('Windows не разрешила создать ярлык на рабочем столе. Джарвис есть в меню «Пуск»: '
      + 'найди там «Мой Джарвис».', mbInformation, MB_OK, IDOK);
  WizardForm.StatusLabel.Caption := 'Готовлю распознавание речи…';
  WizardForm.FilenameLabel.Caption := '';
  if not ExecAsOriginalUser(ExpandConstant('{app}\MyJarvis.exe'), '--setup ' + Options, '',
    SW_SHOW, ewWaitUntilTerminated, Code) then
    SuppressibleMsgBox('Джарвис установлен, но не запускается: ' + SysErrorMessage(Code),
      mbError, MB_OK, IDOK)
  else if (Code <> 0) and (Code <> 1) then
    SuppressibleMsgBox('Не получилось подготовить распознавание речи (код ' + IntToStr(Code) + '). Запусти Джарвиса: '
      + 'если чего-то не хватает, он сам покажет, что делать.', mbInformation, MB_OK, IDOK);
end;

function MayStart: Boolean;
begin
  { При тихой установке программа включается, только если об этом попросило обновление }
  Result := (not WizardSilent) or (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Options: String;
  Code: Integer;
begin
  if Step <> usUninstall then
    Exit;
  Options := '--remove';
  if SuppressibleMsgBox('Удалить и твои настройки, команды и ключи нейросетей?' + #13#10
    + 'Если ответить «Нет», они пригодятся, когда поставишь Джарвиса снова.',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    Options := Options + ' --all';
  Exec(ExpandConstant('{app}\MyJarvis.exe'), '--quit', '', SW_SHOW, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{app}\MyJarvis.exe'), Options, '', SW_SHOW, ewWaitUntilTerminated, Code);
end;
