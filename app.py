"""LoL Coach: aplicación de escritorio.

  pythonw app.py                    abre la app (sin consola)
  python app.py --demo archivo.json abre la app con una partida guardada cargada
  python app.py --debug             abre además las herramientas de desarrollo de la ventana

En la versión instalada (LoLCoach.exe) hay además, sin ventana: --actualizar-parche (lo corre la tarea programada),
y --desinstalar y --borrar-claves (los corre el desinstalador).
"""

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime

from lolcoach import (CARPETA_DATOS, CARPETA_PARTIDAS, EMPAQUETADA, RAIZ, __version__, actividad, correo, local, parche,
                      reporte, riot, seleccion, tarea, voz)
from lolcoach.build import Builds
from lolcoach.chat import Chat
from lolcoach.claude import MODELOS, comprobar_acceso, crear_cliente
from lolcoach.config import (Ajustes, api_key_actual, borrar_api_key, borrar_clave_correo, clave_correo, estado_api_key,
                             guardar_api_key, guardar_clave_correo, keyring)
from lolcoach.ddragon import DataDragon
from lolcoach.ia import ia_claude, ia_local
from lolcoach.juego import leer_json
from lolcoach.motor import Motor
from lolcoach.prompts import CONSEJO_DE_PRUEBA, LARGOS_VOZ, ErrorIA, frase_hablada
from lolcoach.registro import leer_historial

EJEMPLO = RAIZ / "ejemplos" / "partida_ejemplo.json"
ENLACES_PERMITIDOS = {
    "https://platform.claude.com/settings/keys",
    "https://platform.claude.com/settings/billing",
    "https://ollama.com/download",
    correo.ENLACE_GMAIL,
    correo.ENLACE_2PASOS,
    "https://op.gg/lol/champions",
}
# Las notas del parche y sus imágenes (oficiales de Riot): la dirección cambia con cada versión.
PREFIJOS_PERMITIDOS = ("https://www.leagueoflegends.com/es-mx/news/game-updates/", "https://cmsassets.rgpub.io/")
NOMBRE_MODELO_VALIDO = re.compile(r"^[\w.\-/]+(:[\w.\-]+)?$")
REVISION_CLIENTE_SEG = 30   # cada cuánto se mira si el cliente de LoL está abierto
RELECTURA_PERFIL_SEG = 180  # con el cliente abierto, cada cuánto se vuelve a leer tu perfil
MIN_SEG_REPORTE = 300       # sin reporte para partidas más cortas (remakes)
ESPERA_HISTORIAL_SEG = 240  # al terminar, cuánto se espera a que el cliente sume la partida a tu historial
SONDEO_HISTORIAL_SEG = 15
REVISION_PARCHE_SEG = 60    # cada cuánto se mira si la tarea programada bajó datos nuevos del parche
REINTENTO_PARCHE_SEG = 3600  # si la actualización falló (sin internet), cuándo se vuelve a intentar
log = logging.getLogger("lolcoach")


