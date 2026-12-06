"""Motor local (gratis): un modelo abierto corriendo en la PC del jugador con Ollama (ollama.com).

Mismas funciones y firmas que claude.py, así que el resto de la app no distingue entre los dos.
Usa la API HTTP de Ollama en http://127.0.0.1:11434 con la librería estándar (sin dependencias).
"""

import json
import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from .prompts import (ESQUEMA_ENFRENTAMIENTO, ESQUEMA_REPORTE, ESQUEMA_WIN, SYSTEM_CHAT, SYSTEM_ENFRENTAMIENTO,
                      SYSTEM_REPORTE, SYSTEM_WIN, ErrorIA, contenido_coach, contenido_win, parte_fija, system_coach,
                      validar_enfrentamiento, validar_reporte, validar_win)

log = logging.getLogger("lolcoach.ia")

URL_POR_DEFECTO = "http://127.0.0.1:11434"
MODELO_LOCAL_POR_DEFECTO = "qwen3.5:4b"
MODELOS_LOCALES = [
    {"id": "qwen3.5:4b", "nombre": "Qwen 3.5 4B · recomendado (unos 3,5 GB)"},
    {"id": "qwen3.5:9b", "nombre": "Qwen 3.5 9B · más listo y más pesado (unos 7 GB)"},
    {"id": "qwen3.5:2b", "nombre": "Qwen 3.5 2B · para PCs justas (unos 3 GB)"},
]
CONTEXTO = 8192        # tokens: el resumen de la partida más la conversación caben de sobra
MANTENER_CARGADO = "20m"  # que el modelo no se descargue de la memoria entre consejo y consejo
# Muestreo recomendado por Qwen sin modo de razonamiento, con menos temperatura: en un coach importa más
# no inventar que variar.
MUESTREO = {"top_p": 0.8, "top_k": 20}

# Un modelo pequeño olvida las instrucciones del sistema cuando el mensaje es largo (el resumen de la
# partida): repetirlas al final, justo antes de que responda, le ayuda mucho a respetarlas.
RECORDATORIO_COACH = ("Recuerda: responde solo con las siete líneas del formato (AHORA, OPCIONES, A, B, COMPRA, "
                      "OJO, VOZ), en español, sin markdown y sin una opción C. Usa los datos de CLAVES tal cual. "
                      "En la fase de líneas, habla solo de tu zona. Cada porqué, con una habilidad (su letra y su "
                      "nombre de HABILIDADES), un objeto o un número de CLAVES.")
RECORDATORIO_ARAM = ("Es ARAM: habla de la pelea de 5 contra 5 (pelear o esperar, a quién apuntar, dónde pararte); "
                     "nada de farmear, CS, línea, rival de línea, jungla, dragones, ganks ni volver a base.")
RECORDATORIO_CHAT = ("(Recuerda: en español, como máximo 120 palabras, con los datos del contexto y sin inventar "
                     "nada. Sin encabezados ni listas numeradas: si haces una lista, usa \"- \".)")
AYUDA_OLLAMA = ("No encuentro Ollama en tu PC. Instálalo gratis desde ollama.com/download "
                "(o ábrelo si ya lo tienes) y vuelve a intentar.")

# Preparar el próximo consejo. Qwen 3.5 es un modelo híbrido: Ollama (llama.cpp por dentro) no puede retomar un pedido
# desde cualquier punto, solo desde los que guarda al leer cada pedido (4 tokens antes del final y 1.024 antes). El
# consejo empieza con lo que casi no cambia (instrucciones, tu nota, tu perfil y las HABILIDADES: unos 1.600 tokens),
# pero esos puntos caían en la parte que cambia y cada consejo se leía entero (unos 3.300 tokens, de 7 a 8 s). Por
# eso, después de cada consejo se le manda a Ollama solo lo fijo, armado igual que él arma el chat de Qwen 3.5, sin
# pedir respuesta: queda un punto guardado al final de lo fijo y el consejo siguiente solo lee lo que cambia. Si lo
# fijo no cambió, Ollama retoma desde ese punto y preparar tarda una décima de segundo.
RENDERER_PREPARABLE = "qwen3.5"
PREPARAR_LENTO_SEG = 1.5   # con lo fijo igual, más que esto quiere decir que Ollama no retomó nada
PREPARAR_FALLOS = 3        # tantas veces así seguidas y se deja de preparar (Ollama arma el texto de otra forma)


def ayuda_modelo(modelo):
    return (f"Falta descargar el modelo {modelo}. En Ajustes pulsa «Descargar», "
            f"o en una terminal escribe: ollama pull {modelo}")


