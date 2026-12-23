; ClipShift Windows installer (1.2.56). Built by installer/windows/build_installer.py:
;   ISCC /DAppVersion=1.2.56 /DStageDir=<staged app> /DOutDir=<dist> ClipShift.iss
; Per-user install into %LOCALAPPDATA%\Programs\ClipShift (no admin), Start menu shortcut,
; optional desktop shortcut, Apps & features entry. Never touches projects or settings: the
; uninstaller asks (default: keep). Works with Inno Setup 6.x and 7.x.

#ifndef AppVersion
  #error AppVersion is required (/DAppVersion=x.y.z)
#endif
#ifndef StageDir
  #error StageDir is required (/DStageDir=...)
#endif
#ifndef OutDir
  #define OutDir "."
#endif

#define AppName "ClipShift"
#define AppExe "ClipShift.exe"

[Setup]
; Never change the AppId: updates and the uninstaller find the installed copy through it.
AppId={{6B0C8E52-3F0B-4C5E-9E7B-5A1C2D7E8F31}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=ClipShift
AppPublisherURL=https://github.com/utkualsir/sharkyclips
AppSupportURL=https://github.com/utkualsir/sharkyclips/issues
AppUpdatesURL=https://github.com/utkualsir/sharkyclips/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} setup
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableReadyPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutDir}
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
SetupIconFile={#StageDir}\assets\icon\clipshift.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
#ifdef TestBuild
Compression=lzma2/fast
#else
Compression=lzma2/ultra64
#endif
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
WizardStyle=modern
; "CS" gradient wizard art (installer/make_icons.py draws them)
WizardImageFile={#SourcePath}wizard.bmp,{#SourcePath}wizard-150.bmp,{#SourcePath}wizard-200.bmp
WizardSmallImageFile={#SourcePath}wizard-small.bmp,{#SourcePath}wizard-small-150.bmp,{#SourcePath}wizard-small-200.bmp
CloseApplications=no
RestartApplications=no
SetupLogging=yes
ShowLanguageDialog=auto
UsePreviousTasks=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "hu"; MessagesFile: "compiler:Languages\Hungarian.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
en.DesktopIcon=Create a desktop shortcut
tr.DesktopIcon=Masaüstüne kısayol oluştur
de.DesktopIcon=Desktop-Verknüpfung erstellen
hu.DesktopIcon=Asztali parancsikon létrehozása
ru.DesktopIcon=Создать ярлык на рабочем столе
en.LaunchNow=Start ClipShift now
tr.LaunchNow=ClipShift'i şimdi başlat
de.LaunchNow=ClipShift jetzt starten
hu.LaunchNow=ClipShift indítása most
ru.LaunchNow=Запустить ClipShift
en.Downgrade=A newer ClipShift (%1) is already installed. This installer has %2.%n%nClipShift never goes back to an older version.
tr.Downgrade=Daha yeni bir ClipShift (%1) zaten kurulu. Bu kurulum dosyası %2 sürümünü içeriyor.%n%nClipShift hiçbir zaman eski bir sürüme dönmez.
de.Downgrade=Ein neueres ClipShift (%1) ist bereits installiert. Dieses Setup enthält %2.%n%nClipShift geht nie auf eine ältere Version zurück.
hu.Downgrade=Már telepítve van egy újabb ClipShift (%1). Ez a telepítő a(z) %2 verziót tartalmazza.%n%nA ClipShift soha nem tér vissza régebbi verzióra.
ru.Downgrade=Уже установлена более новая версия ClipShift (%1). Этот установщик содержит %2.%n%nClipShift никогда не возвращается к старой версии.
en.AskProjects=Also delete your ClipShift projects and rendered clips?%n%n%1%n%nThis cannot be undone. Choose No to keep them.
tr.AskProjects=ClipShift projeleriniz ve hazırlanmış klipleriniz de silinsin mi?%n%n%1%n%nBu geri alınamaz. Saklamak için Hayır'ı seçin.
de.AskProjects=Auch Ihre ClipShift-Projekte und fertigen Clips löschen?%n%n%1%n%nDas kann nicht rückgängig gemacht werden. Wählen Sie Nein, um sie zu behalten.
hu.AskProjects=Törli a ClipShift projektjeit és elkészült klipjeit is?%n%n%1%n%nEz nem vonható vissza. A megtartáshoz válassza a Nem lehetőséget.
ru.AskProjects=Удалить также ваши проекты ClipShift и готовые клипы?%n%n%1%n%nЭто нельзя отменить. Выберите «Нет», чтобы сохранить их.
en.AskSettings=Delete your settings, sign-ins and learned title style?%n%n%1%n%nChoose No to keep them for a later install.
tr.AskSettings=Ayarlarınız, oturum açmalarınız ve öğrenilmiş başlık tarzınız silinsin mi?%n%n%1%n%nSonraki bir kurulum için saklamak üzere Hayır'ı seçin.
de.AskSettings=Ihre Einstellungen, Anmeldungen und Ihren gelernten Titelstil löschen?%n%n%1%n%nWählen Sie Nein, um sie für eine spätere Installation zu behalten.
hu.AskSettings=Törli a beállításait, bejelentkezéseit és a megtanult címstílust?%n%n%1%n%nA megtartáshoz válassza a Nem lehetőséget.
ru.AskSettings=Удалить настройки, входы в аккаунты и выученный стиль заголовков?%n%n%1%n%nВыберите «Нет», чтобы сохранить их.
en.AskModels=Delete the downloaded AI models and tools (Whisper models, GPU libraries, Deno)?%n%nThey can be downloaded again. Ollama is a separate app: remove it in Apps & features if you want.
tr.AskModels=İndirilen yapay zekâ modelleri ve araçlar (Whisper modelleri, GPU kütüphaneleri, Deno) silinsin mi?%n%nTekrar indirilebilirler. Ollama ayrı bir uygulamadır: isterseniz Uygulamalar listesinden kaldırın.
de.AskModels=Die heruntergeladenen KI-Modelle und Werkzeuge (Whisper-Modelle, GPU-Bibliotheken, Deno) löschen?%n%nSie können erneut heruntergeladen werden. Ollama ist eine eigene App.
hu.AskModels=Törli a letöltött MI-modelleket és eszközöket (Whisper-modellek, GPU-könyvtárak, Deno)?%n%nÚjra letölthetők. Az Ollama külön alkalmazás.
ru.AskModels=Удалить загруженные модели ИИ и инструменты (модели Whisper, библиотеки GPU, Deno)?%n%nИх можно скачать снова. Ollama — отдельное приложение.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; Flags: unchecked

; A clean runtime on every update (stale packages / old files never linger): 1.2.97 moves the old
; files into {app}\_previous first (BackupPrevious) instead of deleting them, and puts them back when
; the install fails (DeinitializeSetup), so a failed update leaves the old version working. User data
; is never in {app}: settings in %USERPROFILE%\.sharkyclips, projects in Videos\ClipShift, models in
; their caches, GPU libraries in %LOCALAPPDATA%\ClipShift\runtime.

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; copied again last: the hook lets the update test make an install fail after the files are in
Source: "{#StageDir}\VERSION"; DestDir: "{app}"; Flags: ignoreversion; BeforeInstall: TestFailHook

[Icons]
; 1.2.97: the same AppUserModelID as the app window (desktop.APP_ID): the taskbar shows ClipShift
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExe}"; AppUserModelID: "ClipShift.App"; Check: WantIcons
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExe}"; AppUserModelID: "ClipShift.App"; Tasks: desktopicon; Check: WantIcons

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchNow}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: RelaunchAfterSilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\frontend"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: files; Name: "{app}\updating.flag"
Type: filesandordirs; Name: "{app}\_previous"
Type: dirifempty; Name: "{app}"

