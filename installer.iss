; MrCaptions installer (Inno Setup 6). Build:  ISCC installer.iss   (after build.ps1)
; Installs for the current user (no admin needed), so projects, models and updates can be written next to the app.
#ifndef AppVer
#define AppVer "1.4.6"
#endif
[Setup]
AppId={{8F3C2A7E-5B1D-4E2A-9C61-4D7B2E0A1F55}
AppName=MrCaptions
AppVersion={#AppVer}
AppVerName=MrCaptions {#AppVer}
AppPublisher=Saeed Bwp
AppPublisherURL=https://youtube.com/@SaeedBwp
DefaultDirName={localappdata}\Programs\MrCaptions
DefaultGroupName=MrCaptions
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=release
OutputBaseFilename=MrCaptions-Setup-{#AppVer}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\MrCaptions.exe
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\MrCaptions\MrCaptions.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\MrCaptions\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\MrCaptions\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "dist\MrCaptions\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "installed.txt"; DestDir: "{app}"; Flags: ignoreversion
; the tiny speech model comes with the app, so captions work at once (small is added when it is in dist)
Source: "dist\MrCaptions\models\tiny\*"; DestDir: "{app}\models\tiny"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist
Source: "dist\MrCaptions\models\small\*"; DestDir: "{app}\models\small"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\MrCaptions"; Filename: "{app}\MrCaptions.exe"; IconFilename: "{app}\_internal\app.ico"
Name: "{autodesktop}\MrCaptions"; Filename: "{app}\MrCaptions.exe"; IconFilename: "{app}\_internal\app.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\MrCaptions.exe"; Description: "Open MrCaptions now"; Flags: nowait postinstall skipifsilent
; the in-app updater runs this installer silently with /RELAUNCH: open the updated app when it is done
Filename: "{app}\MrCaptions.exe"; Flags: nowait; Check: Relaunch

[UninstallDelete]
Type: filesandordirs; Name: "{app}\temp"

[Code]
function Relaunch: Boolean;
var i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/RELAUNCH') = 0 then Result := True;
end;

// Where the installer was downloaded from: Windows keeps the download page in the installer's Zone.Identifier
// stream. Only the website names are kept (e.g. youtube.com, github.com), for the app's anonymous usage stats.
function HostOf(U: String): String;
var p: Integer;
begin
  Result := '';
  p := Pos('://', U);
  if p = 0 then Exit;
  U := Copy(U, p + 3, Length(U));
  p := Pos('/', U); if p > 0 then U := Copy(U, 1, p - 1);
  p := Pos('?', U); if p > 0 then U := Copy(U, 1, p - 1);
  p := Pos('#', U); if p > 0 then U := Copy(U, 1, p - 1);
  p := Pos('@', U); if p > 0 then U := Copy(U, p + 1, Length(U));
  p := Pos(':', U); if p > 0 then U := Copy(U, 1, p - 1);
  U := Lowercase(Trim(U));
  if Copy(U, 1, 4) = 'www.' then U := Copy(U, 5, Length(U));
  Result := U;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var lines, info: TArrayOfString; i: Integer; s, host, ref, f: String;
begin
  if CurStep <> ssPostInstall then Exit;
  f := ExpandConstant('{app}\install_source.txt');
  if Relaunch and FileExists(f) then Exit;  // an in-app update keeps the original download source
  host := ''; ref := '';
  if LoadStringsFromFile(ExpandConstant('{srcexe}') + ':Zone.Identifier', lines) then
    for i := 0 to GetArrayLength(lines) - 1 do
    begin
      s := Trim(lines[i]);
      if CompareText(Copy(s, 1, 8), 'HostUrl=') = 0 then host := HostOf(Copy(s, 9, Length(s)));
      if CompareText(Copy(s, 1, 12), 'ReferrerUrl=') = 0 then ref := HostOf(Copy(s, 13, Length(s)));
    end;
  SetArrayLength(info, 3);
  if Relaunch then info[0] := 'kind=update' else info[0] := 'kind=fresh';
  info[1] := 'referrer=' + ref;
  info[2] := 'download_host=' + host;
  SaveStringsToFile(f, info, False);
end;

// Uninstall leaves nothing behind: downloaded models, the GPU pack, settings and temp files always go.
// The user's own projects and voice-overs go too, after a Yes (a silent uninstall keeps them).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var app: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    app := ExpandConstant('{app}');
    DelTree(app + '\models', True, True, True);
    DelTree(app + '\gpu', True, True, True);
    DelTree(app + '\temp', True, True, True);
    DelTree(app + '\userdata', True, True, True);
    DeleteFile(app + '\install_source.txt');
    if DirExists(app + '\projects') or DirExists(app + '\voice') or DirExists(app + '\broll') or DirExists(app + '\sounds') then
    begin
      if (not UninstallSilent) and (MsgBox('Also delete your MrCaptions projects, voice-overs, downloaded B-roll and sounds?' + #13#10 + #13#10 +
          'Yes = remove everything.' + #13#10 + 'No = keep them in ' + app, mbConfirmation, MB_YESNO) = IDYES) then
      begin
        DelTree(app + '\projects', True, True, True);
        DelTree(app + '\voice', True, True, True);
        DelTree(app + '\broll', True, True, True);
        DelTree(app + '\sounds', True, True, True);
      end;
    end;
    RemoveDir(app);  // only if it is empty now
  end;
end;