class ClienteOllama:
    def __init__(self, url=URL_POR_DEFECTO):
        self.url = url.rstrip("/")
        self._capacidades = {}
        # Sin proxies: es una conexión a la propia PC.
        self._abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        # La preparación del próximo consejo (ver RENDERER_PREPARABLE).
        self._preparando = threading.Lock()
        self._ultimo_fijo = None
        self._preparar_lento = 0

    def peticion(self, ruta, cuerpo=None, timeout=120.0, modelo=None):
        """Hace la petición y devuelve la respuesta abierta. Traduce los errores a ErrorIA."""
        datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
        req = urllib.request.Request(self.url + ruta, data=datos, method="GET" if cuerpo is None else "POST",
                                     headers={"Content-Type": "application/json"})
        try:
            return self._abridor.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            mensaje = _error_de(e)
            if e.code == 404 or "not found" in mensaje.lower():
                raise ErrorIA(ayuda_modelo(modelo) if modelo else f"Ollama: {mensaje}",
                              fatal=True, tipo="modelo") from e
            raise ErrorIA(f"Ollama respondió {e.code}: {mensaje}", tipo="servidor") from e
        except (TimeoutError, socket.timeout) as e:
            raise _error_lento() from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)):
                raise _error_lento() from e
            raise ErrorIA(AYUDA_OLLAMA, fatal=True, tipo="ollama") from e

    def json(self, ruta, cuerpo=None, timeout=120.0, modelo=None):
        with self.peticion(ruta, cuerpo, timeout, modelo) as r:
            try:
                return json.loads(r.read().decode("utf-8"))
            except (TimeoutError, socket.timeout) as e:
                raise _error_lento() from e

    def lineas(self, ruta, cuerpo, timeout=120.0, modelo=None):
        """Recorre una respuesta en streaming de Ollama (un JSON por línea)."""
        with self.peticion(ruta, cuerpo, timeout, modelo) as r:
            try:
                for linea in r:
                    if linea.strip():
                        evento = json.loads(linea.decode("utf-8"))
                        if evento.get("error"):
                            raise ErrorIA(f"Ollama: {evento['error']}")
                        yield evento
            except (TimeoutError, socket.timeout) as e:
                raise _error_lento() from e

    def modelos_instalados(self):
        datos = self.json("/api/tags", timeout=5.0)
        return [m.get("name") or m.get("model") for m in datos.get("models", [])]

    def _info(self, modelo):
        """{"piensa": bool, "renderer": str o None} del modelo, de /api/show; {} si no se pudo saber."""
        if modelo not in self._capacidades:
            try:
                datos = self.json("/api/show", {"model": modelo}, timeout=10.0, modelo=modelo)
                self._capacidades[modelo] = {"piensa": "thinking" in (datos.get("capabilities") or []),
                                             "renderer": datos.get("renderer")}
            except ErrorIA as e:
                if e.tipo == "ollama":
                    raise  # Ollama cerrado: no tiene sentido intentar la consulta
                return {}  # si no se puede saber, se vuelve a preguntar la próxima vez
        return self._capacidades[modelo]

    def piensa(self, modelo):
        """Si el modelo tiene modo de razonamiento (en ese caso viene encendido por defecto)."""
        return self._info(modelo).get("piensa", False)

    def renderer(self, modelo):
        """Cómo arma Ollama el chat de ese modelo ("qwen3.5" para la familia Qwen 3.5), o None."""
        return self._info(modelo).get("renderer")


def _error_de(e):
    try:
        return json.loads(e.read().decode("utf-8")).get("error") or str(e)
    except Exception:
        return str(e)


def _error_lento():
    return ErrorIA("El modelo local tardó demasiado en responder. Si la PC va justa, prueba un modelo más "
                   "pequeño en Ajustes o sube el intervalo de los consejos.", tipo="lento")


def instalado(instalados, modelo):
    return modelo in instalados or (":" not in modelo and f"{modelo}:latest" in instalados)


def _cuerpo(cliente, modelo, system, mensajes, stream, pensar=False, formato=None, **opciones):
    cuerpo = {
        "model": modelo,
        "messages": [{"role": "system", "content": system}] + mensajes,
        "stream": stream,
        "keep_alive": MANTENER_CARGADO,
        "options": {"num_ctx": CONTEXTO, **opciones},
    }
    if cliente.piensa(modelo):
        cuerpo["think"] = pensar  # hay que apagarlo explícitamente: si no, tarda mucho más
    if formato is not None:
        cuerpo["format"] = formato
    return cuerpo


def _uso(modelo, datos):
    return {"modelo": modelo, "tokens_entrada": datos.get("prompt_eval_count", 0),
            "tokens_salida": datos.get("eval_count", 0)}


_PIENSA = re.compile(r"<think>.*?</think>", re.S)


