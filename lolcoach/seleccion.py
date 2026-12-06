"""Ayuda en la selección de campeones, leída del cliente de LoL abierto (su API local, la misma del perfil).

Mientras eliges campeón, la app relee cada 2 segundos la sesión de la selección, solo para leer, y se queda
únicamente con los campeones: el tuyo, los de tu equipo, los que el equipo rival ya fijó y los baneos, más las
posiciones y los hechizos de tu equipo. Los nombres, Riot IDs y demás datos de los jugadores se descartan en
limpiar() en cuanto llegan, y nada de la selección se guarda en disco.

Con eso se arma:
- tus números con el campeón que elegiste: tus últimas partidas (del perfil) y tu maestría (datos de tu cuenta);
- tu rival de línea probable, solo el campeón. El cliente no dice qué línea juega cada rival: se estima con las
  partidas por línea de la lista de OP.GG del parche (o con la clase del campeón si no hay lista);
- consejos de la IA para ese enfrentamiento, en cuanto tu campeón está fijado y se sabe quién es el rival;
- las win conditions, cuando ya se ven los 10 campeones. Si la partida que empieza tiene esos mismos 10, el motor
  las usa en vez de pedirlas otra vez (win_para_partida).
"""

import itertools
import json
import logging
import threading
import time

from . import riot
from .analisis import Contexto, nombre_interno, texto_definitivas, texto_habilidades
from .build import armar_plan, publico as build_publico
from .prompts import ErrorIA, corregir_habilidades, corregir_juega_a

log = logging.getLogger(__name__)

SONDEO_SEG = 2             # durante la selección, cada cuánto se relee
SONDEO_CLIENTE_SEG = 3     # con el cliente abierto, cada cuánto se mira si empezó una selección
SONDEO_PARTIDA_SEG = 15    # durante la partida
SONDEO_CERRADO_SEG = 10    # con el cliente cerrado o la ayuda apagada
PROB_RIVAL = 0.35          # desde qué probabilidad se muestra un campeón como tu rival de línea
PROB_RIVAL_AUTO = 0.6      # y desde cuál se piden los consejos sin esperar a que elijan todos
VIGENCIA_WIN_SEG = 900     # las win conditions de la selección sirven para la partida que empieza después
ESPERA_WIN_SEG = 90        # al empezar la partida, cuánto se espera a las que todavía se están generando
ALCANCE_MELEE = 250        # hasta este alcance de ataque, cuerpo a cuerpo

FASES_PARTIDA = {"GameStart", "InProgress", "Reconnect", "WaitingForStats", "PreEndOfGame", "EndOfGame"}
LINEAS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
NOMBRE_LINEA = riot.POSICIONES
POSICIONES_LCU = {"top": "TOP", "jungle": "JUNGLE", "middle": "MIDDLE", "bottom": "BOTTOM", "utility": "UTILITY"}
LINEA_OPGG = {"TOP": "top", "JUNGLE": "jungle", "MIDDLE": "mid", "BOTTOM": "adc", "UTILITY": "support"}
LINEA_DE_CLASE = {"Marksman": "BOTTOM", "Support": "UTILITY", "Mage": "MIDDLE", "Assassin": "MIDDLE",
                  "Fighter": "TOP", "Tank": "TOP"}
CLASES = {"Fighter": "luchador", "Tank": "tanque", "Mage": "mago", "Assassin": "asesino", "Marksman": "tirador",
          "Support": "soporte"}
TIERS = {1: "OP", 2: "Fuerte", 3: "Bueno", 4: "Normal", 5: "Débil"}
FASES = {"PLANNING": "Declarando campeones", "BAN_PICK": "Baneos y elecciones", "FINALIZATION": "Últimos segundos",
         "GAME_STARTING": "Empieza la partida"}
COLAS_DRAFT = {400, 420, 440, 700}  # reclutamiento: los rivales se ven en cuanto fijan
COLAS_ARAM = {450, 720, 2400}
MAPA_GRIETA, MAPA_ARAM = 11, 12


# ---------------------------------------------------------------------------
# Lectura de la sesión
# ---------------------------------------------------------------------------

def _entero(valor):
    try:
        return max(0, int(valor or 0))
    except (TypeError, ValueError):
        return 0


