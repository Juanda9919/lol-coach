"""Motor en segundo plano: lee la partida, manda las estadísticas a la interfaz y decide
cuándo pedirle a la IA (Claude o el modelo local) un consejo automático (al empezar, cada
minuto, al morir y cuando cae un objetivo) o las win conditions.
"""

import json
import logging
import threading
import time
import uuid

from .analisis import Contexto, composiciones, entrada_historial, estadisticas, mmss, resumir
from .bitacora import Bitacora, datos_finales
from .claude import AYUDA_CREDENCIALES
from .juego import leer_partida_en_vivo
from .prompts import ErrorIA, ajustar_compra, frase_hablada, separar_voz
from .registro import RegistroPartida, agregar_historial, leer_historial
from .reporte import nuevo_id
from .voz import hablar

SONDEO_SEG = 2            # cada cuánto se lee la API local del juego
MIN_ENTRE_CONSULTAS = 20  # pausa mínima entre consejos automáticos
ESFUERZO_COACH = "low"    # en vivo importa más la rapidez que la profundidad
MUESTREO_CS_SEG = 10      # cada cuántos segundos de juego se guarda un punto del gráfico de CS
ESTADOS = {"esperando": "esperando una partida", "en_partida": "en partida", "terminada": "partida terminada",
           "demo": "partida de prueba"}
log = logging.getLogger(__name__)