class App:
    def __init__(self, demo=None):
        self.ajustes = Ajustes()
        self.dd = DataDragon()
        self.ventana = None
        self._lista = False
        self._demo_inicial = demo
        self._motor_iniciado = False
        self._cliente = None
        self._credencial = None
        self._ollama = None
        self._bloqueo_cliente = threading.Lock()
        self._descargando = threading.Lock()
        self._descargando_voz = threading.Lock()
        self._actualizando_perfil = threading.Lock()
        self.perfil = riot.perfil_guardado()  # el de la última vez, hasta que se abra el cliente
        self._error_perfil = None
        self._cliente_lol = False           # si el cliente de LoL respondió en la última lectura
        self._cliente_visto = False         # para anotar en el log cuándo se abre y se cierra el cliente
        self._lectura_ok = False
        self._ultima_lectura = float("-inf")
        self._releer_perfil = threading.Event()
        self._reportes = threading.Lock()  # los reportes se hacen de a uno
        self.parche = parche.cargar()       # pestaña Parche (datos/parche.json)
        self._parche_mtime = self._mtime_parche()
        self._actualizando_parche = threading.Lock()
        self._intento_parche = None         # time.monotonic() del último intento de actualizar desde la app
        self._tarea = {"activa": None, "error": None}  # la tarea programada diaria (None: todavía sin mirar)
        meta_opgg = lambda: (self.parche or {}).get("meta") if self.ajustes["parche_opgg"] else None  # noqa: E731
        # La build de OP.GG (se apaga con el mismo interruptor que la lista de campeones por línea).
        self.builds = Builds(self.dd, activo=lambda: self.ajustes["parche_opgg"], obtener_meta=meta_opgg)
        # Ayuda en la selección de campeones: lee el cliente de LoL como el perfil (y se apaga con él).
        self.seleccion = seleccion.AyudaSeleccion(
            self.emitir, self.ajustes, self.obtener_ia, self.dd,
            obtener_perfil=lambda: self.perfil if self.ajustes["perfil_cliente"] else None,
            obtener_meta=meta_opgg, builds=self.builds)
        self.motor = Motor(self.emitir, self.ajustes, self.obtener_ia, self.dd,
                           al_empezar_partida=self._al_empezar_partida, obtener_perfil=self.texto_perfil,
                           al_terminar_partida=self._al_terminar_partida, win_previa=self.seleccion.win_para_partida,
                           builds=self.builds)
        self.chat = Chat(self.motor, self.ajustes, self.obtener_ia, self.emitir, obtener_perfil=self.texto_perfil,
                         obtener_seleccion=self.seleccion.para_chat)

    def emitir(self, tipo, datos):
        """Manda un evento a la interfaz (window.lolcoach.recibir en ui/app.js)."""
        if tipo == "aviso":  # lo que se te muestra como aviso en el chat, también queda en el log
            log.log(logging.WARNING if datos.get("nivel") == "error" else logging.INFO, "Aviso en el chat: %s",
                    datos.get("texto"))
        if not self._lista or self.ventana is None:
            return
        mensaje = json.dumps({"tipo": tipo, "datos": datos}, ensure_ascii=True)
        try:
            self.ventana.run_js(f"window.lolcoach && window.lolcoach.recibir({mensaje})")
        except Exception:
            log.exception("No pude enviar el evento %s a la interfaz", tipo)

    def obtener_ia(self):
        """La IA elegida en Ajustes, o None si es Claude y no hay API key configurada."""
        if self.ajustes["proveedor"] == "local":
            return ia_local(self.cliente_ollama(), self.ajustes["modelo_local"])
        clave, origen = api_key_actual()
        if origen is None:
            return None
        with self._bloqueo_cliente:
            if self._cliente is None or self._credencial != (origen, clave):
                self._cliente = crear_cliente(clave)  # clave None: el SDK la toma del entorno
                self._credencial = (origen, clave)
            return ia_claude(self._cliente, self.ajustes["modelo"])

    def cliente_ollama(self):
        url = self.ajustes["url_ollama"]
        with self._bloqueo_cliente:
            if self._ollama is None or self._ollama.url != url.rstrip("/"):
                self._ollama = local.ClienteOllama(url)
            return self._ollama

    def estado_local(self):
        """Si Ollama está abierto y qué modelos tiene descargados."""
        try:
            return {"ok": True, "instalados": self.cliente_ollama().modelos_instalados()}
        except ErrorIA as e:
            return {"ok": False, "error": str(e), "instalados": []}

    def descargar_modelo(self, modelo):
        """Descarga un modelo con Ollama y va mandando el progreso a la interfaz (evento 'descarga')."""
        modelo = (modelo or "").strip()
        if not NOMBRE_MODELO_VALIDO.match(modelo) or len(modelo) > 100:
            return {"ok": False, "error": "Ese nombre de modelo no es válido."}
        if not self._descargando.acquire(blocking=False):
            return {"ok": False, "error": "Ya hay una descarga en curso."}
        ultimo = [0.0]

        def progreso(estado, completado, total):
            ahora = time.monotonic()
            if ahora - ultimo[0] >= 0.3:  # sin saturar la interfaz
                ultimo[0] = ahora
                self.emitir("descarga", {"modelo": modelo, "estado": estado, "completado": completado, "total": total})

        log.info("Ollama: descargando el modelo %s", modelo)
        try:
            local.descargar(self.cliente_ollama(), modelo, progreso)
        except ErrorIA as e:
            log.warning("Ollama: no se pudo descargar %s: %s", modelo, e)
            return {"ok": False, "error": str(e)}
        finally:
            self._descargando.release()
        log.info("Ollama: modelo %s descargado", modelo)
        self.motor.reanudar_coach()
        return {"ok": True, **self.estado_local()}

    # -- voz ------------------------------------------------------------------

    def descargar_voz(self, voz_id):
        """Descarga una voz de Piper mandando el progreso a la interfaz (evento 'voz_descarga').
        Si ya hay otra descarga en curso, espera a que termine (los archivos ya bajados no se repiten)."""
        if voz_id not in voz.VOCES_PIPER:
            return {"ok": False, "error": "Esa voz no existe."}
        self._descargando_voz.acquire()
        ultimo = [0.0]

        def progreso(completado, total):
            ahora = time.monotonic()
            if ahora - ultimo[0] >= 0.3:
                ultimo[0] = ahora
                self.emitir("voz_descarga", {"voz": voz_id, "completado": completado, "total": total})

        log.info("Voz: descargando %s (si falta)", voz_id)
        try:
            voz.descargar_voz(voz_id, progreso)
            log.info("Voz: %s lista", voz_id)
            return {"ok": True}
        except voz.ErrorVoz as e:
            log.warning("Voz: no se pudo descargar %s: %s", voz_id, e)
            return {"ok": False, "error": str(e)}
        finally:
            self._descargando_voz.release()
            self.emitir("voz_descarga", {"voz": voz_id, "terminada": True})
            self.emitir("voces", voz.estado_voces())

    def probar_voz(self, voz_id, velocidad, largo="media"):
        """Lee un consejo de prueba con esa voz y ese largo (descargando la voz antes si hace falta).
        Devuelve cuánto tardó en generarse y cuánto dura."""
        if voz_id != voz.VOZ_WINDOWS and voz_id not in voz.VOCES_PIPER:
            return {"ok": False, "error": "Esa voz no existe."}
        try:
            velocidad = min(voz.VELOCIDADES, key=lambda v: abs(v - float(velocidad)))
        except (TypeError, ValueError):
            velocidad = 1.0
        frase = frase_hablada(CONSEJO_DE_PRUEBA, largo if largo in LARGOS_VOZ else "media")
        if voz_id in voz.VOCES_PIPER and not voz.voz_instalada(voz_id):
            r = self.descargar_voz(voz_id)
            if not r["ok"]:
                return {**r, "voces": voz.estado_voces()}
        try:
            tiempos = voz.probar(voz_id, velocidad, frase)
        except voz.ErrorVoz as e:
            log.warning("Voz: la prueba de %s falló: %s", voz_id, e)
            return {"ok": False, "error": str(e), "voces": voz.estado_voces()}
        log.info("Voz: prueba de %s (velocidad %s, %s)%s", voz_id, velocidad, largo,
                 f": dura {tiempos['duracion']:.0f} s y se generó en {tiempos['generacion']:.1f} s"
                 if tiempos.get("duracion") is not None else "")
        return {"ok": True, **tiempos, "voces": voz.estado_voces()}

    def preparar_voz(self):
        """Con la voz activada y una de Piper elegida: la descarga si falta y la deja cargada en memoria."""
        voz_id = self.ajustes["voz_id"]
        if not self.ajustes["voz"] or voz_id not in voz.VOCES_PIPER:
            return
        if not voz.voz_instalada(voz_id):
            r = self.descargar_voz(voz_id)
            if not r["ok"]:
                self.emitir("aviso", {"nivel": "error", "texto": f"No pude descargar la voz: {r['error']} "
                                      "Mientras tanto uso la voz de Windows."})
                return
        voz.precargar(voz_id)

    def estado_inicial(self):
        self._lista = True
        if not self._motor_iniciado:
            a = self.ajustes
            log.info("Interfaz lista. IA: %s; coach automático %s cada %s s; voz %s; win conditions automáticas %s; "
                     "perfil del cliente %s; ayuda en la selección %s; reporte %s (por correo: %s); parche: OP.GG %s, "
                     "tarea diaria %s",
                     a["modelo_local"] + " (local)" if a["proveedor"] == "local" else a["modelo"] + " (Claude)",
                     _si(a["coach_auto"]), a["intervalo"], f"{a['voz_id']} ({a['voz_largo']})" if a["voz"] else "no",
                     _si(a["win_auto"]), _si(a["perfil_cliente"]), _si(a["seleccion"]), _si(a["reporte"]),
                     _si(a["reporte_correo"]), _si(a["parche_opgg"]), _si(a["parche_tarea"]))
            self._motor_iniciado = True
            if self._demo_inicial is not None:
                self.motor.cargar_demo(self._demo_inicial)
            self.motor.iniciar()
            threading.Thread(target=self._vigilar_cliente_lol, daemon=True, name="perfil").start()
            threading.Thread(target=self.seleccion.vigilar, daemon=True, name="seleccion").start()
            threading.Thread(target=self.preparar_voz, daemon=True, name="voz-preparar").start()
            threading.Thread(target=self._vigilar_parche, daemon=True, name="parche").start()
        return {
            "ajustes": self.ajustes.como_dict(),
            "modelos": MODELOS,
            "modelos_locales": local.MODELOS_LOCALES,
            "api_key": estado_api_key(),
            "ddragon": self.dd.version,
            "motor": self.motor.estado_publico(),
            "seleccion": self.seleccion.estado_publico(),
            "historial": leer_historial(),
            "hay_ejemplo": EJEMPLO.exists(),
            "perfil": self.estado_perfil(),
            "voces": voz.estado_voces(),
            "correo": self.estado_correo(),
            "parche": self.estado_parche(),
        }

    # -- pestaña Parche ---------------------------------------------------------

    def estado_parche(self):
        """Lo que muestra la pestaña Parche: las notas, los campeones por línea (con su ícono y su nombre en
        español de Data Dragon) y el estado de la actualización y de la tarea programada."""
        p = self.parche or {}
        meta = p.get("meta") if self.ajustes["parche_opgg"] else None
        if meta:
            lineas = {linea: [{**c, "icono": self.dd.id_campeon(c["campeon"]),
                               "nombre": self.dd.nombre_es(c["campeon"]) or c["campeon"]} for c in lista]
                      for linea, lista in (meta.get("lineas") or {}).items()}
            meta = {**meta, "lineas": lineas}
        errores = dict(p.get("errores") or {})
        if not self.ajustes["parche_opgg"]:
            errores.pop("meta", None)
        return {
            "datos": {"notas": p.get("notas"), "meta": meta, "errores": errores, "actualizado": p.get("actualizado")}
            if p else None,
            "actualizando": self._actualizando_parche.locked(),
            "opgg": self.ajustes["parche_opgg"],
            "tarea": {**self._tarea, "pedida": self.ajustes["parche_tarea"], "hora": tarea.HORA},
        }

    def actualizar_parche(self, motivo):
        """Baja las notas del parche y la lista de OP.GG ahora mismo."""
        if not self._actualizando_parche.acquire(blocking=False):
            return {"ok": False, "error": "Ya estoy actualizando la información del parche."}
        self._intento_parche = time.monotonic()
        try:
            log.info("Parche: actualizando (%s)", motivo)
            self.emitir("parche", self.estado_parche())  # muestra "Actualizando…"
            self.parche = parche.actualizar(con_opgg=self.ajustes["parche_opgg"])
            self._parche_mtime = self._mtime_parche()
        except Exception as e:  # p. ej. sin permiso para escribir datos/parche.json
            log.exception("Error al actualizar la información del parche")
            return {"ok": False, "error": f"No pude actualizar la información del parche: {e}"}
        finally:
            self._actualizando_parche.release()
            self.emitir("parche", self.estado_parche())
        errores = self.parche.get("errores") or {}
        return {"ok": not errores, "error": " ".join(errores.values()) or None}

    def _mtime_parche(self):
        try:
            return parche.RUTA.stat().st_mtime
        except OSError:
            return None

    def _vigilar_parche(self):
        """Deja la tarea programada como dice Ajustes, recoge lo que baja la tarea cada día y, si los datos son
        viejos (la tarea no corrió o no hay datos todavía), los actualiza desde la app."""
        self._asegurar_tarea()
        while True:
            try:
                mtime = self._mtime_parche()
                if mtime != self._parche_mtime and not self._actualizando_parche.locked():
                    self._parche_mtime = mtime
                    self.parche = parche.cargar()
                    log.info("Parche: datos nuevos de la tarea programada (versión %s)",
                             ((self.parche or {}).get("notas") or {}).get("version", "?"))
                    self.emitir("parche", self.estado_parche())
                horas = parche.antiguedad_horas(self.parche)
                puede = self._intento_parche is None or time.monotonic() - self._intento_parche >= REINTENTO_PARCHE_SEG
                if horas >= parche.HORAS_VIGENCIA and puede:
                    self.actualizar_parche("no había datos" if self.parche is None
                                           else f"los datos tenían más de {parche.HORAS_VIGENCIA} horas")
            except Exception:
                log.exception("Error al vigilar la información del parche")
            time.sleep(REVISION_PARCHE_SEG)

    def _asegurar_tarea(self):
        """Crea o quita la tarea programada según el ajuste (en segundo plano: tarda un par de segundos)."""
        activa, error = tarea.asegurar(self.ajustes["parche_tarea"])
        self._tarea = {"activa": activa, "error": error}
        self.emitir("parche", self.estado_parche())

    # -- tu perfil, leído del cliente de LoL ---------------------------------

    def estado_perfil(self):
        return {"perfil": self.perfil, "error": self._error_perfil, "activado": self.ajustes["perfil_cliente"],
                "cliente": self._cliente_lol, "actualizando": self._actualizando_perfil.locked()}

    def texto_perfil(self, yo=None, completo=False):
        """Tu perfil en texto para la IA (None si no hay o si lo desactivaste). yo: tu campeón de ahora."""
        if not self.ajustes["perfil_cliente"]:
            return None
        yo = yo or {}
        return riot.texto_perfil(self.perfil, yo.get("campeon"), completo, yo.get("icono"))

    def actualizar_perfil(self, silencioso=False):
        """Lee tu perfil del cliente de LoL abierto. silencioso: sin mostrar "actualizando" y avisando a la
        interfaz solo si algo cambió (para las relecturas automáticas)."""
        if not self.ajustes["perfil_cliente"]:
            return {"ok": False, "error": "La lectura de tu perfil está desactivada en Ajustes."}
        if not self._actualizando_perfil.acquire(blocking=False):
            return {"ok": False, "error": "Ya estoy leyendo tu perfil."}
        antes = self._firma_perfil()
        try:
            cliente = riot.conectar_cliente()
            if cliente is None:
                raise riot.ErrorRiot("Abre el cliente de LoL y tu perfil se lee solo.", "cerrado")
            if not silencioso:
                self.emitir("perfil", self.estado_perfil())  # muestra "actualizando"
            self.dd.listo.wait(20)  # nombres e íconos de campeones
            self.perfil = riot.actualizar_perfil(cliente, self.dd)
            self._cliente_lol, self._lectura_ok, self._error_perfil = True, True, None
            if not silencioso or self._firma_perfil() != antes:
                pf = self.perfil or {}
                log.info("Perfil: leído del cliente de LoL (nivel %s, %s partidas recientes)",
                         pf.get("nivel", "?"), len(pf.get("partidas") or []))
            return {"ok": True}
        except riot.ErrorRiot as e:
            # Con el cliente cerrado no es un error: se sigue mostrando el perfil de la última vez.
            self._cliente_lol, self._lectura_ok = e.tipo != "cerrado", False
            self._error_perfil = None if e.tipo == "cerrado" else str(e)
            if e.tipo != "cerrado":
                log.warning("Perfil: no se pudo leer: %s", e)
            return {"ok": False, "error": str(e), "tipo": e.tipo}
        except Exception as e:  # que un dato raro del cliente no rompa la app
            log.exception("Error al leer el perfil del cliente de LoL")
            self._lectura_ok = False
            self._error_perfil = f"No pude leer tu perfil: {e}"
            return {"ok": False, "error": self._error_perfil}
        finally:
            self._ultima_lectura = time.monotonic()
            self._actualizando_perfil.release()
            if not silencioso or self._firma_perfil() != antes:
                self.emitir("perfil", self.estado_perfil())

    def detalle_partida(self, id_partida):
        """Una partida de tu historial con los 10 campeones y sus notas, leída del cliente de LoL abierto.
        No se guarda: de los demás jugadores solo se muestra su campeón y lo que hizo en la partida."""
        if not self.ajustes["perfil_cliente"]:
            return {"ok": False, "error": "La lectura de tu perfil está desactivada en Ajustes."}
        try:
            cliente = riot.conectar_cliente()
            if cliente is None:
                raise riot.ErrorRiot("Abre el cliente de LoL para ver el detalle: la app no guarda los datos de "
                                     "los demás jugadores, así que lo lee del cliente cada vez.", "cerrado")
            self.dd.listo.wait(20)  # nombres e íconos de campeones, objetos y hechizos
            partida = riot.detalle_partida(cliente, id_partida, self.dd)
            log.info("Perfil: detalle de una partida leído del cliente (%s, tu nota %s)", partida["cola"],
                     (partida["yo"] or {}).get("nota", "?"))
            return {"ok": True, "partida": partida}
        except riot.ErrorRiot as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # que un dato raro del cliente no rompa la app
            log.exception("Error al leer el detalle de una partida")
            return {"ok": False, "error": f"No pude leer la partida: {e}"}

    def _firma_perfil(self):
        """Lo que se ve del perfil, sin la hora de lectura: si no cambió, no hace falta repintar."""
        perfil = {k: v for k, v in (self.perfil or {}).items() if k != "actualizado"}
        return json.dumps([perfil, self._error_perfil, self._cliente_lol], sort_keys=True)

    def _vigilar_cliente_lol(self):
        """Mira cada 30 s si el cliente de LoL está abierto; si lo está, relee tu perfil cada 3 minutos
        (así entra la partida que acabas de terminar) o al empezar una partida."""
        while True:
            try:
                if self.ajustes["perfil_cliente"]:
                    abierto = riot.conectar_cliente() is not None
                    if abierto != self._cliente_visto:
                        self._cliente_visto = abierto
                        log.info("Cliente de LoL %s", "abierto" if abierto else "cerrado")
                    vencido = time.monotonic() - self._ultima_lectura >= RELECTURA_PERFIL_SEG
                    if abierto and (not self._lectura_ok or vencido or self._releer_perfil.is_set()):
                        self._releer_perfil.clear()
                        self.actualizar_perfil(silencioso=True)
                    elif not abierto and self._cliente_lol:
                        self._cliente_lol, self._lectura_ok = False, False
                        self.emitir("perfil", self.estado_perfil())
            except Exception:
                log.exception("Error al vigilar el cliente de LoL")
            self._releer_perfil.wait(REVISION_CLIENTE_SEG)

    def ajustes_guardados(self, antes):
        self.seleccion.despertar()  # se apaga, se enciende o se rearma con los ajustes nuevos
        if (self.ajustes["voz"], self.ajustes["voz_id"]) != (antes["voz"], antes["voz_id"]):
            threading.Thread(target=self.preparar_voz, daemon=True, name="voz-preparar").start()
        if self.ajustes["perfil_cliente"] != antes["perfil_cliente"]:
            if self.ajustes["perfil_cliente"]:
                self._lectura_ok = False
                self._releer_perfil.set()
            self.emitir("perfil", self.estado_perfil())
        if self.ajustes["parche_tarea"] != antes["parche_tarea"]:
            threading.Thread(target=self._asegurar_tarea, daemon=True, name="tarea").start()
        if self.ajustes["parche_opgg"] != antes["parche_opgg"]:
            if self.ajustes["parche_opgg"] and not (self.parche or {}).get("meta"):
                threading.Thread(target=self.actualizar_parche, args=("activaste los campeones de OP.GG",),
                                 daemon=True, name="parche-opgg").start()
            else:
                self.emitir("parche", self.estado_parche())

    def _al_empezar_partida(self):
        self.chat.reiniciar()
        if not self.motor.es_demo:
            self._releer_perfil.set()  # con la partida anterior incluida

    # -- reporte del final de la partida ----------------------------------------

    def _al_terminar_partida(self, entrada, paquete):
        """El motor avisa que terminó una partida real: arma el reporte en segundo plano."""
        if not self.ajustes["reporte"]:
            log.info("Reporte: no se crea (desactivado en Ajustes)")
            return
        if paquete["datos"]["segundos"] < MIN_SEG_REPORTE:
            log.info("Reporte: no se crea (la partida duró menos de %s minutos)", MIN_SEG_REPORTE // 60)
            return
        inicio = time.time() - paquete["datos"]["segundos"]
        threading.Thread(target=self._crear_reporte, args=(entrada["id"], paquete, inicio), daemon=True,
                         name="reporte").start()

    def _crear_reporte(self, rid, paquete, inicio):
        with self._reportes:
            try:
                log.info("Reporte %s: empezando", rid)
                self.emitir("reporte", {"id": rid, "estado": "preparando"})
                p = {**paquete, "fecha": datetime.now().isoformat(timespec="minutes"),
                     "meta_cs": self.ajustes["meta_cs"], "nota": self.ajustes["nota"], "version_dd": self.dd.version,
                     "extra": None, "hechos": None, "analisis": None, "error_ia": None, "modelo": None,
                     "enviado": None}
                p["extra"] = self._estadisticas_del_cliente(p["datos"], inicio)
                self._analizar(p)
                ruta = reporte.guardar(rid, p)
                log.info("Reporte %s: guardado en partidas/reportes/%s (%s)", rid, ruta.name,
                         "con análisis" if p["analisis"] is not None else f"sin análisis: {p['error_ia']}")
                self.emitir("historial", leer_historial())
                envio = self._enviar_si_toca(rid, p)
                self.emitir("reporte", {"id": rid, "estado": "listo", "analisis": p["analisis"] is not None,
                                        "error_ia": p["error_ia"], "envio": envio})
            except Exception as e:  # que un dato raro no deje el reporte "preparando" para siempre
                log.exception("Error al crear el reporte %s", rid)
                self.emitir("reporte", {"id": rid, "estado": "error", "error": f"No pude crear el reporte: {e}"})

    def _estadisticas_del_cliente(self, datos, inicio):
        """Daño, oro y guardianes de la partida, del historial del cliente de LoL. Espera un poco a que el
        cliente la sume; None si está cerrado, si la lectura del perfil está apagada o si no aparece."""
        if not self.ajustes["perfil_cliente"]:
            log.info("Reporte: sin estadísticas del cliente de LoL (la lectura del perfil está desactivada)")
            return None
        self.dd.listo.wait(20)
        empezo = time.monotonic()
        limite = empezo + ESPERA_HISTORIAL_SEG
        log.info("Reporte: esperando a que el cliente de LoL sume la partida a tu historial (hasta %s s)",
                 ESPERA_HISTORIAL_SEG)
        while True:
            cliente = riot.conectar_cliente()
            if cliente is not None:
                try:
                    extra = riot.detalle_partida_reciente(cliente, datos.get("icono"), inicio - 300, self.dd)
                    if extra:
                        log.info("Reporte: estadísticas del cliente encontradas tras %.0f s (cola: %s)",
                                 time.monotonic() - empezo, extra.get("cola"))
                        return extra
                except riot.ErrorRiot as e:
                    log.info("Reporte: el historial del cliente todavía no responde: %s", e)
                except Exception:
                    log.exception("Reporte: error al leer la partida del historial del cliente")
                    return None
            if time.monotonic() >= limite:
                log.info("Reporte: el cliente de LoL no mostró la partida en %s s; sigo sin sus estadísticas (%s)",
                         ESPERA_HISTORIAL_SEG, "cliente abierto" if cliente is not None else "cliente cerrado")
                return None
            time.sleep(SONDEO_HISTORIAL_SEG)

    def _analizar(self, p):
        """Pide a la IA el análisis de la partida; si no se puede, deja el motivo en p['error_ia']."""
        d = p["datos"]
        perfil = self.texto_perfil({"campeon": d.get("campeon"), "icono": d.get("icono")})
        p["hechos"] = reporte.hechos(d, p.get("extra"), p.get("consejos"), p.get("win"), p.get("nota"),
                                     p.get("meta_cs", 7.0), perfil)
        ia = self.obtener_ia()
        if ia is None:
            p["error_ia"] = ("Para el análisis con Claude falta tu API key de Anthropic; configúrala en Ajustes o "
                             "cambia a la IA local (gratis).")
            log.warning("Reporte: sin análisis: falta la API key de Claude")
            return
        try:
            p["analisis"], uso = ia.reporte(self.ajustes["esfuerzo_chat"], p["hechos"])
            p["modelo"], p["error_ia"] = uso.get("modelo") or ia.nombre, None
        except ErrorIA as e:
            p["error_ia"] = str(e)

    def _enviar_si_toca(self, rid, p):
        """Lo envía por correo si está activado. Devuelve None (desactivado) o {"ok", "error"/"correo"}."""
        if not self.ajustes["reporte_correo"]:
            log.info("Reporte %s: no se envía por correo (desactivado en Ajustes)", rid)
            return None
        return self._enviar_reporte(rid, p)

    def _enviar_reporte(self, rid, p):
        direccion, clave = self.ajustes["correo"], clave_correo()
        if not direccion or not clave:
            log.warning("Reporte %s: no se puede enviar: falta configurar el correo", rid)
            return {"ok": False, "error": "Falta configurar tu correo en Ajustes → Reporte de la partida."}
        try:
            correo.enviar(direccion, clave, reporte.asunto(p), reporte.texto(p), reporte.html(p))
        except correo.ErrorCorreo as e:
            log.warning("Reporte %s: no se pudo enviar por correo: %s", rid, e)
            return {"ok": False, "error": str(e)}
        p["enviado"] = datetime.now().isoformat(timespec="minutes")
        reporte.guardar(rid, p)
        log.info("Reporte %s: enviado por correo a %s con el asunto «%s»", rid, _dominio(direccion), reporte.asunto(p))
        return {"ok": True, "correo": direccion}

    def reintentar_reporte(self, rid):
        """Vuelve a pedir el análisis de un reporte guardado (si le falta) y lo envía si está activado."""
        p = reporte.cargar(rid)
        if p is None:
            return {"ok": False, "error": "No encuentro ese reporte."}
        log.info("Reporte %s: reintento pedido desde la interfaz", rid)
        with self._reportes:
            if p.get("analisis") is None:
                self._analizar(p)
            reporte.guardar(rid, p)
            envio = self._enviar_si_toca(rid, p)
        self.emitir("historial", leer_historial())
        return {"ok": p["analisis"] is not None, "error": p.get("error_ia"), "envio": envio}

    def enviar_reporte(self, rid):
        p = reporte.cargar(rid)
        if p is None:
            return {"ok": False, "error": "No encuentro ese reporte."}
        return self._enviar_reporte(rid, p)

    def estado_correo(self):
        return {"correo": self.ajustes["correo"], "clave": bool(clave_correo()), "puede_guardar": keyring is not None}

    def guardar_correo(self, direccion, clave):
        """Comprueba la dirección y la contraseña de aplicación iniciando sesión, y las guarda."""
        try:
            direccion = correo.normalizar(direccion)
            if not (clave or "").strip():
                if clave_correo() and direccion == self.ajustes["correo"]:
                    return {"ok": True, "estado": self.estado_correo()}  # nada nuevo que guardar
                return {"ok": False, "error": "Pega la contraseña de aplicación."}
            correo.comprobar(direccion, clave)
            guardar_clave_correo(correo.limpiar_clave(clave))
        except correo.ErrorCorreo as e:
            log.warning("Correo: no se guardó: %s", e)
            return {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("Correo: no pude guardar la contraseña en el Administrador de credenciales")
            return {"ok": False, "error": f"No pude guardar la contraseña en el Administrador de credenciales: {e}"}
        self.ajustes.actualizar({"correo": direccion})
        self.emitir("ajustes", self.ajustes.como_dict())
        log.info("Correo: cuenta %s comprobada; contraseña de aplicación guardada en el Administrador de "
                 "credenciales", _dominio(direccion))
        return {"ok": True, "estado": self.estado_correo()}

    def probar_correo(self):
        """Envía el último reporte guardado o, si no hay ninguno, un correo corto de prueba."""
        direccion, clave = self.ajustes["correo"], clave_correo()
        if not direccion or not clave:
            return {"ok": False, "error": "Primero guarda tu correo y la contraseña de aplicación."}
        log.info("Correo: prueba pedida desde Ajustes")
        ultimo = max(reporte.existentes(), default=None)
        if ultimo:
            r = self.enviar_reporte(ultimo)
            return {**r, "ultimo": True} if r["ok"] else r
        try:
            correo.enviar(direccion, clave, "LoL Coach · Correo de prueba",
                          "¡Listo! Al terminar cada partida te llegará aquí su reporte detallado: qué pasó, qué hiciste "
                          "bien y mal, y sugerencias para la próxima.")
        except correo.ErrorCorreo as e:
            log.warning("Correo: la prueba falló: %s", e)
            return {"ok": False, "error": str(e)}
        log.info("Correo: prueba enviada a %s", _dominio(direccion))
        return {"ok": True, "correo": direccion, "ultimo": False}

    def guardar_api_key(self, clave):
        clave = (clave or "").strip()
        if not clave:
            return {"ok": False, "error": "Pega tu API key."}
        aviso = None
        try:
            comprobar_acceso(crear_cliente(clave), self.ajustes["modelo"])
        except ErrorIA as e:
            if e.tipo == "credenciales":
                log.warning("API key de Claude rechazada: %s", e)
                return {"ok": False, "error": str(e)}
            aviso = f"La guardé, pero no pude comprobarla del todo: {e}"
        try:
            guardar_api_key(clave)
        except Exception as e:
            log.exception("No pude guardar la API key en el Administrador de credenciales")
            return {"ok": False, "error": f"No pude guardarla en el Administrador de credenciales: {e}"}
        log.info("API key de Claude guardada en el Administrador de credenciales%s", f" ({aviso})" if aviso else "")
        self.motor.reanudar_coach()
        return {"ok": True, "aviso": aviso, "api_key": estado_api_key()}


class Puente:
    """Métodos que la interfaz llama con window.pywebview.api.<método>(...).

    pywebview ejecuta cada llamada en su propio hilo, así que las lentas (chat, win conditions)
    no bloquean la ventana. Los atributos que empiezan con _ no se exponen a JavaScript.
    """

    def __init__(self, app):
        self._app = app

    def estado_inicial(self):
        return self._app.estado_inicial()

    def guardar_ajustes(self, cambios):
        antes = self._app.ajustes.como_dict()
        ajustes = self._app.ajustes.actualizar(cambios)
        diferencias = actividad.cambios(antes, ajustes)
        log.info("Ajustes guardados: %s", diferencias or "sin cambios")
        self._app.motor.reanudar_coach()
        self._app.ajustes_guardados(antes)
        return ajustes

    def guardar_api_key(self, clave):
        return self._app.guardar_api_key(clave)

    def borrar_api_key(self):
        borrar_api_key()
        log.info("API key de Claude quitada del Administrador de credenciales")
        return estado_api_key()

    def actualizar_perfil(self):
        log.info("Perfil: actualización pedida desde la interfaz")
        return self._app.actualizar_perfil()

    def detalle_partida(self, id_partida):
        return self._app.detalle_partida(id_partida)

    def registrar_error_interfaz(self, texto):
        """Errores de JavaScript de la ventana: también quedan en el log."""
        log.error("Error en la interfaz: %s", str(texto or "")[:2000])
        return True

    def probar_voz(self, voz_id, velocidad, largo="media"):
        return self._app.probar_voz(voz_id, velocidad, largo)

    def guardar_correo(self, direccion, clave):
        return self._app.guardar_correo(direccion, clave)

    def borrar_correo(self):
        borrar_clave_correo()
        log.info("Correo: contraseña de aplicación quitada del Administrador de credenciales")
        return self._app.estado_correo()

    def probar_correo(self):
        return self._app.probar_correo()

    def abrir_reporte(self, rid):
        try:
            ruta = reporte.ruta_html(rid)
        except ValueError:
            return {"ok": False, "error": "Ese reporte no existe."}
        if not ruta.exists():
            log.warning("Reporte %s: no se encontró el archivo al abrirlo", rid)
            return {"ok": False, "error": "No encuentro ese reporte; puede que lo hayas borrado de la carpeta."}
        log.info("Reporte %s: abierto en el navegador", rid)
        os.startfile(ruta)  # se abre en tu navegador
        return {"ok": True}

    def reintentar_reporte(self, rid):
        if not reporte.ID_VALIDO.match(rid or ""):
            return {"ok": False, "error": "Ese reporte no existe."}
        return self._app.reintentar_reporte(rid)

    def enviar_reporte(self, rid):
        if not reporte.ID_VALIDO.match(rid or ""):
            return {"ok": False, "error": "Ese reporte no existe."}
        log.info("Reporte %s: envío por correo pedido desde el Historial", rid)
        return self._app.enviar_reporte(rid)

    def enviar_chat(self, texto):
        return self._app.chat.enviar(texto)

    def limpiar_chat(self):
        self._app.chat.reiniciar()
        return True

    def generar_win_conditions(self):
        # Durante la selección de campeones (sin una partida en curso), las de la selección.
        if self._app.seleccion.activa and self._app.motor.estado not in ("en_partida", "demo"):
            return self._app.seleccion.generar("win")
        try:
            self._app.motor.generar_win()
        except ErrorIA as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def generar_consejo_seleccion(self):
        return self._app.seleccion.generar("consejo")

    def estado_local(self):
        return self._app.estado_local()

    def descargar_modelo(self, modelo):
        return self._app.descargar_modelo(modelo)

    def cargar_ejemplo(self):
        return self._cargar(EJEMPLO)

    def cargar_archivo(self):
        import webview
        rutas = self._app.ventana.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Partida guardada (*.json)", "Todos los archivos (*.*)"))
        if not rutas:
            return {"ok": False, "cancelado": True}
        return self._cargar(rutas[0])

    def _cargar(self, ruta):
        try:
            data = leer_json(ruta)
        except (OSError, ValueError) as e:
            log.warning("No se pudo cargar la partida de prueba %s: %s", ruta, e)
            return {"ok": False, "error": f"No pude cargar el archivo: {e}"}
        log.info("Cargando la partida de prueba %s", ruta)
        self._app.motor.cargar_demo(data)
        return {"ok": True}

    def salir_demo(self):
        log.info("Saliendo del modo de prueba")
        self._app.motor.salir_demo()
        return True

    def abrir_partidas(self):
        CARPETA_PARTIDAS.mkdir(parents=True, exist_ok=True)
        log.info("Abriendo la carpeta de registros")
        os.startfile(CARPETA_PARTIDAS)
        return True

    def actualizar_parche(self):
        return self._app.actualizar_parche("pedida desde la pestaña Parche")

    def abrir_enlace(self, url):
        de_riot = (isinstance(url, str) and url.startswith(PREFIJOS_PERMITIDOS) and len(url) < 400
                   and not re.search(r"[\s\"'<>]", url))
        if url in ENLACES_PERMITIDOS or de_riot:
            log.info("Abriendo en el navegador: %s", url)
            webbrowser.open(url)
        else:
            log.warning("Enlace no permitido, no se abre: %s", str(url)[:200])
        return True


def _si(valor):
    return "sí" if valor else "no"


def _dominio(direccion):
    """'tu correo de gmail.com': en el log no va la dirección completa."""
    return f"tu correo de {direccion.rsplit('@', 1)[-1]}" if direccion else "tu correo"


def configurar_log():
    return actividad.configurar(CARPETA_DATOS)


def mostrar_error(texto):
    """Con pythonw no hay consola: los errores de arranque se muestran en un cuadro de diálogo."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, texto, "LoL Coach", 0x10)
    else:
        print(texto, file=sys.stderr)


def otra_copia_abierta():
    """Si ya hay una LoL Coach abierta con esta misma carpeta de datos, la trae al frente y devuelve True.

    Un día se abrieron tres copias a la vez (varios clics mientras cargaba): las tres pedían cada consejo de la
    selección de campeones al modelo local, que tardaba el triple, y escribían el log tres veces.
    """
    if os.name != "nt":
        return False
    import ctypes
    import hashlib
    global _UNICA
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    carpeta = hashlib.sha1(str(CARPETA_DATOS.resolve()).lower().encode()).hexdigest()[:16]
    _UNICA = kernel32.CreateMutexW(None, False, f"LoLCoachUnica_{carpeta}")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    ventana = ctypes.windll.user32.FindWindowW(None, "LoL Coach")
    if ventana:
        ctypes.windll.user32.ShowWindow(ventana, 9)  # SW_RESTORE: si estaba minimizada
        ctypes.windll.user32.SetForegroundWindow(ventana)
    return True


def desinstalar(borrar_claves):
    """Lo corre el desinstalador antes de borrar el programa: quita la tarea programada (si es de esta copia) y,
    si lo pediste, tus claves del Administrador de credenciales de Windows. Devuelve el código de salida."""
    if CARPETA_DATOS.exists():  # sin crear la carpeta si nunca abriste la app
        actividad.configurar(CARPETA_DATOS, rotar=False)
    codigo = 0
    try:
        tarea.quitar_si_es_de_esta_copia()
    except tarea.ErrorTarea as e:
        log.warning("%s", e)
        codigo = 1
    if borrar_claves:
        borrar_api_key()
        borrar_clave_correo()
        log.info("Desinstalación: API key y contraseña del correo borradas del Administrador de credenciales")
    log.info("LoL Coach %s desinstalado", __version__)
    return codigo


def main():
    ap = argparse.ArgumentParser(description="LoL Coach: app de escritorio.")
    ap.add_argument("--demo", help="abrir con una partida guardada (allgamedata.json) cargada")
    ap.add_argument("--debug", action="store_true", help="abrir las herramientas de desarrollo")
    ap.add_argument("--actualizar-parche", action="store_true", help="solo actualizar el parche, sin ventana")
    ap.add_argument("--desinstalar", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--borrar-claves", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--posicion", help=argparse.SUPPRESS)  # "x,y" de la ventana, para las pruebas
    args = ap.parse_args()
    if args.actualizar_parche:
        import actualizar_parche
        return actualizar_parche.main()
    if args.desinstalar or args.borrar_claves:
        return desinstalar(args.borrar_claves)
    if not args.demo and otra_copia_abierta():
        return 0
    configurar_log()
    log.info("LoL Coach %s abierto%s%s", __version__, " (instalada)" if EMPAQUETADA else "",
             " (partida de prueba)" if args.demo else "")

    demo = None
    if args.demo:
        try:
            demo = leer_json(args.demo)
        except (OSError, ValueError) as e:
            mostrar_error(f"No pude cargar {args.demo}: {e}")
            return

    import webview  # se importa aquí para que un fallo de pywebview llegue a mostrar_error

    if os.name == "nt":  # agrupa la ventana en la barra de tareas con su propio ícono, no el de Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LoLCoach.App")
        if EMPAQUETADA:  # el instalador lo busca para pedirte que cierres la app antes de actualizarla
            global _MUTEX
            _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "LoLCoachApp")
    x = y = None
    if args.posicion:
        x, y = (int(v) for v in args.posicion.split(","))

    app = App(demo)

    def ddragon_listo():
        log.info("Data Dragon %s cargado (íconos, campeones y tienda)", app.dd.version)
        app.emitir("ddragon", {"version": app.dd.version})
        app.emitir("parche", app.estado_parche())  # ahora con íconos y nombres en español

    app.dd.cargar_en_segundo_plano(ddragon_listo)
    app.ventana = webview.create_window(
        "LoL Coach", url=str(RAIZ / "ui" / "index.html"), js_api=Puente(app),
        width=1440, height=900, x=x, y=y, min_size=(1120, 700), background_color="#0f1115", text_select=True,
    )
    app.ventana.events.closed += app.motor.detener
    webview.start(debug=args.debug, icon=str(RAIZ / "ui" / "icono.ico"))
    log.info("LoL Coach cerrado")


_MUTEX = None  # se queda abierto mientras la app esté abierta
_UNICA = None  # el de otra_copia_abierta(): que no se abra una segunda copia

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        detalle = traceback.format_exc()
        logging.getLogger("lolcoach").error("La app se cerró por un error:\n%s", detalle)
        mostrar_error(f"La app se cerró por un error. El detalle quedó en {CARPETA_DATOS / 'lolcoach.log'}.\n\n"
                      f"{detalle[-1500:]}")
