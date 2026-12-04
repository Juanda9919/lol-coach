"""LoL Coach: asistente para partidas de League of Legends con Claude."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_PARTIDAS = RAIZ / "partidas"   # registros de cada partida e historial
CARPETA_DATOS = RAIZ / "datos"         # ajustes, caché de Data Dragon y log de la app
