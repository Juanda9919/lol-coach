"""La build recomendada: el orden de objetos más jugado en OP.GG para tu campeón en tu línea, ajustado al equipo
enemigo, y qué te conviene comprar ahora con tu oro.

Riot no publica builds, así que salen de OP.GG: es la misma excepción aprobada que la lista de campeones por línea y
se apaga con el mismo interruptor (Ajustes → Parche). A OP.GG solo se le manda el campeón, la línea y el modo; nada
tuyo. La build solo se muestra (y la voz la dice): la app nunca la importa al cliente ni toca la tienda.
"""

import json
import logging
import threading
import time
from collections import Counter

from . import CARPETA_DATOS
from .parche import CLIENTE, ErrorParche, _LectorOpgg, _mcp

log = logging.getLogger(__name__)

CARPETA = CARPETA_DATOS / "builds"
VIGENCIA_SEG = 3 * 24 * 3600   # OP.GG la recalcula seguido, pero de un día para otro cambia poco
REINTENTO_SEG = 120            # tras un error, cuándo se vuelve a intentar
LINEA_OPGG = {"TOP": "top", "JUNGLE": "jungle", "MIDDLE": "mid", "BOTTOM": "adc", "UTILITY": "support"}
NOMBRE_LINEA = {"TOP": "Top", "JUNGLE": "Jungla", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Soporte"}
CAMPOS = ["data.core_items", "data.boots", "data.starter_items", "data.fourth_items", "data.fifth_items",
          "data.sixth_items"]
MAPAMUNDI = 3865               # el objeto de soporte: se compra al empezar y se mejora solo con la misión de oro
BOTAS_CONTRA = {"Armor": 3047, "SpellBlock": 3111}  # Punteras de acero revestidas y Botas de mercurio
MINIMO_EN_LINEA = 0.05         # con menos de esta parte de sus partidas en tu línea, se usa la de su línea principal
POCAS_PARTIDAS = 300           # con menos, la build de OP.GG es poco fiable (se avisa)
EMPIEZA_SEG = 90               # hasta aquí, sin objetos, toca comprar lo inicial


# ---------------------------------------------------------------------------
# OP.GG
# ---------------------------------------------------------------------------

def leer_build(texto):
    """{"nucleo": [ids], "botas": id o None, "inicial": [ids], "opciones": [[ids del 4.º], [5.º], [6.º]],
    "partidas": n} a partir de la respuesta de lol_get_champion_analysis."""
    texto = (texto or "").strip()
    if not texto:
        raise ErrorParche("OP.GG no tiene una build para ese campeón.")
    try:
        datos = json.loads(texto) if texto[:1] in "{[" else _LectorOpgg(texto).leer()
    except (ValueError, IndexError, KeyError, TypeError) as e:
        raise ErrorParche(f"No entendí la respuesta de OP.GG: {e}") from e
    d = datos.get("data") if isinstance(datos, dict) else None
    if not isinstance(d, dict):
        raise ErrorParche("OP.GG respondió sin la build.")

    def ids(x):
        return [i for i in ((x or {}).get("ids") or []) if isinstance(i, int)] if isinstance(x, dict) else []

    def partidas(x):
        return (x.get("play") or 0) if isinstance(x, dict) else 0

    nucleo, botas = ids(d.get("core_items")), ids(d.get("boots"))
    if not nucleo:
        raise ErrorParche("OP.GG no tiene una build para ese campeón en esa línea.")
    opciones = []
    for clave in ("fourth_items", "fifth_items", "sixth_items"):
        lista = d.get(clave) if isinstance(d.get(clave), list) else []
        opciones.append([i for o in lista for i in ids(o)][:3])
    return {"nucleo": nucleo, "botas": botas[0] if botas else None, "inicial": ids(d.get("starter_items")),
            "opciones": opciones,
            "partidas": max(partidas(d.get(k)) for k in ("core_items", "boots", "starter_items"))}


def bajar(campeon, linea, modo):
    """La build de OP.GG de un campeón (su id de Data Dragon, p. ej. 'MissFortune'). Lanza ErrorParche."""
    sesion = {}
    _mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "LoLCoach", "version": "1.0"}}, sesion, 1)
    _mcp("notifications/initialized", None, sesion)
    r = _mcp("tools/call", {"name": "lol_get_champion_analysis", "arguments": {
        "champion": campeon, "position": linea, "game_mode": modo, "lang": "en_US",
        "desired_output_fields": CAMPOS, "client_app": CLIENTE}}, sesion, 2)
    if not r or "error" in r:
        raise ErrorParche(f"OP.GG respondió con un error: {(r or {}).get('error', {}).get('message', 'sin respuesta')}")
    resultado = r.get("result") or {}
    texto = "\n".join(c.get("text", "") for c in resultado.get("content") or [] if c.get("type") == "text")
    if resultado.get("isError"):
        raise ErrorParche(f"OP.GG respondió con un error: {texto[:200]}")
    return leer_build(texto)


