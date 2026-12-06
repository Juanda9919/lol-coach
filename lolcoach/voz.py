"""Lectura en voz alta: la voz de Windows o una voz neural de Piper.

Piper (github.com/OHF-Voice/piper1-gpl) es gratis y genera la voz en tu procesador, sin internet ni
tarjeta de video, así que no compite con el juego ni con Ollama. Cada voz se descarga una sola vez
(60 a 115 MB) del repositorio oficial de voces de Piper en Hugging Face y queda en datos/voces/.
Si una voz de Piper falla, se usa la de Windows para no perder el consejo.
"""

import io
import json
import logging
import os
import queue
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave

from . import CARPETA_DATOS
from .pronunciacion import adaptar

CARPETA_VOCES = CARPETA_DATOS / "voces"
URL_VOCES = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
VOZ_WINDOWS = "windows"
HILOS_PIPER = 2  # núcleos del procesador para generar la voz: deja el resto para el juego
FRASE_PRUEBA = "Vas por delante en oro: empuja la línea de arriba y vuelve a la base para comprar."
# id -> nombre visible, modelo de Piper, hablante (en las voces con varios) y tamaño aproximado.
VOCES_PIPER = {
    "es_MX-claude-high": {"nombre": "Claude · México, mujer", "modelo": "es_MX-claude-high", "hablante": None, "mb": 63},
    "es_MX-ald-medium": {"nombre": "Ald · México, hombre", "modelo": "es_MX-ald-medium", "hablante": None, "mb": 63},
    "es_AR-daniela-high": {"nombre": "Daniela · Argentina", "modelo": "es_AR-daniela-high", "hablante": None, "mb": 114},
    "es_ES-davefx-medium": {"nombre": "Dave · España", "modelo": "es_ES-davefx-medium", "hablante": None, "mb": 63},
    "es_ES-sharvard-medium-M": {"nombre": "Sharvard · España, hombre", "modelo": "es_ES-sharvard-medium", "hablante": 0, "mb": 77},
    "es_ES-sharvard-medium-F": {"nombre": "Sharvard · España, mujer", "modelo": "es_ES-sharvard-medium", "hablante": 1, "mb": 77},
}
VELOCIDADES = (1.0, 1.15, 1.3)
# Silencio que se suma al leer con Piper (en segundos, a velocidad normal). Piper deja apenas 0,1-0,2 s entre una
# oración y la siguiente, y las partes del consejo (prioridad, opciones, compra, riesgo) se oían pegadas. Las partes
# llegan en líneas separadas (ver prompts.frase_hablada).
PAUSA_ORACION = 0.25
PAUSA_PARTE = 0.6
log = logging.getLogger(__name__)


class ErrorVoz(Exception):
    pass


# ---------------------------------------------------------------------------
# Voces de Piper: descarga y carga
# ---------------------------------------------------------------------------

def _archivos(voz):
    modelo = VOCES_PIPER[voz]["modelo"]
    return CARPETA_VOCES / f"{modelo}.onnx", CARPETA_VOCES / f"{modelo}.onnx.json"


def voz_instalada(voz):
    return voz in VOCES_PIPER and all(a.exists() and a.stat().st_size > 0 for a in _archivos(voz))


def estado_voces():
    """Las voces para elegir en Ajustes, con si ya están descargadas."""
    return [{"id": VOZ_WINDOWS, "nombre": "Voz de Windows", "instalada": True, "mb": 0}] + [
        {"id": k, "nombre": v["nombre"], "instalada": voz_instalada(k), "mb": v["mb"]} for k, v in VOCES_PIPER.items()]


