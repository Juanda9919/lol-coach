"""Lectura de la Live Client Data API (el servidor local que levanta el juego)."""

import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path

LIVE_URL = "https://127.0.0.1:2999/liveclientdata/allgamedata"


def es_partida(data):
    return isinstance(data, dict) and "activePlayer" in data and "allPlayers" in data


def leer_partida_en_vivo():
    """Devuelve el JSON de allgamedata, o None si no hay partida en curso."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # el cliente usa un certificado autofirmado en localhost
    try:
        with urllib.request.urlopen(LIVE_URL, context=ctx, timeout=3) as r:
            data = json.load(r)
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError, ValueError):
        return None
    return data if es_partida(data) else None  # None también en pantalla de carga o modo espectador


def leer_json(ruta):
    """Lee un allgamedata guardado. Acepta UTF-8 y UTF-16 (por si se guardó con > en PowerShell 5.1).

    Lanza OSError si no se puede abrir y ValueError si no es una partida válida.
    """
    crudo = Path(ruta).read_bytes()
    for codificacion in ("utf-8-sig", "utf-16"):
        try:
            data = json.loads(crudo.decode(codificacion))
        except (UnicodeDecodeError, ValueError):
            continue
        if not es_partida(data):
            raise ValueError("el archivo es JSON, pero no tiene el formato de /liveclientdata/allgamedata")
        return data
    raise ValueError("el archivo no es un JSON válido")