[Code]
const
  BackupName = '_previous';
  WebView2Key = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';

var
  PathsLoaded: Boolean;
  PathWorkspace, PathSettings, PathRuntime, PathHf: String;
  BackedUp, InstallDone: Boolean;
  TestLock: TFileStream;

// Update test only (/SCTESTNOICONS=1): no shortcuts, so a test install never touches the real ones.
function WantIcons(): Boolean;
begin
  Result := ExpandConstant('{param:SCTESTNOICONS|0}') <> '1';
end;

function RelaunchAfterSilent(): Boolean;
begin
  Result := WizardSilent() and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

// "1.2.10" -> comparable parts (never a string compare: 1.2.10 > 1.2.9)
function VersionPart(var S: String): Integer;
var
  P: Integer;
begin
  P := Pos('.', S);
  if P = 0 then begin
    Result := StrToIntDef(S, 0);
    S := '';
  end else begin
    Result := StrToIntDef(Copy(S, 1, P - 1), 0);
    S := Copy(S, P + 1, Length(S));
  end;
end;

function CompareVersions(A, B: String): Integer;
var
  I, X, Y: Integer;
begin
  Result := 0;
  for I := 1 to 3 do begin
    X := VersionPart(A);
    Y := VersionPart(B);
    if X > Y then begin Result := 1; exit; end;
    if X < Y then begin Result := -1; exit; end;
  end;