def limpiar(sesion):
    """Lo único que la app usa de la sesión del cliente: campeones, posiciones, hechizos y baneos de cada lado, y
    el reloj. Todo lo que identifica a un jugador (nombre, Riot ID, puuid, ids de invocador) se queda fuera."""
    sesion = sesion if isinstance(sesion, dict) else {}
    acciones = [a for grupo in sesion.get("actions") or [] if isinstance(grupo, list)
                for a in grupo if isinstance(a, dict)]
    elecciones = [a for a in acciones if a.get("type") == "pick"]
    con_eleccion = {a.get("actorCellId") for a in elecciones}
    fijados = {a.get("actorCellId") for a in elecciones if a.get("completed")}

    def jugador(p, aliado):
        celda, campeon = p.get("cellId"), _entero(p.get("championId"))
        # Lo que un compañero (o tú) declaró antes de su turno, en la fase de planificación.
        intencion = _entero(p.get("championPickIntent")) if aliado and not campeon else 0
        return {
            "celda": celda,
            "campeon": campeon or intencion,
            # Sin turnos de elección (ARAM) el campeón que tienes ya es el tuyo.
            "fijado": bool(campeon) and (celda in fijados or celda not in con_eleccion),
            "posicion": POSICIONES_LCU.get(str(p.get("assignedPosition") or "").lower(), ""),
            "hechizos": [_entero(p.get("spell1Id")), _entero(p.get("spell2Id"))] if aliado else [],
        }

    baneos = {"aliados": [], "enemigos": []}
    for a in acciones:
        if a.get("type") == "ban" and a.get("completed") and _entero(a.get("championId")):
            baneos["aliados" if a.get("isAllyAction") else "enemigos"].append(_entero(a.get("championId")))
    if not baneos["aliados"] and not baneos["enemigos"]:  # algunas colas los dan solo aquí
        b = sesion.get("bans") or {}
        baneos = {"aliados": [_entero(x) for x in b.get("myTeamBans") or [] if _entero(x)],
                  "enemigos": [_entero(x) for x in b.get("theirTeamBans") or [] if _entero(x)]}
    reloj = sesion.get("timer") or {}
    restante = reloj.get("adjustedTimeLeftInPhase")
    return {
        "celda_yo": sesion.get("localPlayerCellId"),
        "aliados": [jugador(p, True) for p in sesion.get("myTeam") or [] if isinstance(p, dict)],
        "enemigos": [jugador(p, False) for p in sesion.get("theirTeam") or [] if isinstance(p, dict)],
        "baneos": baneos,
        "turnos_rivales": any(a.get("isAllyAction") is False for a in elecciones),
        "fase": reloj.get("phase") if isinstance(reloj.get("phase"), str) else None,
        "restante": None if reloj.get("isInfinite") or not isinstance(restante, (int, float))
        else max(0, round(restante / 1000)),
    }


def modo_de(cola, mapa, modo_juego, hay_posiciones=False):
    """"grieta" (hay líneas), "aram" (un solo carril) u "otro" (Arena y demás: sin líneas ni win conditions)."""
    modo_juego = (modo_juego or "").upper()
    if mapa == MAPA_ARAM or cola in COLAS_ARAM or modo_juego in ("ARAM", "KIWI"):
        return "aram"
    if mapa == MAPA_GRIETA or (mapa is None and hay_posiciones):
        return "grieta"
    return "otro"


# ---------------------------------------------------------------------------
# Líneas de los rivales
# ---------------------------------------------------------------------------

def indice_lineas(meta, dd):
    """{id de Data Dragon: {línea: {tier, puesto, victorias, partidas, total}}} con la lista de OP.GG del parche."""
    indice = {}
    for linea, clave in LINEA_OPGG.items():
        lista = ((meta or {}).get("lineas") or {}).get(clave) or []
        for c in lista:
            ident = dd.id_campeon(c.get("campeon"))
            if ident:
                indice.setdefault(ident, {})[linea] = {
                    "tier": c.get("tier"), "puesto": c.get("puesto"), "victorias": c.get("victorias"),
                    "eleccion": c.get("eleccion"), "partidas": c.get("partidas") or 0, "total": len(lista),
                    "linea": NOMBRE_LINEA[linea]}
    return indice


def probabilidades(ident, indice, dd):
    """Qué tan probable es que un campeón juegue cada línea: por sus partidas en cada una según OP.GG o, si no está
    en la lista, por su clase de Data Dragon."""
    pesos = {linea: float(x.get("partidas") or 0) for linea, x in (indice.get(ident) or {}).items()}
    if not sum(pesos.values()):
        pesos = dict.fromkeys(LINEAS, 0.3)
        for i, etiqueta in enumerate(dd.etiquetas(ident)[:2]):
            if etiqueta in LINEA_DE_CLASE:
                pesos[LINEA_DE_CLASE[etiqueta]] += 3 if i == 0 else 1
    total = sum(pesos.values())
    # Un mínimo en cada línea: siempre hay quien juega un campeón fuera de su sitio.
    return {linea: 0.97 * pesos.get(linea, 0) / total + 0.006 for linea in LINEAS}


def repartir_lineas(probs, libres=LINEAS):
    """Reparte las líneas libres entre campeones (una distinta para cada uno) probando todas las combinaciones (120
    como mucho). Devuelve la línea más probable de cada uno y, para cada uno, la probabilidad de cada línea."""
    libres = list(libres)
    n = min(len(probs), len(libres))
    if not n:
        return [""] * len(probs), [{} for _ in probs]
    marginal = [dict.fromkeys(libres, 0.0) for _ in range(n)]
    mejor, peso_mejor, total = None, -1.0, 0.0
    for combinacion in itertools.permutations(libres, n):
        peso = 1.0
        for p, linea in zip(probs, combinacion):
            peso *= p[linea]
        total += peso
        for m, linea in zip(marginal, combinacion):
            m[linea] += peso
        if peso > peso_mejor:
            mejor, peso_mejor = combinacion, peso
    sobran = len(probs) - n
    return (list(mejor) + [""] * sobran,
            [{linea: v / total for linea, v in m.items()} for m in marginal] + [{} for _ in range(sobran)])


# ---------------------------------------------------------------------------
# Textos
# ---------------------------------------------------------------------------

