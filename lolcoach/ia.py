"""El motor de IA elegido en Ajustes (Claude o local), detrás de una sola interfaz.

Cada consulta queda en el log: qué se pidió, a qué modelo, cuánto tardó, los tokens y la respuesta completa.
"""

import logging
import time

from . import claude, local
from .actividad import texto
from .prompts import ErrorIA

log = logging.getLogger("lolcoach.ia")


class IA:
    def __init__(self, backend, cliente, modelo, nombre):
        self._backend = backend
        self._cliente = cliente
        self.modelo = modelo
        self.nombre = nombre          # lo que ve el jugador: "Claude" o el modelo local
        self.es_local = backend is local

    def _consultar(self, tarea, esfuerzo, funcion, *args):
        """Llama a la IA y anota en el log la consulta, el tiempo, los tokens y la respuesta (o el error)."""
        origen = "local" if self.es_local else "Claude"
        log.info("%s: consultando a %s (%s, esfuerzo %s)", tarea, self.modelo, origen, esfuerzo)
        inicio = time.monotonic()
        try:
            resultado, uso = funcion(self._cliente, self.modelo, esfuerzo, *args)
        except ErrorIA as e:
            log.warning("%s: falló después de %.1f s: %s", tarea, time.monotonic() - inicio, e)
            raise
        except Exception:
            log.exception("%s: error inesperado después de %.1f s", tarea, time.monotonic() - inicio)
            raise
        log.info("%s: respuesta de %s en %.1f s (%s tokens de entrada, %s de salida):\n%s", tarea,
                 uso.get("modelo") or self.modelo, time.monotonic() - inicio, uso.get("tokens_entrada", "?"),
                 uso.get("tokens_salida", "?"), texto(resultado))
        return resultado, uso

    def comprobar(self):
        self._backend.comprobar_acceso(self._cliente, self.modelo)

    def coach(self, esfuerzo, resumen, motivo, nota, anterior, perfil=None, aram=False):
        return self._consultar(f"Consejo ({motivo}{', ARAM' if aram else ''})", esfuerzo, self._backend.consultar_coach,
                               resumen, motivo, nota, anterior, perfil, aram)

    def chat(self, esfuerzo, mensajes, al_texto):
        return self._consultar("Chat", esfuerzo, self._backend.chatear, mensajes, al_texto)

    def win(self, esfuerzo, texto_composiciones, nota):
        return self._consultar("Win conditions", esfuerzo, self._backend.win_conditions, texto_composiciones, nota)

    def enfrentamiento(self, esfuerzo, hechos):
        return self._consultar("Consejos de la selección", esfuerzo, self._backend.enfrentamiento, hechos)

    def reporte(self, esfuerzo, hechos):
        return self._consultar("Reporte", esfuerzo, self._backend.reporte, hechos)


def ia_claude(cliente, modelo):
    return IA(claude, cliente, modelo, "Claude")


def ia_local(cliente, modelo):
    return IA(local, cliente, modelo, modelo)
