"""Motor Claude (API de Anthropic, de pago): consejo automático, chat en streaming y win conditions
con salida estructurada. Los prompts y el esquema están en prompts.py.
"""

import json

from .prompts import (ESQUEMA_ENFRENTAMIENTO, ESQUEMA_REPORTE, ESQUEMA_WIN, SYSTEM_CHAT, SYSTEM_ENFRENTAMIENTO,
                      SYSTEM_REPORTE, SYSTEM_WIN, ErrorIA, contenido_coach, contenido_win, system_coach,
                      validar_enfrentamiento, validar_reporte, validar_win)

try:
    import anthropic
except ImportError:
    anthropic = None

MODELOS = [
    {"id": "claude-opus-5-5", "nombre": "Claude Opus 5.5 (recomendado)"},
    {"id": "claude-sonnet-5-5", "nombre": "Claude Sonnet 5.5 (más barato)"},
    {"id": "claude-haiku-5-5", "nombre": "Claude Haiku 5.5 (el más barato)"},
]
MODELO_POR_DEFECTO = "claude-opus-5-5"
ESFUERZOS = ("low", "medium", "high", "xhigh", "max")
# Si el modelo declina una consulta, la API la reintenta con su modelo alternativo.
BETA_FALLBACK = "server-side-fallback-2026-07-01"

AYUDA_CREDENCIALES = (
    "Configura tu API key de Anthropic (se crea en platform.claude.com) en Ajustes, "
    "o en la variable de entorno ANTHROPIC_API_KEY."
)


def sdk_disponible():
    return anthropic is not None


def crear_cliente(api_key=None):
    """Sin api_key, el SDK la toma de ANTHROPIC_API_KEY (u otras credenciales del entorno)."""
    if anthropic is None:
        raise ErrorIA("Falta el SDK de Anthropic: instala las dependencias con pip install -r requirements.txt",
                      fatal=True)
    # Un consejo que llega tarde ya no sirve: timeout corto y un solo reintento.
    return anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=1)


def _mensaje_api(e):
    """El texto legible de un error de la API, sin el JSON alrededor."""
    cuerpo = e.body if isinstance(getattr(e, "body", None), dict) else {}
    error = cuerpo.get("error") if isinstance(cuerpo.get("error"), dict) else {}
    return error.get("message") or getattr(e, "message", str(e))


def _traducir(e, modelo):
    """Convierte una excepción del SDK en un ErrorIA con un mensaje para el jugador."""
    if isinstance(e, TypeError):  # el SDK no encontró ninguna credencial
        return ErrorIA("No encontré tu API key de Anthropic. " + AYUDA_CREDENCIALES,
                       fatal=True, tipo="credenciales")
    if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return ErrorIA(f"La API rechazó tu API key ({e.status_code}). " + AYUDA_CREDENCIALES,
                       fatal=True, tipo="credenciales")
    if isinstance(e, anthropic.NotFoundError):
        return ErrorIA(f"El modelo '{modelo}' no existe o tu cuenta no tiene acceso a él.",
                       fatal=True, tipo="modelo")
    if isinstance(e, anthropic.BadRequestError):
        # Por ejemplo, saldo insuficiente o un parámetro que el modelo no acepta: no se arregla solo.
        mensaje = _mensaje_api(e)
        if "credit balance" in mensaje.lower():
            return ErrorIA("Se acabó el saldo de tu cuenta de la API de Anthropic. Cárgalo en "
                           "platform.claude.com/settings/billing (es aparte de la suscripción de claude.ai), "
                           "o cambia a la IA local (gratis) en Ajustes.",
                           fatal=True, tipo="saldo")
        return ErrorIA(f"La API rechazó la petición: {mensaje}", fatal=True, tipo="peticion")
    if isinstance(e, anthropic.RateLimitError):
        return ErrorIA("Límite de uso de la API alcanzado; prueba de nuevo en un momento.", tipo="limite")
    if isinstance(e, anthropic.APIStatusError):
        return ErrorIA(f"La API respondió {e.status_code}: {_mensaje_api(e)}", tipo="servidor")
    if isinstance(e, anthropic.APIConnectionError):  # incluye el timeout
        return ErrorIA("No pude conectar con la API de Anthropic. Revisa tu conexión a internet.", tipo="red")
    return ErrorIA(f"Error inesperado de la API: {e}")


def _errores_sdk():
    return (TypeError, anthropic.AnthropicError) if anthropic else (TypeError,)


def _parametros(modelo, esfuerzo, **extra_output):
    return {
        "model": modelo,
        "max_tokens": 16000,  # las respuestas son cortas; esto deja sitio al razonamiento
        "output_config": {"effort": esfuerzo, **extra_output},
        "betas": [BETA_FALLBACK],
        "fallbacks": "default",
    }


def _texto(resp):
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def _uso(resp):
    return {"modelo": resp.model, "tokens_entrada": resp.usage.input_tokens,
            "tokens_salida": resp.usage.output_tokens}