def _campeon(numero, dd):
    """{"num", "id", "nombre"} de un campeón a partir de su número de Riot, o None si no hay o no se conoce."""
    r = dd.campeon_por_numero(numero) if numero else None
    if not r:
        return None
    nombre, ident = r
    return {"num": numero, "id": ident, "nombre": dd.nombre_es(ident) or nombre}


def _ficha(ident, dd):
    """Clases, tipo de daño y alcance de un campeón (de Data Dragon)."""
    alcance = dd.alcance(ident)
    return {"clases": [CLASES.get(e, e.lower()) for e in dd.etiquetas(ident)],
            "dano": None if dd.es_tanque(ident) else dd.tipo_dano(ident),  # en los tanques no se refleja bien
            "alcance": alcance, "distancia": None if alcance is None else alcance > ALCANCE_MELEE}


def _y(lista):
    lista = [x for x in lista if x]
    return " y ".join([", ".join(lista[:-1]), lista[-1]]) if len(lista) > 1 else "".join(lista)


def describir(c):
    """'Garen (luchador y tanque; cuerpo a cuerpo, alcance 175)' para la IA."""
    partes = [_y(c.get("clases") or [])]
    if c.get("dano"):
        partes.append(f"daño {c['dano']}")
    if c.get("alcance"):
        partes.append(f"{'a distancia' if c['distancia'] else 'cuerpo a cuerpo'}, alcance {c['alcance']}")
    partes = [p for p in partes if p]
    return f"{c['nombre']} ({'; '.join(partes)})" if partes else c["nombre"]


def _pct(x):
    return f"{x * 100:.1f} %".replace(".", ",")


def _kda(x):
    return f"{x:.1f}".replace(".", ",")


def hechos_enfrentamiento(cola, linea, yo, rival, otros, numeros, nota):
    """Los HECHOS para pedir los consejos de la línea. otros: [(rótulo, campeón)] de la misma zona del mapa."""
    l = ["HECHOS (calculados por la app; la partida todavía no empezó):", f"- Modo: {cola}."]
    hechizos = _y(yo.get("hechizos_nombres") or [])
    l.append(f"- Tu campeón: {describir(yo)}, en {NOMBRE_LINEA[linea]}."
             + (f" Tus hechizos: {hechizos}." if hechizos else ""))
    if linea == "JUNGLE":
        l.append("- Eres el jungla de tu equipo: habla de tu ruta, de a qué línea ganquear, de cuándo invadir y de "
                 "cómo cruzarte con el jungla rival, no de oleadas.")
    if rival:
        quien = "El jungla rival probable" if linea == "JUNGLE" else "Tu rival de línea probable"
        l.append(f"- {quien} (estimado por la app): {describir(rival)}.")
        if yo.get("alcance") and rival.get("alcance"):
            dif = rival["alcance"] - yo["alcance"]
            if dif > 50:
                l.append(f"- {rival['nombre']} pega desde más lejos que tú ({dif} más de alcance).")
            elif dif < -50:
                l.append(f"- Tú pegas desde más lejos que {rival['nombre']} ({-dif} más de alcance).")
            else:
                l.append(f"- Tú y {rival['nombre']} tienen un alcance parecido.")
    else:
        l.append("- Todavía no se sabe quién es tu rival de línea: da un plan para tu campeón contra cualquiera.")
    for rotulo, c in otros:
        l.append(f"- {rotulo}: {describir(c)}.")
    if linea in ("BOTTOM", "UTILITY"):
        companero = next((c for r, c in otros if "(aliado)" in r and r.startswith(("Tu soporte", "Tu tirador"))), None)
        otro = next((c for r, c in otros if r.startswith(("Soporte enemigo", "Tirador enemigo"))), None)
        if companero and rival and otro:
            l.append(f"- La línea de abajo es de 2 contra 2: tú y {companero['nombre']} contra {rival['nombre']} y "
                     f"{otro['nombre']} (estimado). Habla de cómo pelean los dos juntos.")
    m_yo, m_rival = (numeros or {}).get("meta"), (rival or {}).get("meta")
    if m_yo or m_rival:
        partes = [f"{c['nombre']} es tier {m['tier']} ({TIERS.get(m['tier'], '?')}) con {_pct(m['victorias'])} de "
                  "victorias" for c, m in ((yo, m_yo), (rival, m_rival)) if m and m.get("victorias") is not None]
        if partes:
            l.append(f"- Según OP.GG en este parche, en {NOMBRE_LINEA[linea]}: " + "; ".join(partes) + ".")
    if numeros and numeros.get("perfil"):
        if numeros["partidas"]:
            l.append(f"- Con {yo['nombre']} jugaste {numeros['partidas']} de tus últimas {numeros['de']} partidas y "
                     f"ganaste {numeros['victorias']} (KDA {_kda(numeros['kda'])}).")
        else:
            l.append(f"- No jugaste {yo['nombre']} en tus últimas {numeros['de']} partidas.")
    if numeros and numeros.get("maestria"):
        l.append(f"- Tu maestría con {yo['nombre']}: nivel {numeros['maestria']['nivel']}.")
    if nota:
        l.append(f"- Lo que quieres trabajar: {nota}")
    return "\n".join(l)


