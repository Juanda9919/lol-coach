"""Chat con el coach: cada mensaje va con el contexto de la partida y la respuesta llega en streaming."""

import logging
import threading
import time
import uuid

from .actividad import texto as para_log
from .analisis import resumir
from .prompts import ErrorIA
from .registro import RegistroPartida

MAX_MENSAJES_HISTORIAL = 16  # los últimos 8 intercambios
INTERVALO_FRAGMENTOS = 0.06  # agrupa los fragmentos del streaming para no saturar la interfaz
log = logging.getLogger(__name__)


class Chat:
    def __init__(self, motor, ajustes, obtener_ia, emitir, obtener_perfil=None, obtener_seleccion=None):
        self._motor = motor
        self._ajustes = ajustes
        self._obtener_ia = obtener_ia
        self._emitir = emitir
        # obtener_perfil(yo, completo): tu perfil de Riot en texto para la IA, o None
        self._obtener_perfil = obtener_perfil or (lambda yo=None, completo=False: None)
        # obtener_seleccion(): {"texto", "yo"} de la selección de campeones en curso, o None
        self._obtener_seleccion = obtener_seleccion or (lambda: None)
        self._historial = []
        self._ocupado = threading.Lock()
        self._registro_sesion = None

    def reiniciar(self):
        """Empieza una conversación nueva (al empezar otra partida o al limpiar el chat)."""
        if self._historial:
            log.info("Conversación nueva (se olvidan los %s mensajes anteriores)", len(self._historial))
        self._historial = []

    def enviar(self, texto):
        texto = (texto or "").strip()[:2000]
        if not texto:
            return {"ok": False, "error": "Escribe un mensaje."}
        if not self._ocupado.acquire(blocking=False):
            return {"ok": False, "error": "Espera a que termine la respuesta anterior."}
        try:
            return self._enviar(texto)
        finally:
            self._ocupado.release()

    def _enviar(self, texto):
        ia = self._obtener_ia()
        if ia is None:
            log.warning("Chat sin IA: falta la API key de Claude")
            return {"ok": False, "error": "Para chatear con Claude necesito tu API key de Anthropic. Configúrala "
                                          "en Ajustes (el engranaje de arriba), o cambia a la IA local (gratis)."}
        mid = uuid.uuid4().hex[:12]
        log.info("Pregunta del jugador (con %s mensajes de memoria, situación: %s):\n%s",
                 len(self._historial[-MAX_MENSAJES_HISTORIAL:]), self._motor.estado, para_log(texto))
        contenido = self._contexto() + "\n\nMensaje del jugador:\n" + texto
        mensajes = self._historial[-MAX_MENSAJES_HISTORIAL:] + [{"role": "user", "content": contenido}]

        pendiente, ultimo_envio = [], [0.0]

        def al_texto(fragmento):
            pendiente.append(fragmento)
            ahora = time.monotonic()
            if ahora - ultimo_envio[0] >= INTERVALO_FRAGMENTOS:
                self._emitir("chat_delta", {"id": mid, "texto": "".join(pendiente)})
                pendiente.clear()
                ultimo_envio[0] = ahora

        self._emitir("chat_inicio", {"id": mid})
        try:
            respuesta, uso = ia.chat(self._ajustes["esfuerzo_chat"], mensajes, al_texto)
        except ErrorIA as e:
            self._emitir("chat_fin", {"id": mid, "error": str(e)})
            return {"ok": False, "error": str(e), "mostrado": True}

        self._emitir("chat_fin", {"id": mid, "texto": respuesta})
        # En el historial va el mensaje sin el contexto: el contexto actual se manda solo con el último.
        self._historial += [{"role": "user", "content": texto}, {"role": "assistant", "content": respuesta}]
        self._registro().escribir("chat", pregunta=texto, respuesta=respuesta, **uso)
        return {"ok": True}

    def _registro(self):
        if self._motor.registro:
            return self._motor.registro
        if self._registro_sesion is None:
            self._registro_sesion = RegistroPartida(prefijo="chat")
        return self._registro_sesion

    def _contexto(self):
        m = self._motor
        l = ["[Contexto generado por la app]"]
        seleccion = self._obtener_seleccion() if m.estado not in ("en_partida", "demo") else None
        if seleccion:
            # La partida anterior ya no importa: se habla de la que está por empezar.
            l.append("Situación: está en la selección de campeones, antes de la partida.")
            if self._ajustes["nota"]:
                l.append(f"Lo que el jugador quiere trabajar: {self._ajustes['nota']}")
            perfil = self._obtener_perfil(seleccion["yo"], True)
            if perfil:
                l.append(perfil)
            l.append(seleccion["texto"])
            return "\n".join(l)
        if m.ultimo_data is None:
            l.append("Situación: no hay ninguna partida en curso ni jugada desde que abrió la app.")
        else:
            situaciones = {
                "en_partida": "partida en curso",
                "demo": "partida de prueba cargada desde un archivo (un instante fijo de una partida)",
                "terminada": "la partida acaba de terminar",
            }
            l.append("Situación: " + situaciones.get(
                m.estado, "no hay partida en curso; estos son los datos del final de la última partida que jugó"))
        if self._ajustes["nota"]:
            l.append(f"Lo que el jugador quiere trabajar: {self._ajustes['nota']}")
        yo = (m.ultimo or {}).get("yo") or {}
        perfil = self._obtener_perfil(yo, True)
        if perfil:
            l.append(perfil)
        if m.consejos:
            l.append("Últimos consejos automáticos que le mostraste:")
            l.extend(f"[{c['minuto']}] {c['texto']}" for c in m.consejos[-2:])
        if m.win:
            l.append("Win conditions calculadas: " + m.win.get("resumen", "") + " Cómo gana su equipo: "
                     + "; ".join(m.win.get("como_ganamos", [])))
        if m.ultimo_data is not None:
            l.append(resumir(m.ultimo_data, m.dd, getattr(m, "plan", None))[0])  # trae "Estado de la partida:"
        return "\n".join(l)