def _limpiar(texto):
    """Los modelos pequeños a veces añaden markdown o su razonamiento aunque se les pida texto plano."""
    texto = _PIENSA.sub("", texto).replace("**", "").replace("```", "")
    return "\n".join(re.sub(r"^\s*#+\s*", "", l) for l in texto.splitlines()).strip()


def comprobar_acceso(cliente, modelo):
    """Comprueba que Ollama esté abierto y el modelo descargado. Lanza ErrorIA si no."""
    if not instalado(cliente.modelos_instalados(), modelo):
        raise ErrorIA(ayuda_modelo(modelo), fatal=True, tipo="modelo")


def _con_recordatorio(mensajes, recordatorio):
    """Copia de la conversación con el recordatorio al final del último mensaje (sin tocar el historial)."""
    if not mensajes or mensajes[-1].get("role") != "user":
        return list(mensajes)
    ultimo = dict(mensajes[-1], content=f"{mensajes[-1]['content']}\n\n{recordatorio}")
    return list(mensajes[:-1]) + [ultimo]


def consultar_coach(cliente, modelo, esfuerzo, resumen, motivo, nota, consejo_anterior, perfil=None, aram=False):
    # El consejo anterior no se le pasa: un modelo pequeño lo copia. Con el consejo entero copiaba frases, y con
    # solo su prioridad (AHORA) la repetía igual en la mitad de las respuestas, incluso "Reaparecer..." estando
    # vivo (6 consejos seguidos en una partida real). Sin él, 0 copias de 8. La voz ya no relee una prioridad
    # repetida (frase_hablada).
    recordatorio = RECORDATORIO_COACH + (" " + RECORDATORIO_ARAM if aram else "")
    contenido = contenido_coach(resumen, motivo, nota, None, perfil) + "\n\n" + recordatorio
    cuerpo = _cuerpo(cliente, modelo, system_coach(aram), [{"role": "user", "content": contenido}],
                     stream=False, temperature=0.3, num_predict=500, **MUESTREO)
    datos = cliente.json("/api/chat", cuerpo, timeout=120.0, modelo=modelo)
    texto = _limpiar(datos.get("message", {}).get("content", ""))
    if not texto:
        raise ErrorIA("El modelo local devolvió una respuesta vacía.")
    preparar_coach(cliente, modelo, system_coach(aram), contenido)
    return texto, _uso(modelo, datos)


def preparar_coach(cliente, modelo, system, contenido):
    """Deja a Ollama listo para el próximo consejo, en un hilo aparte (ver RENDERER_PREPARABLE). No hace nada con
    otros modelos, si ya se está preparando o si dejó de servir."""
    fijo = parte_fija(contenido)
    if (not fijo or cliente._preparar_lento >= PREPARAR_FALLOS or cliente.renderer(modelo) != RENDERER_PREPARABLE
            or not cliente._preparando.acquire(blocking=False)):
        return
    threading.Thread(target=_preparar, args=(cliente, modelo, system, fijo), daemon=True, name="preparar").start()


def _preparar(cliente, modelo, system, fijo):
    try:
        # Igual que arma Ollama el chat de Qwen 3.5 (comprobado token a token), pero cortado donde empieza lo que
        # cambia: sin el fin del mensaje ni el comienzo de la respuesta.
        prompt = f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{fijo}"
        datos = cliente.json("/api/generate", {"model": modelo, "prompt": prompt, "raw": True, "stream": False,
                                               "keep_alive": MANTENER_CARGADO,
                                               "options": {"num_ctx": CONTEXTO, "num_predict": 1}},
                             timeout=120.0, modelo=modelo)
        leer = (datos.get("prompt_eval_duration") or 0) / 1e9  # sin la espera en la cola de Ollama
        igual = cliente._ultimo_fijo == (modelo, system, fijo)
        cliente._ultimo_fijo = (modelo, system, fijo)
        if not igual:
            log.info("Consejos: preparé lo que no cambia para los próximos (%s tokens) en %.1f s",
                     datos.get("prompt_eval_count", "?"), leer)
        elif leer <= PREPARAR_LENTO_SEG:
            cliente._preparar_lento = 0
        else:
            cliente._preparar_lento += 1
            if cliente._preparar_lento >= PREPARAR_FALLOS:
                log.warning("Consejos: Ollama no retoma lo preparado (%.1f s cada vez); dejo de prepararlo", leer)
    except ErrorIA as e:
        log.warning("Consejos: no pude preparar el próximo: %s", e)
    except Exception:
        log.exception("Consejos: error al preparar el próximo")
    finally:
        cliente._preparando.release()