def texto_composiciones(cola, modo, yo, aliados, enemigos, dd):
    """Las composiciones como las arma analisis.composiciones() en la partida, para pedir las win conditions."""
    def desc(c, estimada=False):
        clases = "/".join(dd.etiquetas(c["id"]))
        dano = None if dd.es_tanque(c["id"]) else dd.tipo_dano(c["id"])
        pos = NOMBRE_LINEA.get(c.get("posicion"), "")
        if pos and (estimada or c.get("posicion_estimada")):
            pos = f"probablemente {pos}"
        hechizos = "/".join(c.get("hechizos_nombres") or [])
        datos = "; ".join(x for x in (pos if modo == "grieta" else "",
                                      ", ".join(x for x in (clases, f"daño {dano}" if dano else "") if x),
                                      f"hechizos {hechizos}" if hechizos else "") if x)
        return f"{c['nombre']} ({datos})" if datos else c["nombre"]

    l = [f"Modo {cola} | selección de campeones (la partida todavía no empezó)"]
    if modo == "aram":
        l.append("Es ARAM: una sola línea y peleas de 5 contra 5, sin jungla, dragones ni Barón. Analiza las "
                 "peleas en equipo (iniciación, alcance, poke, aguante), no las líneas ni los objetivos de la Grieta.")
    l.append(f"El jugador: {desc(yo)}")
    # Sin repetir al jugador en la lista de su equipo: el modelo local creía que había dos.
    companeros = [c for c in aliados if c is not yo]
    n = len(companeros)
    l.append(f"Su equipo ({'su compañero' if n == 1 else f'sus {n} compañeros'}):")
    l.extend("  " + desc(c) for c in companeros)
    l.append("Equipo enemigo:")
    l.extend("  " + desc(c, estimada=True) for c in enemigos)
    return "\n".join(l)


def clave_partida(data, dd):
    """Los campeones de cada equipo de una partida en vivo, para compararlos con los de la selección."""
    c = Contexto(data)
    if not c.yo:
        return None

    def ident(p):
        interno = nombre_interno(p)
        return dd.id_campeon(interno) or interno

    return tuple(sorted(ident(p) for p in [c.yo] + c.aliados)), tuple(sorted(ident(p) for p in c.enemigos))


def _corregir(datos, habilidades, enemigos):
    """Los consejos del enfrentamiento con la letra de cada habilidad corregida ("su W, Espiral Enredadiza" es la
    E) y sin "juega a <enemigo>" (ver prompts.corregir_habilidades)."""
    def corregir(texto):
        return corregir_juega_a(corregir_habilidades(texto, habilidades), enemigos)

    corregidos = {"resumen": corregir(datos["resumen"]), "primeros_niveles": corregir(datos["primeros_niveles"]),
                  "como_ganarle": [corregir(x) for x in datos["como_ganarle"]],
                  "cuidado_con": [corregir(x) for x in datos["cuidado_con"]]}
    for clave, valor in corregidos.items():
        if valor != datos[clave]:
            log.info("Selección de campeones: corregí la letra de una habilidad o «juega a» en %s", clave)
    return {**datos, **corregidos}


# ---------------------------------------------------------------------------
# La ayuda
# ---------------------------------------------------------------------------

