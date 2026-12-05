# Receta de PyInstaller: convierte la app (app.py) en build\programa\LoLCoach\LoLCoach.exe, que funciona sin
# tener Python instalado. No la corras a mano: usa instalador\construir.py, que además revisa el resultado y arma
# el instalador.
#
# Solo entra el programa: el código, ui/ y la partida de ejemplo. Tus datos (datos/, partidas/) nunca entran.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

RAIZ = Path(SPECPATH).parent

datas = [
    (str(RAIZ / "ui"), "ui"),
    (str(RAIZ / "ejemplos" / "partida_ejemplo.json"), "ejemplos"),
]
# Piper (voces neurales) necesita sus datos de pronunciación (espeak-ng-data); lo de entrenar voces no hace falta.
datas += collect_data_files("piper", excludes=["train/**", "img/**", "templates/**", "**/*.pyi"])

a = Analysis(
    [str(RAIZ / "app.py")],
    pathex=[str(RAIZ)],
    datas=datas,
    hiddenimports=["actualizar_parche"],  # lo usa la tarea programada: LoLCoach.exe --actualizar-parche
    excludes=["tkinter", "piper.train", "pytest", "IPython", "matplotlib", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LoLCoach",
    icon=str(RAIZ / "ui" / "icono.ico"),
    console=False,       # sin ventana negra de consola
    upx=False,           # comprimir con UPX hace que algunos antivirus lo marquen por error
    version=str(RAIZ / "build" / "version.txt"),  # nombre y versión que muestra Windows (lo escribe construir.py)
)
coll = COLLECT(exe, a.binaries, a.datas, name="LoLCoach", upx=False)
