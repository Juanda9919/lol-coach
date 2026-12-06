"""Motor en segundo plano: lee la partida, manda las estadísticas a la interfaz y decide
cuándo pedirle a la IA (Claude o el modelo local) un consejo automático (al empezar, cada
minuto, al morir y cuando cae un objetivo) o las win conditions.
"""

import json
import logging
import threading
import time
import uuid

from .analisis import (CampeonesFijos, Contexto, composiciones, entrada_historial, es_aram, estadisticas, mmss,
                       nombre_interno, posicion, resumir)
from .bitacora import Bitacora, datos_finales
from .build import NOMBRE_LINEA as LINEA_BUILD, armar_plan, con_cantidad, progreso as progreso_build
from .claude import AYUDA_CREDENCIALES
from .juego import leer_partida_en_vivo
from .prompts import (ErrorIA, ajustar_compra, corregir_habilidades, corregir_juega_a, frase_hablada,
                      separar_voz)
from .registro import RegistroPartida, agregar_historial, leer_historial
from .reporte import nuevo_id
from .voz import hablar

SONDEO_SEG = 2            # cada cuánto se lee la API local del juego
MIN_ENTRE_CONSULTAS = 20  # pausa mínima entre consejos automáticos
ESFUERZO_COACH = "low"    # en vivo importa más la rapidez que la profundidad
MUESTREO_CS_SEG = 10      # cada cuántos segundos de juego se guarda un punto del gráfico de CS
COMPRA_DICHA_SEG = 60     # si la voz ya dijo qué comprar (aviso de la build), el consejo no lo repite
ESTADOS = {"esperando": "esperando una partida", "en_partida": "en partida", "terminada": "partida terminada",
           "demo": "partida de prueba"}
log = logging.getLogger(__name__)


def _y(nombres):
    nombres = list(nombres)
    return ", ".join(nombres[:-1]) + " y " + nombres[-1] if len(nombres) > 1 else "".join(nombres)


