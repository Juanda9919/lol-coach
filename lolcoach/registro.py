"""Registro de cada partida (consejos y chat, con tokens) e historial de partidas terminadas."""

import json
import threading
from datetime import datetime

from . import CARPETA_PARTIDAS
from .analisis import modo_es_aram, nombre_modo
from .reporte import existentes

RUTA_HISTORIAL = CARPETA_PARTIDAS / "historial.jsonl"
_bloqueo_historial = threading.Lock()


class RegistroPartida:
    """Un .jsonl por partida en la carpeta partidas/."""

    def __init__(self, ruta=None, prefijo="partida"):
        CARPETA_PARTIDAS.mkdir(parents=True, exist_ok=True)
        self.ruta = ruta or CARPETA_PARTIDAS / f"{prefijo}_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
        self._bloqueo = threading.Lock()

    def escribir(self, tipo, **datos):
        linea = json.dumps({"hora": datetime.now().isoformat(timespec="seconds"), "tipo": tipo, **datos},
                           ensure_ascii=False)
        with self._bloqueo, open(self.ruta, "a", encoding="utf-8") as f:
            f.write(linea + "\n")


def agregar_historial(entrada):
    CARPETA_PARTIDAS.mkdir(parents=True, exist_ok=True)
    with _bloqueo_historial, open(RUTA_HISTORIAL, "a", encoding="utf-8") as f:
        f.write(json.dumps(entrada, ensure_ascii=False) + "\n")


def leer_historial(limite=100):
    """Las últimas partidas terminadas, la más reciente primero, con "reporte": True si tienen reporte y el nombre
    del modo ("ARAM: Caos"). Las guardadas antes de que se anotara "aram" lo deducen de su modo."""
    try:
        lineas = RUTA_HISTORIAL.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    partidas = []
    for linea in lineas:
        try:
            partidas.append(json.loads(linea))
        except ValueError:
            continue
    con_reporte = existentes()
    for p in partidas:
        p["reporte"] = p.get("id") in con_reporte
        p["aram"] = bool(p.get("aram")) or modo_es_aram(p.get("modo"))
        p["modo_nombre"] = nombre_modo(p.get("modo")) if p.get("modo") else ""
    return partidas[-limite:][::-1]