class Builds:
    """Baja las builds de OP.GG y las guarda (en memoria y en datos/builds), de a una y sin repetir pedidos."""

    def __init__(self, dd, activo, obtener_meta=None, carpeta=None):
        self._dd = dd
        self._activo = activo              # () -> bool: si OP.GG está permitido en los ajustes
        self._obtener_meta = obtener_meta or (lambda: None)
        self._carpeta = carpeta or CARPETA
        self._memoria = {}                 # (modo, campeón, línea) -> build
        self._errores = {}                 # clave -> (texto, time.monotonic())
        self._bloqueo = threading.Lock()
        self._red = threading.Lock()       # una descarga a la vez

    @property
    def activo(self):
        return bool(self._activo())

    def linea_para(self, campeon, linea):
        """(línea de la build, cambiada): la tuya, o la principal del campeón si casi nadie lo juega en la tuya
        (Leona en Mid: la build de Mid salía de 7 partidas y con objetos de tirador) o si no tienes línea."""
        meta = self._obtener_meta() or {}
        partidas = {}
        for pos, clave in LINEA_OPGG.items():
            for c in (meta.get("lineas") or {}).get(clave) or []:
                if self._dd.id_campeon(c.get("campeon")) == campeon:
                    partidas[pos] = c.get("partidas") or 0
        total = sum(partidas.values())
        if not total:
            return linea, False
        if linea and partidas.get(linea, 0) / total >= MINIMO_EN_LINEA:
            return linea, False
        principal = max(partidas, key=partidas.get)
        return principal, bool(linea) and principal != linea

    def error(self, campeon, linea, modo):
        e = self._errores.get((modo, campeon, linea or ""))
        return e[0] if e else None

    def guardada(self, campeon, linea, modo):
        """La build si ya está en memoria o en el disco (vigente), sin ir a la red; si no, None."""
        if not self.activo or not campeon:
            return None
        clave = (modo, campeon, linea or "")
        with self._bloqueo:
            if clave in self._memoria:
                return self._memoria[clave]
        build, vigente = self._de_disco(clave)
        if build is None or not vigente:
            return None
        with self._bloqueo:
            self._memoria[clave] = build
        return build

    def obtener(self, campeon, linea, modo):
        """La build en bruto, o None (OP.GG apagado, sin campeón o con error: ver error()). Puede tardar un
        segundo (red): llámala fuera del hilo de la interfaz. modo: 'ranked' o 'aram'."""
        if not self.activo or not campeon:
            return None
        clave = (modo, campeon, linea or "")
        with self._bloqueo:
            if clave in self._memoria:
                return self._memoria[clave]
        with self._red:
            with self._bloqueo:
                if clave in self._memoria:
                    return self._memoria[clave]
                e = self._errores.get(clave)
                if e and time.monotonic() - e[1] < REINTENTO_SEG:
                    return None
            guardada, vigente = self._de_disco(clave)
            build = guardada if vigente else None
            if build is None:
                try:
                    build = bajar(campeon, LINEA_OPGG.get(linea, "mid"), modo)
                    self._a_disco(clave, build)
                    log.info("Build de OP.GG: %s en %s (%s), %s partidas", campeon, linea or "sin línea", modo,
                             build["partidas"])
                except ErrorParche as e:
                    log.warning("Build de OP.GG de %s en %s (%s): %s", campeon, linea or "sin línea", modo, e)
                    if guardada is None:
                        with self._bloqueo:
                            self._errores[clave] = (str(e), time.monotonic())
                        return None
                    build = guardada  # mejor la de hace unos días que ninguna
            with self._bloqueo:
                self._memoria[clave] = build
                self._errores.pop(clave, None)
            return build

    def _ruta(self, clave):
        modo, campeon, linea = clave
        return self._carpeta / f"{modo}_{campeon}_{linea or 'sin'}.json".lower()

    def _de_disco(self, clave):
        """(build guardada o None, si sigue vigente: del mismo parche y de los últimos días)."""
        try:
            d = json.loads(self._ruta(clave).read_text(encoding="utf-8"))
            build = d["build"]
            vigente = d.get("version") == self._dd.version and time.time() - d.get("bajada", 0) < VIGENCIA_SEG
            return build, vigente
        except (OSError, ValueError, KeyError, TypeError):
            return None, False

    def _a_disco(self, clave, build):
        try:
            self._carpeta.mkdir(parents=True, exist_ok=True)
            ruta = self._ruta(clave)
            temporal = ruta.with_suffix(".tmp")
            temporal.write_text(json.dumps({"version": self._dd.version, "bajada": time.time(), "build": build}),
                                encoding="utf-8")
            temporal.replace(ruta)
        except OSError as e:
            log.warning("No pude guardar la build en %s: %s", self._carpeta, e)