def descargar_voz(voz, progreso=None):
    """Descarga el modelo de una voz de Piper. progreso(completado, total) en bytes. Lanza ErrorVoz."""
    if voz not in VOCES_PIPER:
        raise ErrorVoz("Esa voz no existe.")
    modelo = VOCES_PIPER[voz]["modelo"]
    codigo, nombre, calidad = modelo.split("-")
    base = f"{URL_VOCES}{codigo.split('_')[0]}/{codigo}/{nombre}/{calidad}/{modelo}"
    CARPETA_VOCES.mkdir(parents=True, exist_ok=True)
    onnx, config = _archivos(voz)
    for destino, extension in ((config, ".onnx.json"), (onnx, ".onnx")):
        if destino.exists() and destino.stat().st_size > 0:
            continue
        temporal = destino.with_name(destino.name + ".parcial")
        req = urllib.request.Request(f"{base}{extension}?download=true", headers={"User-Agent": "lol-coach"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r, open(temporal, "wb") as f:
                total, hecho = int(r.headers.get("Content-Length") or 0), 0
                while bloque := r.read(256 * 1024):
                    f.write(bloque)
                    hecho += len(bloque)
                    if progreso and extension == ".onnx":
                        progreso(hecho, total)
            temporal.replace(destino)
        except urllib.error.HTTPError as e:
            temporal.unlink(missing_ok=True)
            raise ErrorVoz(f"El servidor de voces de Piper respondió con un error ({e.code}). "
                           "Prueba más tarde o elige otra voz.") from e
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            temporal.unlink(missing_ok=True)
            raise ErrorVoz(f"No pude descargar la voz ({e}). Revisa tu conexión a internet.") from e


_bloqueo_carga = threading.Lock()
_cargada = (None, None)  # (modelo, PiperVoice): una sola voz en memoria


def _cargar(modelo):
    global _cargada
    with _bloqueo_carga:
        if _cargada[0] == modelo:
            return _cargada[1]
        import onnxruntime  # se importan aquí: cargan bastante y solo hacen falta con Piper
        from piper import PiperConfig, PiperVoice

        inicio = time.monotonic()
        opciones = onnxruntime.SessionOptions()
        opciones.intra_op_num_threads = HILOS_PIPER
        opciones.inter_op_num_threads = 1
        config = json.loads((CARPETA_VOCES / f"{modelo}.onnx.json").read_text(encoding="utf-8"))
        sesion = onnxruntime.InferenceSession(str(CARPETA_VOCES / f"{modelo}.onnx"), sess_options=opciones,
                                              providers=["CPUExecutionProvider"])
        voz = PiperVoice(session=sesion, config=PiperConfig.from_dict(config), download_dir=CARPETA_VOCES)
        _cargada = (modelo, voz)
        log.info("Voz: %s cargada en memoria en %.1f s", modelo, time.monotonic() - inicio)
        return voz


def precargar(voz):
    """Carga la voz de Piper en memoria (tarda 1 a 3 s la primera vez) para que el primer consejo no espere."""
    if voz_instalada(voz):
        try:
            sintetizar("Listo.", voz)
        except Exception:
            log.exception("No pude precargar la voz %s", voz)


def oraciones(frase, voz, velocidad=1.0):
    """Genera la frase con una voz de Piper ya descargada, oración por oración: WAV (bytes) de cada una.
    Así la lectura empieza sin esperar al texto entero y se puede cortar entre dos oraciones.
    Cada oración empieza con su pausa: corta si sigue en la misma parte, más larga si empieza otra línea."""
    from piper import SynthesisConfig

    info = VOCES_PIPER[voz]
    piper = _cargar(info["modelo"])
    ajustes = SynthesisConfig(speaker_id=info["hablante"], length_scale=piper.config.length_scale / velocidad)
    pausa = 0.0  # la primera no espera
    for parte in adaptar(frase).splitlines():  # los nombres de los campeones, como suenan en inglés
        if not parte.strip():
            continue
        for trozo in piper.synthesize(parte, syn_config=ajustes):
            yield _wav(trozo, pausa / velocidad)
            pausa = PAUSA_ORACION
        pausa = PAUSA_PARTE


def _wav(trozo, silencio=0.0):
    """Un trozo de audio de Piper como WAV (bytes), con `silencio` segundos callado al principio."""
    salida = io.BytesIO()
    with wave.open(salida, "wb") as wav:
        wav.setframerate(trozo.sample_rate)
        wav.setsampwidth(trozo.sample_width)
        wav.setnchannels(trozo.sample_channels)
        if silencio > 0:
            wav.writeframes(bytes(int(trozo.sample_rate * silencio) * trozo.sample_width * trozo.sample_channels))
        wav.writeframes(trozo.audio_int16_bytes)
    return salida.getvalue()


def sintetizar(frase, voz, velocidad=1.0):
    """El WAV (bytes) de la frase entera con una voz de Piper ya descargada."""
    trozos = list(oraciones(frase, voz, velocidad))
    salida = io.BytesIO()
    with wave.open(salida, "wb") as wav:
        with wave.open(io.BytesIO(trozos[0])) as primero:
            wav.setparams(primero.getparams())
        for trozo in trozos:
            with wave.open(io.BytesIO(trozo)) as w:
                wav.writeframes(w.readframes(w.getnframes()))
    return salida.getvalue()


def duracion(wav):
    """Segundos que dura un WAV (bytes)."""
    with wave.open(io.BytesIO(wav)) as w:
        return w.getnframes() / w.getframerate()


# ---------------------------------------------------------------------------
# Hablar: un solo hilo lee de una en una, y un consejo nuevo corta al anterior entre dos oraciones
# ---------------------------------------------------------------------------

_cola = queue.Queue()
_hilo = None
_bloqueo_hilo = threading.Lock()


def hablar(frase, voz=VOZ_WINDOWS, velocidad=1.0, cortar=True):
    """Lee la frase sin bloquear el programa. No hace nada fuera de Windows o sin frase.
    Si llega otra mientras lee, la actual termina la oración en curso y se pasa a la nueva:
    nunca se pisan dos voces y un consejo viejo no hace esperar al nuevo.

    cortar=False (los avisos cortos de la build): espera su turno sin cortar lo que se está leyendo ni lo que
    esté en espera; un consejo que llegue después sí la corta a ella."""
    if os.name != "nt" or not frase:
        return
    log.info("Voz: leyendo con %s a velocidad %s%s:\n%s", voz, velocidad, "" if cortar else " (aviso, sin cortar)",
             frase)
    _encolar(frase, voz, velocidad, None, cortar)


def probar(voz, velocidad=1.0, frase=FRASE_PRUEBA):
    """Lee una frase de prueba. Devuelve {"generacion": s, "duracion": s} (None con la voz de
    Windows, que no se mide) o lanza ErrorVoz; la reproducción sigue en segundo plano."""
    if voz not in VOCES_PIPER:
        _encolar(frase, VOZ_WINDOWS, velocidad, None)
        return {"generacion": None, "duracion": None}
    if not voz_instalada(voz):
        raise ErrorVoz("Esa voz todavía no está descargada.")
    inicio = time.monotonic()
    try:
        trozos = list(oraciones(frase, voz, velocidad))
    except Exception as e:
        log.exception("Piper no pudo generar la voz %s", voz)
        raise ErrorVoz(f"Piper no pudo generar la voz: {e}") from e
    generacion = time.monotonic() - inicio
    _encolar(frase, voz, velocidad, trozos)
    return {"generacion": generacion, "duracion": sum(map(duracion, trozos))}


def esperar_lecturas(maximo=120):
    """Espera a que termine lo que queda por leer (para la versión de consola, que se cierra enseguida)."""
    fin = time.monotonic() + maximo
    while _cola.unfinished_tasks and time.monotonic() < fin:
        time.sleep(0.1)


def _encolar(frase, voz, velocidad, trozos, cortar=True):
    global _hilo
    with _bloqueo_hilo:
        if _hilo is None or not _hilo.is_alive():
            _hilo = threading.Thread(target=_trabajar, daemon=True, name="voz")
            _hilo.start()
    _cola.put((frase, voz, velocidad, trozos, cortar))


def _hay_otra():
    """Si en la cola hay algo que corta la lectura actual: un consejo (los avisos de la build no cortan)."""
    with _cola.mutex:
        return any(t[4] for t in _cola.queue)


def _trabajar():
    while True:
        tareas = [_cola.get()]
        while True:
            try:
                tareas.append(_cola.get_nowait())
            except queue.Empty:
                break
        # Si se juntaron varias: de los consejos, solo el último (uno viejo ya no sirve); los avisos, todos.
        ultimo = max((k for k, t in enumerate(tareas) if t[4]), default=None)
        leer = [t for k, t in enumerate(tareas) if not t[4] or k == ultimo]
        try:
            for k, tarea in enumerate(leer):
                if k and _hay_otra():
                    break  # llegó un consejo nuevo mientras tanto: pasa adelante
                try:
                    _leer(*tarea[:4])
                except Exception:
                    log.exception("No pude leer la frase en voz alta")
        finally:
            for _ in tareas:
                _cola.task_done()


def _leer(frase, voz, velocidad, trozos):
    import winsound

    if trozos is not None or voz_instalada(voz):
        leidas = 0
        try:
            for wav in trozos if trozos is not None else oraciones(frase, voz, velocidad):
                if _hay_otra():
                    log.info("Voz: lectura cortada tras %s oraciones porque llegó un consejo nuevo", leidas)
                    return  # llegó un consejo nuevo: se corta aquí, entre dos oraciones
                winsound.PlaySound(wav, winsound.SND_MEMORY)
                leidas += 1
            return
        except Exception:
            log.exception("Piper no pudo leer la frase")
            if leidas:
                return  # ya se oyó una parte: mejor callar que repetirla entera con otra voz
    # La voz de Windows, una de Piper que todavía no se descargó o una que falló.
    if voz != VOZ_WINDOWS:
        log.info("Voz: uso la de Windows porque %s no está disponible", voz)
    _hablar_windows(frase, velocidad)


def _hablar_windows(frase, velocidad=1.0):
    """Lee la frase con la voz de Windows y espera a que termine; la corta si llega otra.
    Esta voz ya hace una pausa larga (0,9 s) en cada punto, así que no se le suma otra entre las partes."""
    comando = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = [int]$env:LOLCOACH_RAPIDEZ; "
        "$s.Speak($env:LOLCOACH_FRASE)"
    )
    frase = " ".join(adaptar(frase).split())  # los nombres de los campeones, como suenan en inglés
    rapidez = max(-10, min(10, round((velocidad - 1) * 13)))  # 1,15 -> 2; 1,3 -> 4
    try:
        proceso = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", comando],
            env=dict(os.environ, LOLCOACH_FRASE=frase, LOLCOACH_RAPIDEZ=str(rapidez)),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return
    fin = time.monotonic() + 120
    while proceso.poll() is None:
        if _hay_otra() or time.monotonic() > fin:
            proceso.kill()
            return
        time.sleep(0.1)


