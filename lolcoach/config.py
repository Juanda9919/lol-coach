"""Ajustes de la app (datos/config.json), la API key de Anthropic y la contraseña del correo.

Ni la key ni la contraseña se guardan en el JSON. La key: la variable de entorno ANTHROPIC_API_KEY si
existe, y si no, la que el jugador guarde desde la app en el Administrador de credenciales de Windows
(vía keyring). La contraseña de aplicación del correo, solo en el Administrador de credenciales.
"""

import json
import logging
import os
import threading

from . import CARPETA_DATOS
from .claude import ESFUERZOS, MODELO_POR_DEFECTO
from .local import MODELO_LOCAL_POR_DEFECTO, URL_POR_DEFECTO
from .prompts import LARGOS_VOZ
from .voz import VELOCIDADES, VOCES_PIPER, VOZ_WINDOWS

try:
    import keyring
except ImportError:
    keyring = None

SERVICIO_KEYRING = "LoL Coach"
USUARIO_KEYRING = "anthropic_api_key"
USUARIO_CORREO = "clave_correo"
log = logging.getLogger(__name__)

DEFECTO = {
    "proveedor": "local",       # "local" (Ollama, gratis) o "claude" (API de Anthropic, de pago)
    "modelo_local": MODELO_LOCAL_POR_DEFECTO,
    "url_ollama": URL_POR_DEFECTO,  # sin control en la interfaz: solo si Ollama corre en otro puerto
    "modelo": MODELO_POR_DEFECTO,
    "esfuerzo_chat": "medium",  # chat y win conditions; el consejo automático va siempre en low
    "nota": "",
    "coach_auto": True,
    "intervalo": 60,
    "voz": False,
    "voz_id": "es_MX-claude-high",  # una voz de Piper (VOCES_PIPER en voz.py) o "windows"
    "voz_velocidad": 1.0,
    "voz_largo": "media",       # qué se lee de cada consejo: "corta", "media" o "completa" (LARGOS_VOZ)
    "voz_build": True,          # la voz también avisa qué comprar según tu build (al empezar, al completar un objeto...)
    "meta_cs": 7.0,
    "win_auto": True,
    "perfil_cliente": True,     # leer tu perfil (rango, maestría, historial) del cliente de LoL abierto
    "seleccion": True,          # ayuda en la selección de campeones (necesita perfil_cliente: también lee el cliente)
    "reporte": True,            # crear un reporte detallado al terminar cada partida
    "reporte_correo": False,    # y enviarlo por correo (necesita "correo" y su contraseña de aplicación)
    "correo": "",               # tu dirección: el reporte sale de tu cuenta hacia ti mismo
    "parche_opgg": True,        # datos de OP.GG (no son de Riot): campeones fuertes por línea y tu build
    "parche_tarea": True,       # tarea programada de Windows que actualiza el parche cada día
}