# ---------------------------------------------------------------------------
# El plan: el orden de compra, ajustado al equipo enemigo
# ---------------------------------------------------------------------------

def defensa_contra(enemigos, dd):
    """('Armor' o 'SpellBlock' si un tipo de daño domina en el equipo enemigo, o None; la razón en palabras).
    enemigos: ids o nombres internos de los campeones (los tanques no cuentan: pegan poco)."""
    enemigos = list(enemigos)
    fisicos = magicos = 0
    for e in enemigos:
        if dd.es_tanque(e):
            continue
        tipo = dd.tipo_dano(e)
        fisicos += tipo == "físico"
        magicos += tipo == "mágico"
    total = len(enemigos)
    if fisicos >= magicos + 2:
        return "Armor", f"{fisicos} de los {total} enemigos hacen daño físico"
    if magicos >= fisicos + 2:
        return "SpellBlock", f"{magicos} de los {total} enemigos hacen daño mágico"
    return None, None


def armar_plan(build, dd, campeon, linea, enemigos=(), modo="ranked", linea_build=None, cambio_linea=False):
    """El orden de compra para mostrar y seguir: lo inicial, las botas detrás del primer objeto, el núcleo de OP.GG y
    los objetos 4.º y 5.º (o los que quepan), cambiando botas y opciones por defensas si el daño enemigo es de un tipo.

    linea: tu línea en esta partida ('UTILITY'...); linea_build: la de la build (otra si casi nadie te juega en la
    tuya). Devuelve {"pasos": [{"id", "tipo", "alternativas"}], "inicial": [ids], "cambios": [textos], ...}.
    """
    def existe(i):
        return dd.nombre_objeto(i) is not None

    nombre = dd.nombre_objeto
    defensa, razon = defensa_contra(enemigos, dd)
    cambios = []
    botas = build.get("botas")
    if botas and not existe(botas):
        botas = None
    if botas and defensa and botas in BOTAS_CONTRA.values() and botas != BOTAS_CONTRA[defensa]:
        nuevas = BOTAS_CONTRA[defensa]
        cambios.append(f"{nombre(nuevas)} en vez de {nombre(botas)}: {razon}.")
        botas = nuevas
    nucleo = [i for i in build.get("nucleo") or [] if existe(i) and not dd.es_botas_mejoradas(i)]
    pasos = []
    for k, i in enumerate(nucleo):
        pasos.append({"id": i, "tipo": "nucleo", "alternativas": []})
        if k == 0 and botas:
            pasos.append({"id": botas, "tipo": "botas", "alternativas": []})
    if not nucleo and botas:
        pasos.append({"id": botas, "tipo": "botas", "alternativas": []})

    # 6 espacios: las botas y, en jungla y soporte, la mascota o el objeto de soporte ocupan uno cada uno.
    aram = modo == "aram"
    espacios = 6 - (1 if botas else 0) - (1 if not aram and (linea_build or linea) in ("JUNGLE", "UTILITY") else 0)
    usados = {p["id"] for p in pasos}
    for opciones in build.get("opciones") or []:
        if len(pasos) - (1 if botas else 0) >= espacios:
            break
        libres = [i for i in opciones if i not in usados and existe(i) and not dd.es_botas_mejoradas(i)]
        if not libres:
            continue
        elegido = libres[0]
        if defensa:
            contra = next((i for i in libres if defensa in dd.etiquetas_objeto(i)), None)
            if contra and contra != elegido:
                cambios.append(f"{nombre(contra)} en vez de {nombre(elegido)}: {razon}.")
                elegido = contra
        usados.add(elegido)
        pasos.append({"id": elegido, "tipo": "opcion", "alternativas": [i for i in libres if i != elegido][:2]})

    for p in pasos:  # una alternativa que terminó siendo otro paso ya no es alternativa
        p["alternativas"] = [i for i in p["alternativas"] if i not in usados]
    inicial = [i for i in build.get("inicial") or [] if existe(i)]
    if not aram and (linea_build or linea) == "UTILITY" and MAPAMUNDI not in inicial and existe(MAPAMUNDI):
        inicial.insert(0, MAPAMUNDI)  # OP.GG no lo cuenta, pero todo soporte empieza con él
    return {"campeon": campeon, "nombre_campeon": dd.nombre_es(campeon) or dd.nombre_campeon(campeon) or campeon,
            "linea": linea, "linea_build": linea_build or linea, "cambio_linea": cambio_linea, "modo": modo,
            "pasos": pasos, "inicial": inicial, "cambios": cambios,
            "pocas": (build.get("partidas") or 0) < POCAS_PARTIDAS}