def chatear(cliente, modelo, esfuerzo, mensajes, al_texto):
    pensar = esfuerzo in ("high", "xhigh", "max")
    cuerpo = _cuerpo(cliente, modelo, SYSTEM_CHAT, _con_recordatorio(mensajes, RECORDATORIO_CHAT), stream=True,
                     pensar=pensar, temperature=0.5, num_predict=4000 if pensar else 1200, **MUESTREO)
    partes, final = [], {}
    for evento in cliente.lineas("/api/chat", cuerpo, timeout=120.0, modelo=modelo):
        fragmento = evento.get("message", {}).get("content", "")
        if fragmento:
            partes.append(fragmento)
            al_texto(fragmento)
        if evento.get("done"):
            final = evento
    texto = _PIENSA.sub("", "".join(partes)).strip()
    if not texto:
        raise ErrorIA("El modelo local devolvió una respuesta vacía.")
    return texto, _uso(modelo, final)


def win_conditions(cliente, modelo, esfuerzo, texto_composiciones, nota):
    contenido = contenido_win(texto_composiciones, nota) + (
        "\n\nResponde solo con el JSON pedido, en español. Recuerda: como_ganamos habla del equipo del jugador "
        "(\"Su equipo\") y como_ganan_ellos y amenazas, del equipo enemigo.")
    cuerpo = _cuerpo(cliente, modelo, SYSTEM_WIN, [{"role": "user", "content": contenido}], stream=False,
                     formato=ESQUEMA_WIN, temperature=0.3, num_predict=1800, **MUESTREO)
    datos = cliente.json("/api/chat", cuerpo, timeout=180.0, modelo=modelo)
    if datos.get("done_reason") == "length":
        raise ErrorIA("El análisis quedó cortado; prueba de nuevo.")
    try:
        win = json.loads(_PIENSA.sub("", datos.get("message", {}).get("content", "")))
    except ValueError as e:
        raise ErrorIA("El análisis no llegó en el formato esperado; prueba de nuevo.") from e
    return validar_win(win), _uso(modelo, datos)


def enfrentamiento(cliente, modelo, esfuerzo, hechos):
    """Consejos para tu línea en la selección de campeones (dict validado). Devuelve (dict, uso)."""
    contenido = hechos + (
        "\n\nResponde solo con el JSON pedido, en español. Usa los HECHOS tal cual: no cambies quién pega desde más "
        "lejos ni la clase de cada campeón.")
    cuerpo = _cuerpo(cliente, modelo, SYSTEM_ENFRENTAMIENTO, [{"role": "user", "content": contenido}], stream=False,
                     formato=ESQUEMA_ENFRENTAMIENTO, temperature=0.3, num_predict=1000, **MUESTREO)
    datos = cliente.json("/api/chat", cuerpo, timeout=150.0, modelo=modelo)
    if datos.get("done_reason") == "length":
        raise ErrorIA("Los consejos quedaron cortados; prueba de nuevo.")
    try:
        consejo = json.loads(_PIENSA.sub("", datos.get("message", {}).get("content", "")))
    except ValueError as e:
        raise ErrorIA("Los consejos no llegaron en el formato esperado; prueba de nuevo.") from e
    return validar_enfrentamiento(consejo), _uso(modelo, datos)


def reporte(cliente, modelo, esfuerzo, hechos):
    """Análisis de la partida terminada (dict validado contra ESQUEMA_REPORTE). Devuelve (dict, uso)."""
    contenido = hechos + (
        "\n\nResponde solo con el JSON pedido, en español. Cada punto debe citar un dato de los HECHOS; no "
        "inventes minutos, números ni campeones que no aparezcan arriba.")
    pensar = esfuerzo in ("high", "xhigh", "max")
    cuerpo = _cuerpo(cliente, modelo, SYSTEM_REPORTE, [{"role": "user", "content": contenido}], stream=False,
                     pensar=pensar, formato=ESQUEMA_REPORTE, temperature=0.4,
                     num_predict=6000 if pensar else 3000, **MUESTREO)
    datos = cliente.json("/api/chat", cuerpo, timeout=420.0, modelo=modelo)
    if datos.get("done_reason") == "length":
        raise ErrorIA("El análisis de la partida quedó cortado.")
    try:
        analisis = json.loads(_PIENSA.sub("", datos.get("message", {}).get("content", "")))
    except ValueError as e:
        raise ErrorIA("El análisis de la partida no llegó en el formato esperado.") from e
    return validar_reporte(analisis), _uso(modelo, datos)


def descargar(cliente, modelo, al_progreso):
    """Descarga un modelo con Ollama, avisando el progreso con al_progreso(estado, completado, total)."""
    for evento in cliente.lineas("/api/pull", {"model": modelo, "stream": True}, timeout=120.0):
        al_progreso(evento.get("status", ""), evento.get("completed") or 0, evento.get("total") or 0)