class AyudaSeleccion:
    """Vigila la selección de campeones, arma lo que muestra la interfaz (evento "seleccion") y pide a la IA los
    consejos de la línea y las win conditions, de a uno."""

    def __init__(self, emitir, ajustes, obtener_ia, dd, obtener_perfil, obtener_meta, builds=None):
        self._emitir = emitir
        self._ajustes = ajustes
        self._obtener_ia = obtener_ia          # una ia.IA, o None si falta la API key de Claude
        self._dd = dd
        self._obtener_perfil = obtener_perfil  # tu perfil (dict) o None si está desactivado
        self._obtener_meta = obtener_meta      # la lista de OP.GG del parche, o None
        self._builds = builds                  # build.Builds: la build de OP.GG de tu campeón (None: sin build)
        self._bajando_build = set()            # las builds que se están bajando en otro hilo
        self._bloqueo = threading.RLock()
        self._despertar = threading.Event()
        self.activa = False
        self._datos = None          # la última lectura de la sesión, ya limpia
        self._cola = None           # {"id", "nombre", "modo"}
        self._maestria = {}         # número de campeón -> (nivel, puntos): tu maestría
        self._publico = {"activa": False}
        self._firma = None
        self._resultados = {"consejo": {}, "win": {}}  # clave -> (datos, momento)
        self._errores = {"consejo": {}, "win": {}}     # clave -> texto
        self._pendientes = []       # [(tipo, clave, texto, extra)]
        self._en_curso = None       # (tipo, clave) de lo que se le está pidiendo a la IA
        self._trabajando = False
        self._ultima_fase = None

    # -- vigilancia ------------------------------------------------------------

    def despertar(self):
        self._despertar.set()

    def vigilar(self):
        """Bucle del hilo: cada 2 s durante la selección; más espaciado fuera de ella."""
        while True:
            try:
                espera = self._paso()
            except Exception:
                log.exception("Error al leer la selección de campeones")
                espera = SONDEO_CLIENTE_SEG
            self._despertar.wait(espera)
            self._despertar.clear()

    def _paso(self):
        if not (self._ajustes["perfil_cliente"] and self._ajustes["seleccion"]):
            self._terminar("la ayuda está desactivada")
            return SONDEO_CERRADO_SEG
        cliente = riot.conectar_cliente()
        if cliente is None:
            self._terminar("se cerró el cliente")
            return SONDEO_CERRADO_SEG
        try:
            fase = cliente.fase()
            sesion = cliente.seleccion() if fase == "ChampSelect" else None
        except riot.ErrorRiot as e:
            self._terminar("el cliente no responde" if e.tipo == "cerrado" else str(e))
            return SONDEO_CERRADO_SEG
        if fase != self._ultima_fase:
            log.debug("Cliente de LoL: %s → %s", self._ultima_fase, fase)
            self._ultima_fase = fase
        if fase == "ChampSelect" and not sesion:
            return SONDEO_SEG  # recién empieza: la sesión aparece en un momento
        if not sesion:
            partida = fase in FASES_PARTIDA
            self._terminar("empezó la partida" if partida else "se cerró la selección", partida)
            return SONDEO_PARTIDA_SEG if partida else SONDEO_CLIENTE_SEG
        datos = limpiar(sesion)
        with self._bloqueo:
            if not self.activa:
                self._empezar(cliente, datos)
            self._datos = datos
            self._publicar()
        return SONDEO_SEG

    def _empezar(self, cliente, datos):
        cola = mapa = modo_juego = None
        try:
            cola, mapa, modo_juego = cliente.cola_actual()
        except riot.ErrorRiot as e:
            log.warning("Selección de campeones: no pude leer la cola: %s", e)
        try:  # tu maestría (datos de tu cuenta), una vez por selección
            self._maestria = {_entero(m.get("championId")): (m.get("championLevel"), m.get("championPoints") or 0)
                              for m in cliente.maestria(None)}
        except riot.ErrorRiot as e:
            log.warning("Selección de campeones: no pude leer tu maestría: %s", e)
            self._maestria = {}
        modo = modo_de(cola, mapa, modo_juego, any(p["posicion"] for p in datos["aliados"]))
        nombre = riot.COLAS.get(cola) or (modo_juego or "").capitalize() or "Partida"
        self._cola = {"id": cola, "nombre": nombre, "modo": modo}
        self.activa = True
        self._resultados = {"consejo": {}, "win": {}}
        self._errores = {"consejo": {}, "win": {}}
        self._pendientes = []
        log.info("Selección de campeones: empezó (%s, cola %s, mapa %s)", nombre, cola, mapa)

    def _terminar(self, motivo, partida=False):
        """partida: la selección terminó porque empieza la partida. Las win conditions que falten se siguen
        pidiendo (el motor las usa si son de los mismos 10 campeones); lo demás ya no hace falta."""
        with self._bloqueo:
            if not self.activa:
                return
            self.activa = False
            self._datos = None
            self._pendientes = [p for p in self._pendientes if partida and p[0] == "win"]
            log.info("Selección de campeones: terminó (%s)", motivo)
            self._publicar()

    # -- lo que ve la interfaz ---------------------------------------------------

    def estado_publico(self):
        with self._bloqueo:
            return self._publico

    def _publicar(self):
        """Arma el estado, programa lo que la IA debe hacer sola y avisa a la interfaz si algo cambió."""
        with self._bloqueo:
            if self.activa and self._datos is not None:
                publico, trabajos = self._armar()
                for tipo, (clave, texto, extra, auto) in trabajos.items():
                    if auto and clave not in self._resultados[tipo] and clave not in self._errores[tipo]:
                        if self._encolar(tipo, clave, texto, extra):
                            publico = self._armar()[0]  # ya con "cargando"
            else:
                publico = {"activa": False}
            self._publico = publico
            firma = json.dumps(publico, sort_keys=True)
            if firma == self._firma:
                return
            self._firma = firma
        self._emitir("seleccion", publico)

    def _armar(self):
        """(estado para la interfaz, {tipo: (clave, texto para la IA, extra, automático)})."""
        d, dd, cola = self._datos, self._dd, self._cola
        modo = cola["modo"]
        indice = indice_lineas(self._obtener_meta(), dd) if modo == "grieta" else {}

        def ficha(p):
            c = _campeon(p["campeon"], dd)
            if not c:
                return None
            hechizos = [h for h in (dd.hechizo(x) for x in p.get("hechizos") or []) if h]
            return {**c, **_ficha(c["id"], dd), "fijado": p["fijado"], "posicion": p["posicion"],
                    "posicion_estimada": False, "hechizos": hechizos,
                    "hechizos_nombres": [h["nombre"] for h in hechizos]}

        aliados = [(p, ficha(p)) for p in d["aliados"]]
        yo = next((c for p, c in aliados if p["celda"] == d["celda_yo"]), None)
        enemigos = [c for c in (ficha(p) for p in d["enemigos"]) if c]
        ciega = modo != "grieta" or (cola["id"] not in COLAS_DRAFT and not d["turnos_rivales"]
                                     and not enemigos)

        if modo == "grieta":
            # Las posiciones que el cliente no dice (colas a ciegas): se estiman igual que las de los rivales.
            sin_pos = [c for _, c in aliados if c and not c["posicion"]]
            libres = [x for x in LINEAS if x not in {c["posicion"] for _, c in aliados if c and c["posicion"]}]
            lineas, _ = repartir_lineas([probabilidades(c["id"], indice, dd) for c in sin_pos], libres)
            for c, linea in zip(sin_pos, lineas):
                c["posicion"], c["posicion_estimada"] = linea, bool(linea)
            lineas, marginal = repartir_lineas([probabilidades(c["id"], indice, dd) for c in enemigos])
            for c, linea, m in zip(enemigos, lineas, marginal):
                c["posicion"], c["prob"] = linea, round(m.get(linea, 0), 2)
        else:
            marginal = [{} for _ in enemigos]
        mi_linea = (yo or {}).get("posicion") or ""

        rival = None
        if mi_linea and enemigos:
            i = max(range(len(enemigos)), key=lambda k: marginal[k].get(mi_linea, 0))
            if marginal[i].get(mi_linea, 0) >= PROB_RIVAL:
                rival = {**enemigos[i], "prob": round(marginal[i][mi_linea], 2),
                         "meta": (indice.get(enemigos[i]["id"]) or {}).get(mi_linea)}
        por_elegir = sum(1 for p in d["enemigos"] if not p["campeon"])
        frecuentes = []
        if ciega and modo == "grieta" and mi_linea:
            # Sin rivales a la vista: los más elegidos en tu línea este parche, para saber qué esperar.
            en_linea = sorted(((i, x[mi_linea]) for i, x in indice.items() if mi_linea in x and i != yo["id"]),
                              key=lambda t: -(t[1].get("eleccion") or 0))
            frecuentes = [{"nombre": dd.nombre_es(i) or i, "id": i, "tier": m["tier"], "eleccion": m.get("eleccion")}
                          for i, m in en_linea[:5]]
        numeros = self._numeros(yo, mi_linea, indice) if yo else None
        build = self._build(yo, mi_linea, enemigos, modo)
        finalizando = d["fase"] in ("FINALIZATION", "GAME_STARTING")

        trabajos = {}
        if modo == "grieta" and yo and mi_linea:
            clave = (yo["id"], rival["id"] if rival else None, mi_linea)
            otros = self._otros(mi_linea, yo, rival, aliados, enemigos)
            texto = hechos_enfrentamiento(cola["nombre"], mi_linea, yo, rival, otros, numeros,
                                          self._ajustes["nota"])
            auto = yo["fijado"] and (ciega or finalizando or (rival is not None and rival["prob"] >= PROB_RIVAL_AUTO))
            # Las habilidades (de Data Dragon) se agregan al pedir: la primera vez hay que descargarlas.
            kits = [(f"{yo['nombre']} (tú)", yo["id"], False)]
            if rival:
                kits.append((f"{rival['nombre']} ({'el jungla rival' if mi_linea == 'JUNGLE' else 'tu rival de línea'}"
                             " probable)", rival["id"], True))
            kits += [(f"{c['nombre']} ({r.split(':')[0].lower()})", c["id"], True) for r, c in otros
                     if r.startswith(("Soporte enemigo", "Tirador enemigo"))][:1]
            extra = {"campeon": yo["nombre"], "icono": yo["id"], "linea": NOMBRE_LINEA[mi_linea],
                     "rival": rival["nombre"] if rival else None, "rival_icono": rival["id"] if rival else None,
                     "_kits": kits}
            trabajos["consejo"] = (clave, texto, extra, auto)
        orden = {linea: i for i, linea in enumerate(LINEAS)}
        enemigos.sort(key=lambda c: orden.get(c.get("posicion"), 9))
        todos = [c for _, c in aliados]
        diez = (modo in ("grieta", "aram") and yo and all(todos) and enemigos and len(enemigos) == len(d["enemigos"]))
        if diez:
            clave = (tuple(sorted(c["id"] for c in todos)), tuple(sorted(c["id"] for c in enemigos)))
            texto = texto_composiciones(cola["nombre"], modo, yo, todos, enemigos, dd)
            trabajos["win"] = (clave, texto, {"_definitivas": [(c["nombre"], c["id"]) for c in enemigos]},
                               all(c["fijado"] for c in todos) and self._ajustes["win_auto"])
        # Que las habilidades ya estén descargadas cuando se pidan los consejos.
        dd.precargar_kits([c["id"] for c in todos + enemigos if c])

        def resultado(tipo):
            if tipo not in trabajos:
                return None, False, None
            clave = trabajos[tipo][0]
            hecho = self._resultados[tipo].get(clave)
            cargando = self._en_curso == (tipo, clave) or any(p[:2] == (tipo, clave) for p in self._pendientes)
            return (hecho[0] if hecho else None), cargando, self._errores[tipo].get(clave)

        def publico_campeon(c, *extra):
            if not c:
                return None
            claves = ("nombre", "id", "fijado", "posicion", "posicion_estimada", "clases", "dano", "alcance",
                      "distancia") + extra
            return {k: c.get(k) for k in claves}

        consejo, consejo_cargando, consejo_error = resultado("consejo")
        win, win_cargando, win_error = resultado("win")
        publico = {
            "activa": True,
            "cola": cola["nombre"],
            "modo": modo,
            "fase": FASES.get(d["fase"]),
            "restante": d["restante"],
            "yo": publico_campeon(yo, "hechizos"),
            "numeros": numeros,
            "aliados": [dict(publico_campeon(c) or {"nombre": None}, yo=p["celda"] == d["celda_yo"],
                             posicion=(c or {}).get("posicion") or p["posicion"]) for p, c in aliados],
            "enemigos": [publico_campeon(c, "prob") for c in enemigos],
            "por_elegir": por_elegir if not ciega else 0,
            "frecuentes": frecuentes,
            "ciega": ciega,
            "baneos": {lado: [{"nombre": c["nombre"], "id": c["id"]} for c in (_campeon(x, dd) for x in nums) if c]
                       for lado, nums in d["baneos"].items()},
            "rival": publico_campeon(rival, "prob", "meta"),
            "consejo": consejo, "consejo_cargando": consejo_cargando, "consejo_error": consejo_error,
            "puede_consejo": "consejo" in trabajos,
            "win": win, "win_cargando": win_cargando, "win_error": win_error,
            "puede_win": "win" in trabajos,
            "build": build,
        }
        return publico, trabajos

    def _build(self, yo, mi_linea, enemigos, modo):
        """La build de OP.GG de tu campeón para la vista (sin red: si falta, se baja en otro hilo y se vuelve a
        publicar). Es la misma que después sigue la partida, que ya la encuentra guardada."""
        if not self._builds or not yo or modo not in ("grieta", "aram"):
            return None
        if not self._builds.activo:
            return {"estado": "apagado"}
        aram = modo == "aram"
        modo_opgg = "aram" if aram else "ranked"
        linea, cambio = ("", False) if aram else self._builds.linea_para(yo["id"], mi_linea)
        if not aram and not linea:
            return None
        crudo = self._builds.guardada(yo["id"], linea, modo_opgg)
        if crudo is None:
            error = self._builds.error(yo["id"], linea, modo_opgg)
            if error:
                return {"estado": "error", "texto": error}
            clave = (yo["id"], linea, modo_opgg)
            if clave not in self._bajando_build:
                self._bajando_build.add(clave)
                threading.Thread(target=self._bajar_build, args=(clave,), daemon=True, name="build-sel").start()
            return {"estado": "cargando"}
        plan = armar_plan(crudo, self._dd, yo["id"], mi_linea, [c["id"] for c in enemigos], modo_opgg, linea, cambio)
        return {**build_publico(plan, self._dd), "estado": "lista"}

    def _bajar_build(self, clave):
        try:
            self._builds.obtener(*clave)
        except Exception:
            log.exception("Error al bajar la build de OP.GG")
        finally:
            with self._bloqueo:
                self._bajando_build.discard(clave)
            self._publicar()

    def _numeros(self, yo, linea, indice):
        """Tus números con el campeón elegido: tus últimas partidas, tu maestría y su tier en tu línea (OP.GG)."""
        perfil = self._obtener_perfil() or {}
        r = perfil.get("resumen") or {}
        c = next((x for x in r.get("campeones") or [] if x.get("icono") == yo["id"]), None)
        n = (c or {}).get("partidas") or 0
        maestria = self._maestria.get(yo["num"])
        return {
            "perfil": bool(perfil), "de": r.get("partidas") or 0,
            "partidas": n, "victorias": (c or {}).get("victorias", 0), "kda": (c or {}).get("kda"),
            "medias": [round(c[k] / n, 1) for k in ("k", "d", "a")] if n else None,
            "maestria": {"nivel": maestria[0], "puntos": maestria[1]} if maestria else None,
            "meta": (indice.get(yo["id"]) or {}).get(linea) if linea else None,
        }

    def _otros(self, linea, yo, rival, aliados, enemigos):
        """Los demás campeones que importan en tu zona: los dos junglas y, abajo, el compañero y el otro rival."""
        def de(lista, pos, rotulo):
            c = next((x for x in lista if x and x is not yo and x is not rival and x.get("posicion") == pos), None)
            return [(rotulo, c)] if c else []

        mios = [c for _, c in aliados]
        otros = []
        if linea == "BOTTOM":
            otros += de(mios, "UTILITY", "Tu soporte (aliado)") + de(enemigos, "UTILITY", "Soporte enemigo probable")
        elif linea == "UTILITY":
            otros += de(mios, "BOTTOM", "Tu tirador (aliado)") + de(enemigos, "BOTTOM", "Tirador enemigo probable")
        if linea != "JUNGLE":
            otros += de(mios, "JUNGLE", "Tu jungla (aliado)") + de(enemigos, "JUNGLE", "Jungla enemigo probable")
        return otros

    # -- la IA ---------------------------------------------------------------------

    def generar(self, tipo):
        """Pedido desde la interfaz (Generar / Actualizar): consejos de la línea o win conditions."""
        with self._bloqueo:
            if not self.activa or self._datos is None:
                return {"ok": False, "error": "No estás en la selección de campeones."}
            _, trabajos = self._armar()
            if tipo not in trabajos:
                return {"ok": False, "error": "Elige tu campeón primero." if tipo == "consejo"
                        else "Las win conditions necesitan los 10 campeones a la vista."}
            clave, texto, extra, _ = trabajos[tipo]
            if not self._encolar(tipo, clave, texto, extra):
                return {"ok": False, "error": "Ya lo estoy generando."}
            self._publicar()
        return {"ok": True}

    def _encolar(self, tipo, clave, texto, extra):
        """Agrega un pedido a la cola de la IA (con el bloqueo tomado). False si ya está pedido."""
        if self._en_curso == (tipo, clave) or any(p[:2] == (tipo, clave) for p in self._pendientes):
            return False
        self._pendientes.append((tipo, clave, texto, extra))
        self._errores[tipo].pop(clave, None)
        if not self._trabajando:
            self._trabajando = True
            threading.Thread(target=self._trabajar, daemon=True, name="seleccion-ia").start()
        return True

    def _trabajar(self):
        while True:
            with self._bloqueo:
                if not self._pendientes:
                    self._trabajando = False
                    return
                tipo, clave, texto, extra = self._pendientes.pop(0)
                self._en_curso = (tipo, clave)
            nombre = "los consejos de tu línea" if tipo == "consejo" else "las win conditions"
            log.info("Selección de campeones: pidiendo %s", nombre)
            try:
                ia = self._obtener_ia()
                if ia is None:
                    raise ErrorIA("Para esto con Claude necesito tu API key de Anthropic. Configúrala en Ajustes, "
                                  "o cambia a la IA local (gratis).")
                if tipo == "consejo":
                    kits = extra.get("_kits") or []
                    seccion = texto_habilidades(kits, self._dd)
                    datos, _ = ia.enfrentamiento(self._ajustes["esfuerzo_chat"],
                                                 "\n".join([texto, ""] + seccion) if seccion else texto)
                    datos = _corregir(datos, self._dd.habilidades([cid for _, cid, _ in kits]),
                                      [rotulo.split(" (")[0] for rotulo, _, enemigo in kits if enemigo])
                else:
                    seccion = texto_definitivas(extra.get("_definitivas") or [], self._dd)
                    datos, _ = ia.win(self._ajustes["esfuerzo_chat"], "\n".join([texto] + seccion),
                                      self._ajustes["nota"])
                    datos.update({"minuto": None, "origen": "seleccion"})
                datos.update({k: v for k, v in extra.items() if not k.startswith("_")}, autor=ia.nombre)
                with self._bloqueo:
                    self._resultados[tipo][clave] = (datos, time.monotonic())
            except ErrorIA as e:
                with self._bloqueo:
                    self._errores[tipo][clave] = str(e)
            except Exception as e:  # que un error raro no deje la selección "cargando" para siempre
                log.exception("Selección de campeones: error al pedir %s", nombre)
                with self._bloqueo:
                    self._errores[tipo][clave] = f"No pude generar {nombre}: {e}"
            finally:
                with self._bloqueo:
                    self._en_curso = None
            self._publicar()

    # -- para la partida y el chat ---------------------------------------------------

    def win_para_partida(self, data, al_esperar=None):
        """Las win conditions de la selección, si la partida que empieza tiene los mismos 10 campeones. Si todavía
        se están generando, las espera un poco (al_esperar avisa que hay que esperar). None si no hay."""
        clave = clave_partida(data, self._dd)
        if clave is None:
            return None
        limite = time.monotonic() + ESPERA_WIN_SEG
        avisado = False
        while True:
            with self._bloqueo:
                hecho = self._resultados["win"].get(clave)
                generando = self._en_curso == ("win", clave) or any(p[:2] == ("win", clave) for p in self._pendientes)
            if hecho and time.monotonic() - hecho[1] <= VIGENCIA_WIN_SEG:
                return dict(hecho[0])
            if not generando or time.monotonic() >= limite:
                return None
            if not avisado and al_esperar:
                al_esperar()
                avisado = True
            time.sleep(0.5)

    def para_chat(self):
        """{"texto", "yo"} con la selección en curso para el contexto del chat, o None si no hay selección."""
        with self._bloqueo:
            p = self._publico
            if not p.get("activa"):
                return None
            l = [f"Selección de campeones en curso ({p['cola']}); la partida todavía no empezó."]
            yo = p.get("yo")
            if yo:
                l.append(f"Su campeón: {yo['nombre']} ({'fijado' if yo['fijado'] else 'todavía sin fijar'})"
                         + (f", en {NOMBRE_LINEA.get(yo['posicion'], yo['posicion'])}" if yo.get("posicion") else ""))
            else:
                l.append("Todavía no eligió campeón.")
            aliados = [c["nombre"] for c in p["aliados"] if c.get("nombre") and not c.get("yo")]
            if aliados:
                l.append("Su equipo: " + ", ".join(aliados) + ".")
            if p["enemigos"]:
                l.append("Equipo enemigo (lo que ya se ve): " + ", ".join(
                    c["nombre"] + (f" (probablemente {NOMBRE_LINEA[c['posicion']]})" if c.get("posicion") else "")
                    for c in p["enemigos"]) + ".")
            elif p["ciega"]:
                l.append("En esta cola los rivales no se ven hasta la pantalla de carga.")
            if p.get("rival"):
                l.append(f"Su rival de línea probable (estimado por la app): {p['rival']['nombre']}.")
            if p.get("consejo"):
                l.append("Consejos para su línea que ya le mostraste: " + p["consejo"]["resumen"])
            if p.get("win"):
                l.append("Win conditions calculadas: " + p["win"].get("resumen", ""))
            return {"texto": "\n".join(l), "yo": {"campeon": yo["nombre"], "icono": yo["id"]} if yo else None}