def con_cantidad(nombre, n):
    """'2 Pociones de Vida': el plural de la primera palabra (Poción → Pociones, Galleta → Galletas)."""
    if n <= 1 or not nombre:
        return nombre or ""
    primera, _, resto = nombre.partition(" ")
    sin_tilde = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u"}
    if primera[-1:].lower() in "aeiou":
        primera += "s"
    elif primera[-2:-1].lower() in sin_tilde:  # Poción → Pociones
        primera = primera[:-2] + sin_tilde[primera[-2].lower()] + primera[-1] + "es"
    else:
        primera += "es"
    return f"{n} {primera}{' ' + resto if resto else ''}"


def _agrupar(ids, dd, llevo=None):
    """[{"id", "nombre", "cantidad", "hecho"}] juntando repetidos ('Poción de vida ×2')."""
    salida = []
    for i, n in Counter(ids).items():
        salida.append({"id": i, "nombre": dd.nombre_objeto(i), "cantidad": n,
                       "hecho": bool(llevo) and llevo[i] > 0})
    return salida


def publico(plan, dd):
    """El plan para la interfaz, sin progreso (en la selección de campeones)."""
    return {
        "fuente": "OP.GG", "campeon": plan["nombre_campeon"], "linea": NOMBRE_LINEA.get(plan["linea_build"]),
        "linea_tuya": NOMBRE_LINEA.get(plan["linea"]), "cambio_linea": plan["cambio_linea"], "pocas": plan["pocas"],
        "aram": plan["modo"] == "aram", "inicial": _agrupar(plan["inicial"], dd),
        "pasos": [{"id": p["id"], "nombre": dd.nombre_objeto(p["id"]), "tipo": p["tipo"], "costo": dd.precio(p["id"]),
                   "hecho": False, "alternativas": [{"id": a, "nombre": dd.nombre_objeto(a)} for a in p["alternativas"]]}
                  for p in plan["pasos"]],
        "cambios": plan["cambios"], "siguiente": 0 if plan["pasos"] else None,
    }


def progreso(plan, mis_objetos, oro, dd, segundos=None):
    """El plan con lo que ya tienes marcado, el siguiente objeto y qué comprar ahora con tu oro.

    mis_objetos: ids de lo que llevas (sin el trinket). Un paso cuenta como hecho si tienes ese objeto o una de sus
    alternativas (y las botas, con cualquier botas mejoradas)."""
    llevo = Counter()
    for i in mis_objetos or []:
        try:
            if dd.nombre_objeto(int(i)) is not None:
                llevo[int(i)] += 1
        except (TypeError, ValueError):
            continue
    b = publico(plan, dd)
    libres = Counter(llevo)  # lo que queda después de contar los pasos hechos: componentes y demás
    for p, paso in zip(plan["pasos"], b["pasos"]):
        if p["tipo"] == "botas":
            hechas = next((i for i in libres if dd.es_botas_mejoradas(i) and libres[i] > 0), None)
            if hechas is not None:
                libres[hechas] -= 1
                paso["hecho"] = True
            continue
        for i in [p["id"]] + p["alternativas"]:
            if libres[i] > 0:
                libres[i] -= 1
                paso["hecho"] = True
                if i != p["id"]:
                    paso["con"] = dd.nombre_objeto(i)  # hiciste una de las alternativas
                break
    b["inicial"] = _agrupar(plan["inicial"], dd, llevo)
    sig = next((k for k, p in enumerate(b["pasos"]) if not p["hecho"]), None)
    b["siguiente"] = sig
    b["hechos"] = sum(p["hecho"] for p in b["pasos"])
    b["oro"] = int(oro or 0)
    b["empezando"] = not llevo and (segundos is None or segundos < EMPIEZA_SEG) and bool(plan["inicial"])
    b["ahora"], b["ahora_completo"], b["le_falta"] = [], False, None
    if b["empezando"]:
        b["ahora"] = [{"id": o["id"], "nombre": o["nombre"], "costo": (dd.precio(o["id"]) or 0) * o["cantidad"],
                       "cantidad": o["cantidad"]} for o in b["inicial"]]
    elif sig is not None:
        compras, le_falta = dd.para_comprar(b["pasos"][sig]["id"], libres, b["oro"])
        b["le_falta"] = le_falta
        b["ahora_completo"] = bool(compras) and compras[0][0] == b["pasos"][sig]["id"]
        b["ahora"] = [{"id": i, "nombre": dd.nombre_objeto(i), "costo": c, "cantidad": 1} for i, c in compras]
    b["lleno"] = sum(llevo.values()) >= 6
    return b