end;

function InstalledVersion(): String;
begin
  Result := '';
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0C8E52-3F0B-4C5E-9E7B-5A1C2D7E8F31}_is1',
                             'DisplayVersion', Result) then
    Result := '';
end;

function InitializeSetup(): Boolean;
var
  Old: String;
begin
  Result := True;
  Old := InstalledVersion();
  if (Old <> '') and (CompareVersions(Old, '{#AppVersion}') > 0) and
     (ExpandConstant('{param:ALLOWDOWNGRADE|0}') <> '1') then begin
    SuppressibleMsgBox(FmtMessage(CustomMessage('Downgrade'), [Old, '{#AppVersion}']), mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

// Every process whose exe lies in the install folder (the launcher first, then its Python and
// FFmpeg). By path, never by process tree: the update's own installer was started by ClipShift'
// server and must survive this. The uninstaller runs from a temporary copy, and is skipped anyway.
procedure KillAppProcesses();
var
  Code: Integer;
  Script: String;
begin
  // The folder goes in as a -File argument (taken literally: a ' in a user name can't break it).
  Script := ExpandConstant('{tmp}\sharkyclips-close.ps1');
  SaveStringToFile(Script,
    'param([string]$AppDir)' + #13#10 +
    '$d = $AppDir.TrimEnd([char]92) + [char]92' + #13#10 +
    '$p = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($d, [StringComparison]::OrdinalIgnoreCase) -and $_.ProcessName -notlike ''unins*'' })' + #13#10 +
    '$p | Where-Object { $_.ProcessName -eq ''ClipShift'' } | Stop-Process -Force -ErrorAction SilentlyContinue' + #13#10 +
    '$p | Stop-Process -Force -ErrorAction SilentlyContinue' + #13#10, False);
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + Script + '" "' + ExpandConstant('{app}') + '"',
       '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

// Close a running ClipShift before its files are replaced. updating.flag tells the launcher
// that its server was closed on purpose (no error window).
procedure StopRunningCopy();
var
  Dir: String;
begin
  Dir := ExpandConstant('{app}');
  SaveStringToFile(Dir + '\updating.flag', GetDateTimeString('yyyy-mm-dd hh:nn:ss', '-', ':'), False);
  KillAppProcesses();
  Sleep(800);
end;

// ------------------------------------------------------------------ 1.2.97 safe updates

function BackupDir(): String;
begin
  Result := ExpandConstant('{app}\') + BackupName;
end;

// Not part of the version: the backup itself, the update marker, the uninstaller (unins000.*).
function KeepInPlace(Name: String): Boolean;
begin
  Result := (Name = '.') or (Name = '..') or (CompareText(Name, BackupName) = 0) or
            (CompareText(Name, 'updating.flag') = 0) or (Pos('unins', Lowercase(Name)) = 1);
end;

function ListEntries(Dir: String): TArrayOfString;
var
  F: TFindRec;
  N: Integer;
begin
  N := 0;
  SetArrayLength(Result, 0);
  if FindFirst(Dir + '\*', F) then begin
    try
      repeat
        if not KeepInPlace(F.Name) then begin
          SetArrayLength(Result, N + 1);
          Result[N] := F.Name;
          N := N + 1;
        end;
      until not FindNext(F);
    finally
      FindClose(F);
    end;
  end;
end;

procedure RemoveEntry(Path: String);
begin
  if DirExists(Path) then DelTree(Path, True, True, True) else DeleteFile(Path);
end;

// Put the old version back: drop what the failed install left, move _previous\* home again.
procedure RestorePrevious();
var
  App: String;
  Names: TArrayOfString;
  I: Integer;
begin
  App := ExpandConstant('{app}');
  if not DirExists(BackupDir()) then exit;
  Log('Update failed: restoring the previous version from ' + BackupDir());
  Names := ListEntries(BackupDir());
  for I := 0 to GetArrayLength(Names) - 1 do begin
    if FileExists(App + '\' + Names[I]) or DirExists(App + '\' + Names[I]) then
      RemoveEntry(App + '\' + Names[I]);
    if not RenameFile(BackupDir() + '\' + Names[I], App + '\' + Names[I]) then
      Log('Could not restore ' + Names[I]);
  end;
  RemoveDir(BackupDir());
end;

// Move the installed version aside (it was deleted before 1.2.97). A move that fails puts the
// moved part back, and the update then overwrites in place as before.
procedure BackupPrevious();
var
  App: String;
  Names: TArrayOfString;
  I, J: Integer;
begin
  App := ExpandConstant('{app}');
  if not FileExists(App + '\{#AppExe}') then exit;  // a first install: nothing to keep
  if DirExists(BackupDir()) then DelTree(BackupDir(), True, True, True);
  if not CreateDir(BackupDir()) then exit;
  Names := ListEntries(App);
  for I := 0 to GetArrayLength(Names) - 1 do begin
    if not RenameFile(App + '\' + Names[I], BackupDir() + '\' + Names[I]) then begin
      Log('Could not move ' + Names[I] + ' aside: updating in place');
      for J := 0 to I - 1 do
        RenameFile(BackupDir() + '\' + Names[J], App + '\' + Names[J]);
      RemoveDir(BackupDir());
      exit;
    end;
  end;
  BackedUp := True;
  Log('Previous version moved to ' + BackupDir());
end;

// A crash / power cut in the middle of an earlier update left _previous behind.
procedure RecoverInterruptedUpdate();
begin
  if not DirExists(BackupDir()) then exit;
  if not FileExists(ExpandConstant('{app}\python\pythonw.exe')) and FileExists(BackupDir() + '\python\pythonw.exe') then
    RestorePrevious()
  else
    DelTree(BackupDir(), True, True, True);
end;

// Update test only (/SCTESTFAIL=1): an install that fails after the files were copied, like a
// file in use: VERSION is held open, its copy fails, a silent setup answers Abort and rolls back.
// (An exception here only shows an error box that a silent setup answers OK, and goes on.)
procedure TestFailHook();
begin
  if ExpandConstant('{param:SCTESTFAIL|0}') = '1' then
    TestLock := TFileStream.Create(ExpandConstant('{app}\VERSION'), fmOpenReadWrite or fmShareExclusive);
end;

function WebView2Installed(): Boolean;
var
  V: String;
begin
  Result := False;
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0') then Result := True
  else if RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0') then Result := True
  else if RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WebView2Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0') then Result := True;
end;

function SignedByMicrosoft(Path: String): Boolean;
var
  Code: Integer;
  Script: String;
begin
  Script := ExpandConstant('{tmp}\sharkyclips-sig.ps1');
  SaveStringToFile(Script,
    'param([string]$F)' + #13#10 +
    '$s = Get-AuthenticodeSignature -LiteralPath $F' + #13#10 +
    'if ($s.Status -eq ''Valid'' -and $s.SignerCertificate.Subject -like ''*O=Microsoft Corporation*'') { exit 0 } else { exit 1 }' + #13#10, False);
  Result := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + Script + '" "' + Path + '"',
       '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

// The app window needs the Microsoft Edge WebView2 Runtime (built into Windows 11, usually there on
// Windows 10). Missing: Microsoft's own small installer, checked for Microsoft's signature, per user
// without admin. Any failure: ClipShift opens in the browser and says why.
procedure InstallWebView2();
var
  Exe: String;
  Code: Integer;
begin
  if WebView2Installed() or (ExpandConstant('{param:NOWEBVIEW2|0}') = '1') then exit;
  Log('WebView2 Runtime missing: downloading Microsoft''s installer');
  try
    DownloadTemporaryFile(WebView2Url, 'MicrosoftEdgeWebview2Setup.exe', '', nil);
    Exe := ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe');
    if not SignedByMicrosoft(Exe) then begin
      Log('WebView2 installer is not signed by Microsoft: skipped');
      exit;
    end;
    if Exec(Exe, '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Log('WebView2 installer exit code ' + IntToStr(Code))
    else
      Log('WebView2 installer did not start');
  except
    Log('WebView2 download failed: ' + GetExceptionMessage());
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}')) then begin
    StopRunningCopy();
    RecoverInterruptedUpdate();
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    BackupPrevious();
  if CurStep = ssPostInstall then begin
    InstallDone := True;
    if DirExists(BackupDir()) then DelTree(BackupDir(), True, True, True);
    DeleteFile(ExpandConstant('{app}\updating.flag'));
    InstallWebView2();
  end;
end;

// The install failed (or was cancelled) after the old version was moved aside: put it back and,
// for an in-app update (/RELAUNCH=1), start it again. The app then says the update didn't finish.
procedure DeinitializeSetup();
var
  Code: Integer;
begin
  if TestLock <> nil then begin
    TestLock.Free;
    TestLock := nil;
  end;
  if BackedUp and not InstallDone then begin
    RestorePrevious();
    DeleteFile(ExpandConstant('{app}\updating.flag'));
    if RelaunchAfterSilent() then
      Exec(ExpandConstant('{app}\{#AppExe}'), '', ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, Code);
  end;
end;

// ------------------------------------------------------------------ uninstall

procedure LoadPaths();
var
  Code, I, P: Integer;
  Tmp: String;
  Lines: TArrayOfString;
  Key, Val: String;
begin
  if PathsLoaded then exit;
  PathsLoaded := True;
  Tmp := ExpandConstant('{tmp}\sharkyclips-paths.txt');
  // Python knows where the projects really are (config workspace_dir, the migrated git folder ...)
  if Exec(ExpandConstant('{cmd}'), '/C ""' + ExpandConstant('{app}\python\python.exe') + '" "' +
          ExpandConstant('{app}\backend\cli.py') + '" installer-paths > "' + Tmp + '" 2>nul"',
          ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and LoadStringsFromFile(Tmp, Lines) then begin
    for I := 0 to GetArrayLength(Lines) - 1 do begin
      P := Pos('=', Lines[I]);
      if P > 0 then begin
        Key := Copy(Lines[I], 1, P - 1);
        Val := Trim(Copy(Lines[I], P + 1, Length(Lines[I])));
        if Key = 'workspace' then PathWorkspace := Val;
        if Key = 'settings' then PathSettings := Val;
        if Key = 'runtime' then PathRuntime := Val;
        if Key = 'hf_cache' then PathHf := Val;
      end;
    end;
  end;
  if PathSettings = '' then PathSettings := ExpandConstant('{%USERPROFILE}\.sharkyclips');
  if PathRuntime = '' then PathRuntime := ExpandConstant('{localappdata}\ClipShift');
end;

function IsSafeToDelete(Dir: String): Boolean;
var
  D: String;
begin
  // Never a drive root, the user folder itself or a Windows folder.
  D := Lowercase(RemoveBackslashUnlessRoot(Dir));
  Result := (Length(D) > 10) and (D <> Lowercase(ExpandConstant('{%USERPROFILE}'))) and
            (Pos(Lowercase(ExpandConstant('{win}')), D) <> 1) and DirExists(Dir);
end;

procedure DeleteWhisperModels();
var
  F: TFindRec;
begin
  if (PathHf = '') or not DirExists(PathHf) then exit;
  if FindFirst(PathHf + '\models--*faster-whisper*', F) then begin
    try
      repeat
        if (F.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          DelTree(PathHf + '\' + F.Name, True, True, True);
      until not FindNext(F);
    finally
      FindClose(F);
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DelProjects, DelSettings, DelModels: Boolean;
begin
  if CurUninstallStep = usUninstall then begin
    KillAppProcesses();
    // A silent uninstall (/SILENT, /VERYSILENT: the CI test, scripts) never asks and keeps everything.
    if UninstallSilent() then exit;
    LoadPaths();
    DelProjects := (PathWorkspace <> '') and DirExists(PathWorkspace) and
      (SuppressibleMsgBox(FmtMessage(CustomMessage('AskProjects'), [PathWorkspace]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES);
    DelSettings := DirExists(PathSettings) and
      (SuppressibleMsgBox(FmtMessage(CustomMessage('AskSettings'), [PathSettings]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES);
    DelModels := (DirExists(PathRuntime) or ((PathHf <> '') and DirExists(PathHf))) and
      (SuppressibleMsgBox(CustomMessage('AskModels'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES);
    if DelProjects and IsSafeToDelete(PathWorkspace) then DelTree(PathWorkspace, True, True, True);
    if DelSettings and IsSafeToDelete(PathSettings) then DelTree(PathSettings, True, True, True);
    if DelModels then begin
      if IsSafeToDelete(PathRuntime) then DelTree(PathRuntime, True, True, True);
      DeleteWhisperModels();
    end;
  end;
end;
