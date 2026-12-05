"""Arma el instalador de LoL Coach: dist\\LoLCoach-Setup-<versión>.exe.

Uso, desde la carpeta del proyecto:   .venv\\Scripts\\python instalador\\construir.py
(o doble clic en instalador\\Crear instalador.cmd)

1. PyInstaller convierte la app en build\\programa\\LoLCoach\\: LoLCoach.exe y lo que necesita, sin Python.
2. Revisa que en lo que se va a repartir no haya nada tuyo: ni archivos de datos\\ o partidas\\, ni tu correo, tu
   Riot ID, tu API key o la contraseña del correo. Si encuentra algo, se detiene sin armar el instalador.
   Nunca muestra esos valores: solo dónde aparecen.
3. Inno Setup arma el instalador (instalador\\lolcoach.iss) con eso.

Necesita PyInstaller (.venv\\Scripts\\python -m pip install -r instalador\\requisitos.txt) e Inno Setup 6
(winget install JRSoftware.InnoSetup). La versión sale de lolcoach\\__init__.py (__version__).
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from lolcoach import __version__  # noqa: E402

BUILD = RAIZ / "build"
PROGRAMA = BUILD / "programa" / "LoLCoach"
DIST = RAIZ / "dist"
# Nombres que solo pueden venir de tus carpetas datos\ y partidas\.
CARPETAS_PROHIBIDAS = {"datos", "partidas"}
ARCHIVOS_PROHIBIDOS = {"config.json", "perfil.json", "historial.jsonl", "lolcoach.log", "parche.json", ".env"}
INNO = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe"]

VERSION_WINDOWS = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,
                    date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040A04B0', [
      StringStruct('CompanyName', 'LoL Coach'),
      StringStruct('FileDescription', 'LoL Coach'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'LoLCoach'),
      StringStruct('OriginalFilename', 'LoLCoach.exe'),
      StringStruct('ProductName', 'LoL Coach'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [0x040A, 1200])])
  ]
)
"""


def paso(texto):
    print(f"\n== {texto}", flush=True)


def fallar(texto):
    print(f"\nERROR: {texto}", flush=True)
    sys.exit(1)


def tus_datos():
    """{descripción: valor} de lo tuyo que nunca puede ir en el instalador. Los valores no se muestran nunca."""
    valores = {}

    def leer(ruta):
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    perfil = leer(RAIZ / "datos" / "riot" / "perfil.json")
    if perfil.get("riot_id"):
        valores["tu Riot ID"] = perfil["riot_id"]
        nombre = perfil["riot_id"].split("#")[0].strip()
        if len(nombre) >= 4:
            valores["tu nombre de invocador"] = nombre
    ajustes = leer(RAIZ / "datos" / "config.json")
    if ajustes.get("correo"):
        valores["tu correo"] = ajustes["correo"]
        usuario = ajustes["correo"].split("@")[0]
        if len(usuario) >= 5:
            valores["tu usuario de correo"] = usuario
    if len(ajustes.get("nota") or "") >= 20:
        valores["tu nota de qué quieres mejorar"] = ajustes["nota"]
    for variable in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        if len(os.environ.get(variable) or "") >= 10:
            valores[f"la clave de {variable}"] = os.environ[variable]
    try:
        from lolcoach.config import api_key_actual, clave_correo
        clave, _ = api_key_actual()
        if clave:
            valores["tu API key de Claude"] = clave
        if clave_correo():
            valores["la contraseña de aplicación del correo"] = clave_correo()
    except Exception as e:  # sin keyring, la revisión sigue con lo demás
        print(f"   (no pude leer las claves guardadas para buscarlas: {e})")
    return valores


def revisar(archivos, valores):
    """Busca archivos de tus carpetas y tus valores (en UTF-8 y UTF-16, sin distinguir mayúsculas)."""
    buscados = []
    for nombre, valor in valores.items():
        for codificacion in ("utf-8", "utf-16-le"):
            buscados.append((nombre, valor.lower().encode(codificacion)))
    hallazgos = []
    for ruta in archivos:
        partes = {p.lower() for p in ruta.relative_to(RAIZ).parts[:-1]}
        if ruta.is_relative_to(PROGRAMA) and (partes & CARPETAS_PROHIBIDAS or ruta.name.lower() in ARCHIVOS_PROHIBIDOS):
            hallazgos.append(f"{ruta.relative_to(RAIZ)}: archivo que parece de tus datos")
        contenido = ruta.read_bytes().lower()
        for nombre, patron in buscados:
            if patron in contenido:
                hallazgos.append(f"{ruta.relative_to(RAIZ)}: contiene {nombre}")
    return sorted(set(hallazgos))


def main():
    print(f"LoL Coach {__version__}: armando el instalador")
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        fallar("Falta PyInstaller. Instálalo con:  .venv\\Scripts\\python -m pip install -r instalador\\requisitos.txt")
    iscc = next((p for p in INNO if p.exists()), None) or (shutil.which("ISCC") and Path(shutil.which("ISCC")))
    if not iscc:
        fallar("Falta Inno Setup 6. Instálalo con:  winget install JRSoftware.InnoSetup")

    paso("1/3 PyInstaller: la app como programa de Windows (tarda unos minutos)")
    BUILD.mkdir(exist_ok=True)
    partes = [int(p) for p in __version__.split(".")] + [0] * 4
    (BUILD / "version.txt").write_text(VERSION_WINDOWS.format(t=tuple(partes[:4]), v=__version__), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "PyInstaller", str(RAIZ / "instalador" / "lolcoach.spec"),
                        "--noconfirm", "--clean", "--log-level", "WARN",
                        "--distpath", str(BUILD / "programa"), "--workpath", str(BUILD / "pyinstaller")], cwd=RAIZ)
    if r.returncode != 0 or not (PROGRAMA / "LoLCoach.exe").exists():
        fallar("PyInstaller no pudo armar el programa (mira los mensajes de arriba).")

    paso("2/3 Revisión: que no vaya nada tuyo en el instalador")
    valores = tus_datos()
    archivos = [p for p in PROGRAMA.rglob("*") if p.is_file()]
    # Lo que va comprimido dentro del .exe sale de estos archivos del proyecto: se revisan también.
    fuentes = [RAIZ / "app.py", RAIZ / "actualizar_parche.py", *sorted((RAIZ / "lolcoach").glob("*.py"))]
    print(f"   {len(archivos)} archivos del programa y {len(fuentes)} del código; "
          f"datos tuyos buscados: {', '.join(valores) or 'ninguno (no hay datos\\ en esta PC)'}")
    hallazgos = revisar(archivos + fuentes, valores)
    if hallazgos:
        for h in hallazgos:
            print("   - " + h)
        fallar("Encontré datos tuyos en lo que iba al instalador. No lo armé.")
    print("   Nada tuyo: bien.")

    paso("3/3 Inno Setup: el instalador")
    DIST.mkdir(exist_ok=True)
    r = subprocess.run([str(iscc), "/Qp", f"/DAppVersion={__version__}", str(RAIZ / "instalador" / "lolcoach.iss")],
                       cwd=RAIZ)
    instalador = DIST / f"LoLCoach-Setup-{__version__}.exe"
    if r.returncode != 0 or not instalador.exists():
        fallar("Inno Setup no pudo armar el instalador (mira los mensajes de arriba).")
    suma = hashlib.sha256(instalador.read_bytes()).hexdigest()
    print(f"\nListo: {instalador}  ({instalador.stat().st_size / 2**20:.0f} MB)\nSHA-256: {suma}")


if __name__ == "__main__":
    main()