class Motor:
    def __init__(self, emitir, ajustes, obtener_ia, dd, al_empezar_partida=None, obtener_perfil=None,
                 al_terminar_partida=None):
        self._emitir = emitir
        self._ajustes = ajustes
        self._obtener_ia = obtener_ia  # devuelve una ia.IA, o None si falta la API key de Claude
        # obtener_perfil(yo, completo): tu perfil de Riot en texto para la IA, o None
        self._obtener_perfil = obtener_perfil or (lambda yo=None, completo=False: None)
        self._dd = dd
        self.dd = dd                # Data Dragon, también para el contexto del chat
        self._al_empezar = al_empezar_partida
        # al_terminar_partida(entrada_del_historial, paquete): para el reporte del final (solo partidas reales)
        self._al_terminar = al_terminar_partida
        self._parar = threading.Event()
        self._despertar = threading.Event()
        self._demo = None
        self._fuente = "vivo"

        self.estado = "esperando"   # esperando | en_partida | terminada | demo
        self.ultimo = None          # últimas estadísticas, tal como las ve la interfaz
        self.ultimo_data = None     # última lectura cruda de allgamedata
        self.consejos = []          # consejos automáticos de la partida actual
        self.win = None             # win conditions de la partida actual
        self.registro = None        # registro .jsonl de la partida actual
        self.bitacora = None        # lo que pasa minuto a minuto, para el reporte del final

        self._id_partida = 0
        self._en_partida = False
        self._fin_registrado = False
        self._cs_serie = []
        self._coach = {}
        self._ultimo_json = None
        self._consultando = False
        self._generando_win = False
        self.coach_pausado = None   # motivo por el que se pausó el coach automático
        self._aviso_sin_key = False

    # -- control -----------------------------------------------------------

    def iniciar(self):
        threading.Thread(target=self._bucle, daemon=True, name="motor").start()

    def detener(self):
        self._parar.set()
        self._despertar.set()

    def cargar_demo(self, data):
        self._demo = data
        self._despertar.set()

    def salir_demo(self):
        self._demo = None
        self._despertar.set()

    def reanudar_coach(self):
        """Tras cambiar la API key o los ajustes: vuelve a intentar el coach automático."""
        self.coach_pausado = None
        self._aviso_sin_key = False

    @property
    def es_demo(self):
        return self._fuente == "demo"

    def estado_publico(self):
        return {"estado": self.estado, "partida": self.ultimo, "consejos": self.consejos,
                "win": self.win, "coach_pausado": self.coach_pausado,
                "generando_win": self._generando_win}

    # -- bucle -------------------------------------------------------------

    def _bucle(self):
        while not self._parar.is_set():
            try:
                self._paso()
            except Exception:  # una lectura rara no debe tumbar el motor
                log.exception("Error en el motor")
            self._despertar.wait(SONDEO_SEG)
            self._despertar.clear()

    def _paso(self):
        vivo = leer_partida_en_vivo()
        if vivo is not None and self._demo is not None:
            self._demo = None
            self._emitir("aviso", {"texto": "Detecté una partida real: salí del modo de prueba.", "nivel": "info"})

        fuente = "demo" if self._demo is not None else "vivo"
        if fuente != self._fuente:
            if self._en_partida:
                self._cerrar(guardar=False)
            self._fuente = fuente
        data = self._demo if fuente == "demo" else vivo

        if data is None:
            if self._en_partida:
                log.info("La partida dejó de responder (se cerró el juego o terminó la conexión)")
                self._cerrar(guardar=True)
            self._cambiar_estado("esperando")
            return

        self.ultimo_data = data
        if not self._en_partida:
            self._empezar(data)

        snap = estadisticas(data, self._dd)
        snap["estado"] = "demo" if fuente == "demo" else ("terminada" if snap["terminada"] else "en_partida")
        snap["cs_serie"] = self._muestrear(snap)
        if self.bitacora is not None:
            self.bitacora.registrar(snap, self._dd)
        self.ultimo = snap
        if snap["estado"] != self.estado:
            log.info("Estado: %s → %s (minuto %s)", ESTADOS.get(self.estado, self.estado),
                     ESTADOS.get(snap["estado"], snap["estado"]), snap.get("minuto"))
        self.estado = snap["estado"]
        texto = json.dumps(snap, sort_keys=True)
        if texto != self._ultimo_json:
            self._ultimo_json = texto
            self._emitir("partida", snap)

        if snap["terminada"]:
            if not self._fin_registrado:
                self._registrar_fin(snap["terminada"])
            return
        self._quizas_coach(data)

    def _cambiar_estado(self, estado):
        if self.estado != estado:
            log.info("Estado: %s → %s", ESTADOS.get(self.estado, self.estado), ESTADOS.get(estado, estado))
            self.estado = estado
            self._emitir("estado", {"estado": estado})

    def _empezar(self, data):
        self._id_partida += 1
        self._en_partida = True
        self._fin_registrado = False
        self._cs_serie = []
        self._ultimo_json = None
        self.consejos = []
        self.win = None
        demo = self._fuente == "demo"
        self.registro = RegistroPartida(prefijo="prueba" if demo else "partida")
        self.bitacora = Bitacora()
        _, est = resumir(data)
        c = Contexto(data)
        yo = c.yo or {}
        log.info("%s: %s%s en %s (mapa %s), minuto %s. Registro: %s", "Partida de prueba cargada" if demo
                 else "Partida nueva", yo.get("championName", "campeón desconocido"),
                 f" ({yo['position']})" if yo.get("position") and yo.get("position") != "NONE" else "",
                 c.gd.get("gameMode", "?"), c.gd.get("mapNumber", "?"), est["minuto"], self.registro.ruta.name)
        self._coach = {"ultima": float("-inf"), "muerto": False, "objetivo": est["ultimo_objetivo"], "anterior": None}
        self._emitir("partida_nueva", {"demo": demo, "minuto": est["minuto"]})
        if self._al_empezar:
            self._al_empezar()
        if self._ajustes["win_auto"]:
            threading.Thread(target=self._win_automatico, daemon=True, name="win").start()

    def _registrar_fin(self, resultado):
        """Guarda la partida en el historial una sola vez (al ver GameEnd o al desaparecer la partida)."""
        if self._fin_registrado:
            return
        self._fin_registrado = True
        if self._fuente != "vivo" or not self.ultimo or self.ultimo["segundos"] < 60:
            log.info("Fin de partida sin guardar en el historial (%s)", "partida de prueba" if self._fuente != "vivo"
                     else "duró menos de un minuto")
            return
        entrada = entrada_historial(self.ultimo, resultado)
        entrada["id"] = nuevo_id()  # también el del reporte de esta partida
        agregar_historial(entrada)
        log.info("Partida terminada: %s con %s, %s/%s/%s, %s CS, %s. Guardada en el historial (id %s); consejos "
                 "dados: %s", entrada["resultado"] or "sin resultado (se cerró antes del final)", entrada["campeon"],
                 entrada["k"], entrada["d"], entrada["a"], entrada["cs"], entrada["duracion"], entrada["id"],
                 len(self.consejos))
        self._emitir("fin_partida", {"resultado": entrada["resultado"]})
        self._emitir("historial", leer_historial())
        if self._al_terminar and self.ultimo_data is not None:
            try:
                datos = datos_finales(self.ultimo_data, self.ultimo, self.bitacora, self._dd)
            except ValueError as e:
                log.warning("Sin reporte para esta partida: %s", e)
                return
            self._al_terminar(entrada, {"datos": datos, "consejos": list(self.consejos), "win": self.win})

    def _cerrar(self, guardar):
        if guardar:
            self._registrar_fin(None)  # sin GameEnd: la partida se cerró antes (o se perdió la conexión)
        self._en_partida = False

    def _muestrear(self, snap):
        yo = snap.get("yo")
        if not yo:
            return []
        t = round(snap["segundos"])
        if self._cs_serie and t < self._cs_serie[-1]["t"]:
            self._cs_serie = []  # el reloj fue hacia atrás: es otra partida
        if not self._cs_serie or t - self._cs_serie[-1]["t"] >= MUESTREO_CS_SEG:
            self._cs_serie.append({"t": t, "cs": yo["cs"]})
        serie = list(self._cs_serie)
        if serie[-1]["t"] < t:
            serie.append({"t": t, "cs": yo["cs"]})  # el punto final siempre es el valor actual
        return serie

    # -- consejo automático --------------------------------------------------

    def _quizas_coach(self, data):
        if self._fuente == "demo" or not self._ajustes["coach_auto"] or self._consultando or self.coach_pausado:
            return
        ia = self._obtener_ia()
        if ia is None:
            if not self._aviso_sin_key:
                log.warning("Coach automático sin IA: falta la API key de Claude")
                self._aviso_sin_key = True
                self._emitir("aviso", {"nivel": "error", "texto": "El coach automático con Claude necesita tu "
                                       "API key de Anthropic. Configúrala en Ajustes, o cambia a la IA local (gratis)."})
            return

        resumen, est = resumir(data, self._dd)
        ahora = time.monotonic()
        c = self._coach
        recien_muerto = est["muerto"] and not c["muerto"]
        nuevo_objetivo = est["ultimo_objetivo"] > c["objetivo"]
        pausa_cumplida = ahora - c["ultima"] >= MIN_ENTRE_CONSULTAS

        # Morir o un objetivo tienen prioridad sobre la revisión periódica, para que el
        # motivo que recibe la IA diga qué cambió (al morir, el prompt se centra en la compra).
        motivo = None
        if pausa_cumplida and recien_muerto:
            motivo = "acabas de morir"
        elif pausa_cumplida and nuevo_objetivo:
            motivo = "cayó un objetivo o estructura"
        elif ahora - c["ultima"] >= self._ajustes["intervalo"]:
            motivo = "inicio de partida" if c["anterior"] is None else "revisión de cada minuto"
        if not est["muerto"]:
            c["muerto"] = False
        if not motivo:
            return

        c["ultima"], c["muerto"], c["objetivo"] = ahora, est["muerto"], est["ultimo_objetivo"]
        log.info("Consejo automático en el minuto %s: %s", est["minuto"], motivo)
        self._consultando = True
        threading.Thread(target=self._consultar, args=(ia, resumen, est, motivo, self._id_partida),
                         daemon=True, name="coach").start()

    def _consultar(self, ia, resumen, est, motivo, id_partida):
        yo = (self.ultimo or {}).get("yo") or {}
        aram = bool(est.get("aram"))
        # En ARAM, sin tu nota ni tu perfil: los escribes pensando en la Grieta ("quiero mejorar mi farmeo") y con
        # eso a la vista un modelo pequeño vuelve a hablar de líneas y de CS.
        perfil = None if aram else self._obtener_perfil(yo, False)
        nota = None if aram else self._ajustes["nota"]
        try:
            texto, uso = ia.coach(ESFUERZO_COACH, resumen, motivo, nota, self._coach.get("anterior"), perfil, aram)
        except ErrorIA as e:
            if e.fatal:
                log.warning("Coach automático en pausa hasta que cambien los ajustes: %s", e)
                self.coach_pausado = str(e)
                self._emitir("aviso", {"nivel": "error", "texto": f"Coach automático en pausa: {e}"})
            else:
                self._emitir("aviso", {"nivel": "error", "texto": f"[{est['minuto']}] No pude obtener el consejo: {e}"})
            return
        finally:
            self._consultando = False
        if id_partida != self._id_partida:
            log.info("El consejo del minuto %s llegó tarde (ya es otra partida): se descarta", est["minuto"])
            return

        # La compra se corrige con lo que calculó la app: el modelo pequeño a veces dice que no hay nada que
        # comprar con oro de sobra, o "junta oro" con el inventario lleno.
        texto = ajustar_compra(texto, est.get("compra"))
        previo = self._coach.get("anterior")
        sin_voz, _ = separar_voz(texto)
        consejo = {"id": uuid.uuid4().hex[:12], "minuto": est["minuto"], "motivo": motivo, "texto": sin_voz}
        self._coach["anterior"] = texto
        self.consejos.append(consejo)
        self._emitir("consejo", consejo)
        if self.registro:
            self.registro.escribir("consejo", minuto=est["minuto"], motivo=motivo, resumen=resumen,
                                   consejo=texto, **uso)
        log.info("Consejo del minuto %s mostrado en el chat", est["minuto"])
        if self._ajustes["voz"]:
            hablar(frase_hablada(texto, self._ajustes["voz_largo"], est.get("compra"), previo),
                   self._ajustes["voz_id"], self._ajustes["voz_velocidad"])

    # -- win conditions ------------------------------------------------------

    def _win_automatico(self):
        try:
            self.generar_win()
        except ErrorIA:
            pass  # el error ya se mostró en la pestaña de win conditions

    def generar_win(self):
        """Pide las win conditions de la partida actual. Lanza ErrorIA si no se puede."""
        data = self.ultimo_data
        if data is None:
            raise ErrorIA("Todavía no hay ninguna partida para analizar.")
        if self._generando_win:
            raise ErrorIA("Ya estoy generando las win conditions.")
        ia = self._obtener_ia()
        if ia is None:
            error = ErrorIA("Para generar las win conditions con Claude necesito tu API key. " + AYUDA_CREDENCIALES
                            + " También puedes cambiar a la IA local (gratis).")
            self._emitir("win_error", {"texto": str(error)})
            raise error

        self._generando_win = True
        id_partida = self._id_partida
        log.info("Generando las win conditions (minuto %s)", mmss(data.get("gameData", {}).get("gameTime")))
        self._emitir("win_cargando", {"autor": ia.nombre})
        try:
            datos, uso = ia.win(self._ajustes["esfuerzo_chat"], composiciones(data, self._dd), self._ajustes["nota"])
        except ErrorIA as e:
            self._emitir("win_error", {"texto": str(e)})
            raise
        finally:
            self._generando_win = False

        datos["minuto"] = mmss(data.get("gameData", {}).get("gameTime"))
        datos["autor"] = ia.nombre
        if id_partida == self._id_partida:
            self.win = datos
            self._emitir("win", datos)
            if self.registro:
                self.registro.escribir("win_conditions", minuto=datos["minuto"], resultado=datos, **uso)
        return datos