class Ajustes:
    def __init__(self, ruta=CARPETA_DATOS / "config.json"):
        self._ruta = ruta
        self._bloqueo = threading.Lock()
        self._valores = dict(DEFECTO)
        try:
            guardados = json.loads(ruta.read_text(encoding="utf-8"))
            self._valores.update(self._validar(guardados))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("No pude leer %s, uso los ajustes por defecto: %s", ruta, e)

    def __getitem__(self, clave):
        return self._valores[clave]

    def como_dict(self):
        return dict(self._valores)

    def actualizar(self, cambios):
        with self._bloqueo:
            self._valores.update(self._validar(cambios or {}))
            self._ruta.parent.mkdir(parents=True, exist_ok=True)
            temporal = self._ruta.with_suffix(".tmp")
            temporal.write_text(json.dumps(self._valores, ensure_ascii=False, indent=2), encoding="utf-8")
            temporal.replace(self._ruta)
        return self.como_dict()

    @staticmethod
    def _validar(cambios):
        """Se queda solo con las claves conocidas y valores razonables; ignora el resto."""
        limpio = {}
        for clave, valor in cambios.items():
            try:
                if clave == "proveedor" and valor in ("local", "claude"):
                    limpio[clave] = valor
                elif clave == "url_ollama" and isinstance(valor, str) and valor.startswith(("http://", "https://")):
                    limpio[clave] = valor.strip().rstrip("/")
                elif clave in ("modelo", "modelo_local") and isinstance(valor, str) and valor.strip():
                    limpio[clave] = valor.strip()[:100]
                elif clave == "esfuerzo_chat" and valor in ESFUERZOS:
                    limpio[clave] = valor
                elif clave == "nota" and isinstance(valor, str):
                    limpio[clave] = valor.strip()[:300]
                elif clave == "correo" and isinstance(valor, str) and len(valor) <= 200:
                    limpio[clave] = valor.strip()  # se valida al guardar la contraseña (correo.normalizar)
                elif clave in ("coach_auto", "voz", "voz_build", "win_auto", "perfil_cliente", "seleccion", "reporte",
                               "reporte_correo", "parche_opgg", "parche_tarea"):
                    limpio[clave] = bool(valor)
                elif clave == "intervalo":
                    limpio[clave] = min(600, max(30, int(valor)))
                elif clave == "meta_cs":
                    limpio[clave] = min(12.0, max(3.0, round(float(valor), 1)))
                elif clave == "voz_id" and (valor in VOCES_PIPER or valor == VOZ_WINDOWS):
                    limpio[clave] = valor
                elif clave == "voz_largo" and valor in LARGOS_VOZ:
                    limpio[clave] = valor
                elif clave == "voz_velocidad":
                    limpio[clave] = min(VELOCIDADES, key=lambda v: abs(v - float(valor)))
            except (TypeError, ValueError):
                continue
        return limpio


# ---------------------------------------------------------------------------
# API key
# ---------------------------------------------------------------------------

_cache_keys = {}  # usuario del keyring -> clave o "" una vez leída del Administrador de credenciales


def _key_guardada(usuario=USUARIO_KEYRING):
    if keyring is None:
        return None
    if usuario not in _cache_keys:
        try:
            _cache_keys[usuario] = keyring.get_password(SERVICIO_KEYRING, usuario) or ""
        except Exception as e:  # el backend de credenciales puede fallar por muchas razones
            log.warning("No pude leer %s del Administrador de credenciales: %s", usuario, e)
            return None
    return _cache_keys[usuario] or None


def _guardar_key(usuario, clave):
    if keyring is None:
        raise RuntimeError("keyring no está instalado")
    keyring.set_password(SERVICIO_KEYRING, usuario, clave)
    _cache_keys.pop(usuario, None)


def _borrar_key(usuario):
    if keyring is None:
        return
    try:
        keyring.delete_password(SERVICIO_KEYRING, usuario)
    except Exception:  # no había ninguna guardada
        pass
    _cache_keys.pop(usuario, None)


def api_key_actual():
    """Devuelve (clave, origen). origen: 'entorno', 'guardada' o None si no hay ninguna."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return None, "entorno"  # el SDK la toma del entorno por su cuenta
    clave = _key_guardada()
    return (clave, "guardada") if clave else (None, None)


def estado_api_key():
    _, origen = api_key_actual()
    return {"origen": origen, "puede_guardar": keyring is not None}


def guardar_api_key(clave):
    if keyring is None:
        raise RuntimeError("keyring no está instalado; usa la variable de entorno ANTHROPIC_API_KEY")
    _guardar_key(USUARIO_KEYRING, clave)


def borrar_api_key():
    _borrar_key(USUARIO_KEYRING)


# ---------------------------------------------------------------------------
# Contraseña de aplicación del correo
# ---------------------------------------------------------------------------

def clave_correo():
    return _key_guardada(USUARIO_CORREO)


def guardar_clave_correo(clave):
    if keyring is None:
        raise RuntimeError("keyring no está instalado: no hay dónde guardar la contraseña de forma segura")
    _guardar_key(USUARIO_CORREO, clave)


def borrar_clave_correo():
    _borrar_key(USUARIO_CORREO)
