"""LoL Coach: asistente para partidas de League of Legends con Claude."""

import os
import sys
from pathlib import Path

__version__ = "1.0.0"
NOMBRE_APP = "LoL Coach"

# Instalada (el LoLCoach.exe que arma el instalador, ver instalador/): los archivos del programa van junto al .exe
# y los tuyos en %LOCALAPPDATA%\LoL Coach, porque la carpeta del programa se reemplaza al actualizar y se borra al
# desinstalar. Desde el código fuente, todo queda en la carpeta del proyecto, como siempre.
EMPAQUETADA = bool(getattr(sys, "frozen", False))
if EMPAQUETADA:
    RAIZ = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))  # ui/ y ejemplos/
    CARPETA_USUARIO = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NOMBRE_APP
else:
    RAIZ = Path(__file__).resolve().parent.parent
    CARPETA_USUARIO = RAIZ
CARPETA_PARTIDAS = CARPETA_USUARIO / "partidas"   # registros de cada partida e historial
CARPETA_DATOS = CARPETA_USUARIO / "datos"         # ajustes, caché de Data Dragon y log de la app