def comprobar_acceso(cliente, modelo):
    """Valida la API key y el modelo. No consume tokens. Lanza ErrorIA si algo falla."""
    try:
        cliente.models.retrieve(modelo)
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e


def consultar_coach(cliente, modelo, esfuerzo, resumen, motivo, nota, consejo_anterior, perfil=None, aram=False):
    """Consejo automático con el formato AHORA/OPCIONES/COMPRA/OJO/VOZ. Devuelve (texto, uso)."""
    try:
        resp = cliente.beta.messages.create(
            system=system_coach(aram),
            messages=[{"role": "user", "content": contenido_coach(resumen, motivo, nota, consejo_anterior, perfil)}],
            **_parametros(modelo, esfuerzo),
        )
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e
    if resp.stop_reason == "refusal":
        raise ErrorIA("Claude declinó responder esta consulta.")
    texto = _texto(resp)
    if not texto:
        raise ErrorIA(f"La respuesta llegó vacía (stop_reason={resp.stop_reason}).")
    return texto, _uso(resp)


def chatear(cliente, modelo, esfuerzo, mensajes, al_texto):
    """Respuesta de chat en streaming: llama a al_texto(fragmento) a medida que llega. Devuelve (texto, uso)."""
    try:
        with cliente.beta.messages.stream(system=SYSTEM_CHAT, messages=mensajes,
                                          **_parametros(modelo, esfuerzo)) as stream:
            for fragmento in stream.text_stream:
                al_texto(fragmento)
            final = stream.get_final_message()
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e
    if final.stop_reason == "refusal":
        raise ErrorIA("Claude declinó responder este mensaje.")
    texto = _texto(final)
    if not texto:
        raise ErrorIA(f"La respuesta llegó vacía (stop_reason={final.stop_reason}).")
    return texto, _uso(final)


def win_conditions(cliente, modelo, esfuerzo, texto_composiciones, nota):
    """Win conditions de ambos equipos como dict validado contra ESQUEMA_WIN. Devuelve (dict, uso)."""
    try:
        resp = cliente.beta.messages.create(
            system=SYSTEM_WIN,
            messages=[{"role": "user", "content": contenido_win(texto_composiciones, nota)}],
            **_parametros(modelo, esfuerzo, format={"type": "json_schema", "schema": ESQUEMA_WIN}),
        )
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e
    if resp.stop_reason == "refusal":
        raise ErrorIA("Claude declinó analizar esta partida.")
    if resp.stop_reason == "max_tokens":
        raise ErrorIA("El análisis quedó cortado; prueba de nuevo.")
    try:
        datos = json.loads(_texto(resp))
    except ValueError as e:
        raise ErrorIA("El análisis no llegó en el formato esperado; prueba de nuevo.") from e
    return validar_win(datos), _uso(resp)


def enfrentamiento(cliente, modelo, esfuerzo, hechos):
    """Consejos para tu línea en la selección de campeones, validados contra ESQUEMA_ENFRENTAMIENTO. Devuelve (dict, uso)."""
    try:
        resp = cliente.beta.messages.create(
            system=SYSTEM_ENFRENTAMIENTO,
            messages=[{"role": "user", "content": hechos}],
            **_parametros(modelo, esfuerzo, format={"type": "json_schema", "schema": ESQUEMA_ENFRENTAMIENTO}),
        )
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e
    if resp.stop_reason == "refusal":
        raise ErrorIA("Claude declinó responder esta consulta.")
    if resp.stop_reason == "max_tokens":
        raise ErrorIA("Los consejos quedaron cortados; prueba de nuevo.")
    try:
        datos = json.loads(_texto(resp))
    except ValueError as e:
        raise ErrorIA("Los consejos no llegaron en el formato esperado; prueba de nuevo.") from e
    return validar_enfrentamiento(datos), _uso(resp)


def reporte(cliente, modelo, esfuerzo, hechos):
    """Análisis de la partida terminada como dict validado contra ESQUEMA_REPORTE. Devuelve (dict, uso)."""
    try:
        with cliente.beta.messages.stream(
            system=SYSTEM_REPORTE,
            messages=[{"role": "user", "content": hechos}],
            **_parametros(modelo, esfuerzo, format={"type": "json_schema", "schema": ESQUEMA_REPORTE}),
        ) as stream:  # en streaming: un análisis largo no debe chocar con el tiempo máximo de una petición
            resp = stream.get_final_message()
    except _errores_sdk() as e:
        raise _traducir(e, modelo) from e
    if resp.stop_reason == "refusal":
        raise ErrorIA("Claude declinó analizar esta partida.")
    if resp.stop_reason == "max_tokens":
        raise ErrorIA("El análisis de la partida quedó cortado.")
    try:
        datos = json.loads(_texto(resp))
    except ValueError as e:
        raise ErrorIA("El análisis de la partida no llegó en el formato esperado.") from e
    return validar_reporte(datos), _uso(resp)