class Motor:
    def __init__(self, emitir, ajustes, obtener_ia, dd, al_empezar_partida=None, obtener_perfil=None,
                 al_terminar_partida=None, win_previa=None, builds=None):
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
        # win_previa(data, al_esperar): las win conditions de la selección de campeones si la partida tiene los
        # mismos 10 campeones (o None)
        self._win_previa = win_previa
        self._builds = builds       # build.Builds: la build de OP.GG (None: sin build)
        self._parar = threading.Event()
        self._despertar = threading.Event()
        self._demo = None
        self._fuente = "vivo"
        self._campeones = CampeonesFijos()  # contra el disfraz de Neeko

        self.estado = "esperando"   # esperando | en_partida | terminada | demo
        self.ultimo = None          # últimas estadísticas, tal como las ve la interfaz
        self.ultimo_data = None     # última lectura cruda de allgamedata
        self.consejos = []          # consejos automáticos de la partida actual
        self.win = None             # win conditions de la partida actual
        self.registro = None        # registro .jsonl de la partida actual
        self.bitacora = None        # lo que pasa minuto a minuto, para el reporte del final
        self.plan = None            # la build de esta partida (build.armar_plan), o None
        self._build_estado = None   # mientras no hay plan: {"estado": "cargando" | "error" | "apagado", ...}
        self._aviso = {}            # lo que la voz ya dijo de la build en esta partida
        self._compra_dicha = float("-inf")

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

        if not self._en_partida:
            self._campeones.reiniciar()
        data = self._campeones.aplicar(data)
        self.ultimo_data = data
        if not self._en_partida:
            self._empezar(data)

        snap = estadisticas(data, self._dd)
        snap["estado"] = "demo" if fuente == "demo" else ("terminada" if snap["terminada"] else "en_partida")
        snap["cs_serie"] = self._muestrear(snap)
        snap["build"] = self._estado_build(snap)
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
        if fuente == "vivo":
            self._avisar_build(snap)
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
        # Las habilidades de los 10 (para los consejos): que no se descarguen en medio del primer consejo.
        self._dd.precargar_kits([nombre_interno(p) for p in c.jugadores])
        log.info("%s: %s%s en %s (mapa %s), minuto %s. Registro: %s", "Partida de prueba cargada" if demo
                 else "Partida nueva", yo.get("championName", "campeón desconocido"),
                 f" ({yo['position']})" if yo.get("position") and yo.get("position") != "NONE" else "",
                 c.gd.get("gameMode", "?"), c.gd.get("mapNumber", "?"), est["minuto"], self.registro.ruta.name)
        self._coach = {"ultima": float("-inf"), "muerto": False, "objetivo": est["ultimo_objetivo"], "anterior": None}
        self.plan, self._build_estado = None, None
        self._aviso = {"hechos": None, "listos": set(), "muerto": False}
        self._compra_dicha = float("-inf")
        if self._builds is not None:
            threading.Thread(target=self._preparar_build, args=(data, self._id_partida), daemon=True,
                             name="build").start()
        self._emitir("partida_nueva", {"demo": demo, "minuto": est["minuto"]})
        if self._al_empezar:
            self._al_empezar()
        if not demo and self._win_previa:
            threading.Thread(target=self._preparar_win, args=(data, self._id_partida), daemon=True, name="win").start()
        elif self._ajustes["win_auto"]:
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

        resumen, est = resumir(data, self._dd, self.plan)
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

    def _corregir(self, texto, est):
        """La letra de las habilidades ("su W, Espiral Enredadiza" es la E) y "juega a <enemigo>", con los datos de
        Data Dragon de los 10 campeones. Lo que cambia queda en el log."""
        camp = est.get("campeones") or {}
        aliados, enemigos = camp.get("aliados") or [], camp.get("enemigos") or []
        try:
            habilidades = self._dd.habilidades([camp.get("yo")] + [i for _, i in aliados + enemigos])
        except Exception:
            log.exception("No pude leer las habilidades para revisar el consejo")
            habilidades = []
        corregido = corregir_juega_a(corregir_habilidades(texto, habilidades),
                                     [n for n, _ in enemigos], [n for n, _ in aliados])
        for antes, despues in zip(texto.splitlines(), corregido.splitlines()):
            if antes != despues:
                log.info("Consejo del minuto %s corregido: «%s» → «%s»", est["minuto"], antes, despues)
        return corregido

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
        texto = self._corregir(texto, est)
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
            con_compra = time.monotonic() - self._compra_dicha > COMPRA_DICHA_SEG
            hablar(frase_hablada(texto, self._ajustes["voz_largo"], est.get("compra"), previo, con_compra),
                   self._ajustes["voz_id"], self._ajustes["voz_velocidad"])

    # -- build (OP.GG) ----------------------------------------------------------

    def _preparar_build(self, data, id_partida):
        """Al empezar la partida: la build de OP.GG de tu campeón en tu línea, ajustada al equipo enemigo."""
        c = Contexto(data)
        aram = es_aram(c)
        if not c.yo or (c.gd.get("mapNumber") not in (11, 12) and not aram):
            return  # Arena y otros modos: otra tienda, sin build
        if not self._builds.activo:
            self._build_estado = {"estado": "apagado"}
            return
        self._build_estado = {"estado": "cargando"}
        self._dd.listo.wait(60)  # los nombres de los campeones y de los objetos
        campeon = self._dd.id_campeon(nombre_interno(c.yo))
        mi_linea = "" if aram else posicion(c.yo)
        modo = "aram" if aram else "ranked"
        linea, cambio = ("", False) if aram else self._builds.linea_para(campeon, mi_linea)
        try:
            crudo = self._builds.obtener(campeon, linea, modo) if campeon else None
            if crudo is not None:
                enemigos = [self._dd.id_campeon(nombre_interno(p)) or nombre_interno(p) for p in c.enemigos]
                plan = armar_plan(crudo, self._dd, campeon, mi_linea, enemigos, modo, linea, cambio)
        except Exception:
            log.exception("Error al preparar la build")
            crudo = None
        if id_partida != self._id_partida:
            return
        if crudo is None:
            texto = self._builds.error(campeon, linea, modo) if campeon else "no reconocí tu campeón"
            self._build_estado = ({"estado": "error", "texto": texto or "OP.GG no respondió"} if self._builds.activo
                                  else {"estado": "apagado"})
            return
        self.plan = plan
        log.info("Build de %s%s (OP.GG): %s%s", plan["nombre_campeon"],
                 f" en {LINEA_BUILD.get(linea)}" if linea else "",
                 " → ".join(self._dd.nombre_objeto(p["id"]) or str(p["id"]) for p in plan["pasos"]),
                 f". Ajustes: {' '.join(plan['cambios'])}" if plan["cambios"] else "")
        self._despertar.set()  # que la interfaz la muestre ya

    def _estado_build(self, snap):
        """Lo que muestra la tarjeta «Tu build»: el plan con lo que ya tienes y qué comprar ahora; o el estado."""
        yo = snap.get("yo")
        if self.plan is None or not yo:
            return self._build_estado
        mios = [o["id"] for o in yo["objetos"] if o["slot"] != 6]  # el 6 es el trinket
        try:
            b = progreso_build(self.plan, mios, yo["oro"], self._dd, snap["segundos"])
        except Exception:
            log.exception("Error al seguir la build")
            return None
        return {**b, "estado": "lista"}

    def _avisar_build(self, snap):
        """La voz dice qué comprar según tu build: al empezar, al completar un objeto (cuál sigue), cuando te
        alcanza el oro para el siguiente y al morir. Avisos cortos que no cortan un consejo que se esté leyendo."""
        b, yo, a = snap.get("build"), snap.get("yo"), self._aviso
        if not b or b.get("estado") != "lista" or not yo:
            return
        recien_muerto = yo["muerto"] and not a["muerto"]
        a["muerto"] = yo["muerto"]
        primera, hechos_antes = a["hechos"] is None, a["hechos"]
        a["hechos"] = b["hechos"]
        pasos, k = b["pasos"], b["siguiente"]
        sig = pasos[k] if k is not None else None
        # En ARAM solo se compra al morir: «ya te alcanza» se dice entonces.
        puede_comprar = not snap.get("aram") or yo["muerto"]
        alcanza = bool(sig) and b["ahora_completo"] and puede_comprar and sig["id"] not in a["listos"]
        frase = None
        if primera:
            if b["empezando"] and pasos:
                inicial = [con_cantidad(o["nombre"], o["cantidad"]) for o in b["inicial"]]
                frase = f"Tu build: empieza con {_y(inicial)}. Tu primer objeto es {pasos[0]['nombre']}."
        elif hechos_antes is not None and b["hechos"] > hechos_antes:
            if sig is None:
                frase = "Completaste tu build."
            else:
                frase = f"Lo siguiente de tu build: {sig['nombre']}" + (", y ya te alcanza." if alcanza else ".")
        elif alcanza:
            frase = f"Ya te alcanza para {sig['nombre']}."
        elif recien_muerto and sig and b["ahora"]:
            nombres = [o["nombre"] for o in b["ahora"]]
            frase = f"Compra {_y(nombres)}" + ("" if b["ahora_completo"] else f", para {sig['nombre']}") + "."
        if alcanza and frase:
            a["listos"].add(sig["id"])
        if frase and self._ajustes["voz"] and self._ajustes["voz_build"]:
            self._compra_dicha = time.monotonic()
            hablar(frase, self._ajustes["voz_id"], self._ajustes["voz_velocidad"], cortar=False)

    # -- win conditions ------------------------------------------------------

    def _preparar_win(self, data, id_partida):
        """Al empezar: usa las win conditions de la selección de campeones si son de estos mismos 10 campeones;
        si no, las pide (si están en automático)."""
        esperando = []

        def al_esperar():
            esperando.append(True)
            self._emitir("win_cargando", {})

        try:
            previa = self._win_previa(data, al_esperar)
        except Exception:
            log.exception("Error al buscar las win conditions de la selección de campeones")
            previa = None
        if id_partida != self._id_partida:
            return
        if previa:
            self.win = previa
            self._emitir("win", previa)
            log.info("Win conditions: se usan las de la selección de campeones (son los mismos 10 campeones)")
            if self.registro:
                self.registro.escribir("win_conditions", minuto=None, origen="selección de campeones", resultado=previa)
        elif self._ajustes["win_auto"]:
            self._win_automatico()
        elif esperando:
            self._emitir("win_error", {"texto": "Las win conditions de la selección de campeones no llegaron; "
                                                "pulsa Generar para pedirlas."})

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
