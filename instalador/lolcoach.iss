; Instalador de LoL Coach (Inno Setup 6). No lo compiles a mano: usa instalador\construir.py, que antes arma el
; programa con PyInstaller (build\programa\LoLCoach) y revisa que no lleve datos tuyos.
;
; Se instala para tu usuario, sin permisos de administrador, en %LOCALAPPDATA%\Programs\LoL Coach. Tus datos
; (ajustes, historial, voces, log) van aparte, en %LOCALAPPDATA%\LoL Coach: actualizar no los toca y al desinstalar
; se pregunta si borrarlos.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "LoL Coach"
#define AppExe "LoLCoach.exe"
#define AppUrl "https://github.com/Juanda9919/lol-coach"

[Setup]
AppId={{8051A841-0964-48E6-B988-954EFD73D65F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=..\dist
OutputBaseFilename=LoLCoach-Setup-{#AppVersion}
SetupIconFile=..\ui\icono.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; La app abierta tiene este mutex: el instalador te pide cerrarla antes de actualizarla o desinstalarla.
AppMutex=LoLCoachApp
ShowLanguageDialog=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Messages]
FinishedLabel=LoL Coach quedó instalado. Ábrelo antes o durante una partida y te va dando consejos.%n%nLa IA gratis funciona con Ollama (ollama.com): si falta algo, la app te avisa y te guía para descargarlo.

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el &escritorio"; GroupDescription: "Accesos directos:"

[InstallDelete]
; Al actualizar, fuera los archivos del programa anterior (tus datos están en otra carpeta y no se tocan).
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\build\programa\LoLCoach\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "LoLCoach.App"; Comment: "Coach con IA para League of Legends"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "LoLCoach.App"; Tasks: escritorio

[Run]
Filename: "{app}\{#AppExe}"; Description: "Abrir LoL Coach ahora"; Flags: nowait postinstall skipifsilent
Filename: "https://ollama.com/download"; Description: "Descargar Ollama, la IA gratis que usa la app (abre ollama.com)"; Flags: shellexec postinstall skipifsilent nowait; Check: not OllamaInstalado
Filename: "https://go.microsoft.com/fwlink/p/?LinkId=2124703"; Description: "Instalar Microsoft Edge WebView2 (la app lo necesita para mostrarse)"; Flags: shellexec postinstall skipifsilent nowait; Check: not WebView2Instalado

[Code]
function OllamaInstalado: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe'))
    or FileExists(ExpandConstant('{commonpf64}\Ollama\ollama.exe'))
    or (FileSearch('ollama.exe', GetEnv('PATH')) <> '');
end;

function VersionValida(Raiz: Integer; Clave: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Raiz, Clave, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function WebView2Instalado: Boolean;
begin
  Result := VersionValida(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}')
    or VersionValida(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Codigo: Integer;
  Parametros: String;
  BorrarDatos: Boolean;
begin
  if CurUninstallStep = usUninstall then
  begin
    BorrarDatos := SuppressibleMsgBox(
      '¿Borrar también tus datos de LoL Coach?' + #13#10#13#10 +
      'Son tus ajustes, tu historial de partidas y reportes, las voces descargadas, y la API key y la ' +
      'contraseña del correo guardadas en Windows.' + #13#10#13#10 +
      'Si piensas volver a instalar la app, elige No y la encontrarás como la dejaste.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
    { Quita la tarea programada del parche (solo si es de esta copia) y, si lo pediste, las claves guardadas. }
    Parametros := '--desinstalar';
    if BorrarDatos then
      Parametros := Parametros + ' --borrar-claves';
    Exec(ExpandConstant('{app}\{#AppExe}'), Parametros, '', SW_HIDE, ewWaitUntilTerminated, Codigo);
    if BorrarDatos then
      DelTree(ExpandConstant('{localappdata}\{#AppName}'), True, True, True);
  end;
end;
