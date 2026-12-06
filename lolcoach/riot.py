"""Tu perfil de jugador, leído del cliente de LoL abierto (la API local del cliente, "LCU").

Sin Riot ID ni key: mientras el cliente está abierto, deja en su carpeta un archivo `lockfile` con el
puerto y una contraseña de un solo uso para su API local (https://127.0.0.1:PUERTO). La app lo lee y
consulta solo TUS datos y solo para leer (nunca cambia nada del cliente): tu Riot ID, nivel, rango,
campeones con más maestría y las últimas partidas de tu historial. De cada partida se guarda
únicamente tu línea (campeón, resultado, KDA, CS...), nunca la de otros jugadores. Nada de MMR ni
estimaciones: lo mismo que muestra tu perfil en el cliente.

Al abrir una partida del historial en la app se lee entera (los 10 campeones) solo para mostrarla: de los
demás jugadores se usa su campeón y lo que hicieron en esa partida, nunca su nombre ni su rango, y no se
guarda nada en disco.

Durante la selección de campeones se lee la sesión de la selección (ver seleccion.py): de ella se usan solo los
campeones, las posiciones y los baneos; nunca nombres ni Riot IDs, y tampoco se guarda en disco.

Riot no da soporte oficial a esta API para aplicaciones de terceros (un parche puede cambiarla), pero
ver tus propias estadísticas e historial es un uso que su política acepta.
"""

import base64
import json
import logging
import re
import ssl
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import CARPETA_DATOS, notas

CARPETA = CARPETA_DATOS / "riot"
PARTIDAS_A_LEER = 20
# El cliente de Riot anota aquí dónde instaló LoL; si no está, se prueban las carpetas habituales.
AJUSTES_LOL = Path(r"C:\ProgramData\Riot Games\Metadata\league_of_legends.live"
                   r"\league_of_legends.live.product_settings.yaml")
CARPETAS_HABITUALES = [Path(f"{unidad}:/Riot Games/League of Legends") for unidad in "CDEFG"]
log = logging.getLogger(__name__)

SERVIDORES = {
    "LA1": "Latinoamérica Norte (LAN)", "LA2": "Latinoamérica Sur (LAS)", "NA1": "Norteamérica (NA)",
    "BR1": "Brasil (BR)", "EUW1": "Europa Oeste (EUW)", "EUN1": "Europa Nórdica y Este (EUNE)",
    "TR1": "Turquía (TR)", "RU": "Rusia (RU)", "ME1": "Oriente Medio (ME)", "KR": "Corea (KR)",
    "JP1": "Japón (JP)", "OC1": "Oceanía (OCE)", "SG2": "Sudeste Asiático (SEA)", "TW2": "Taiwán (TW)",
    "VN2": "Vietnam (VN)",
}
# Cómo puede nombrar el cliente a cada servidor ("LAN", "NA", "PH2"...) -> id de plataforma.
ALIAS_SERVIDOR = {
    "LAN": "LA1", "LAS": "LA2", "NA": "NA1", "BR": "BR1", "EUW": "EUW1", "EUNE": "EUN1", "TR": "TR1",
    "ME": "ME1", "JP": "JP1", "OCE": "OC1", "OC": "OC1", "SG": "SG2", "SEA": "SG2", "PH": "SG2", "PH2": "SG2",
    "TH": "SG2", "TH2": "SG2", "TW": "TW2", "VN": "VN2",
}
MODOS_IGNORADOS = {"PRACTICETOOL", "TUTORIAL", "TUTORIAL_MODULE_1", "TUTORIAL_MODULE_2", "TUTORIAL_MODULE_3"}
COLAS = {
    0: "Personalizada", 420: "Clasificatoria solo/dúo", 440: "Clasificatoria flexible", 400: "Normal (reclutamiento)",
    430: "Normal (a ciegas)", 490: "Normal (Quickplay)", 480: "Swiftplay", 450: "ARAM", 2400: "ARAM: Caos",
    700: "Clash", 720: "Clash de ARAM", 900: "ARURF", 1900: "URF", 1020: "Uno para todos",
    1300: "Nexus Blitz", 1700: "Arena", 1710: "Arena", 2300: "Brawl",
    830: "Cooperativo contra IA", 840: "Cooperativo contra IA", 850: "Cooperativo contra IA",
    870: "Cooperativo contra IA", 880: "Cooperativo contra IA", 890: "Cooperativo contra IA",
}
COLAS_RANGO = {"RANKED_SOLO_5x5": "Solo/dúo", "RANKED_FLEX_SR": "Flexible"}
TIERS = {
    "IRON": "Hierro", "BRONZE": "Bronce", "SILVER": "Plata", "GOLD": "Oro", "PLATINUM": "Platino",
    "EMERALD": "Esmeralda", "DIAMOND": "Diamante", "MASTER": "Maestro", "GRANDMASTER": "Gran Maestro",
    "CHALLENGER": "Retador",
}
SIN_DIVISION = {"MASTER", "GRANDMASTER", "CHALLENGER"}
POSICIONES = {"TOP": "Top", "JUNGLE": "Jungla", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Soporte"}
MAPA_GRIETA = 11


class ErrorRiot(Exception):
    """Error al leer tu perfil, con un mensaje pensado para el jugador.

    tipo: "cerrado" (el cliente no está abierto o no responde) o "cliente" (respondió con un error,
    por ejemplo mientras inicia sesión).
    """

    def __init__(self, mensaje, tipo):
        super().__init__(mensaje)
        self.tipo = tipo


# ---------------------------------------------------------------------------
# Conexión con el cliente
# ---------------------------------------------------------------------------

def rutas_lockfile():
    rutas = []
    try:
        m = re.search(r'product_install_full_path:\s*"?([^"\r\n]+)', AJUSTES_LOL.read_text(encoding="utf-8",
                                                                                           errors="replace"))
        if m:
            rutas.append(Path(m.group(1).strip()) / "lockfile")
    except OSError:
        pass
    return rutas + [c / "lockfile" for c in CARPETAS_HABITUALES if c / "lockfile" not in rutas]


def conectar_cliente():
    """El cliente de LoL abierto (ClienteLoL), o None si está cerrado. No hace ninguna consulta."""
    for ruta in rutas_lockfile():
        try:
            partes = ruta.read_text(encoding="utf-8").strip().split(":")
        except OSError:
            continue
        # LeagueClient:pid:puerto:contraseña:protocolo
        if len(partes) == 5 and partes[2].isdigit() and partes[4] in ("https", "http"):
            return ClienteLoL(int(partes[2]), partes[3], partes[4])
    return None


_FALTA = object()


class ClienteLoL:
    """Consultas de solo lectura a la API local del cliente de LoL."""

    def __init__(self, puerto, clave, protocolo="https"):
        self.puerto = puerto
        self._base = f"{protocolo}://127.0.0.1:{puerto}"
        self._auth = "Basic " + base64.b64encode(f"riot:{clave}".encode()).decode()
        self._ctx = ssl.create_default_context()
        self._ctx.check_hostname = False
        self._ctx.verify_mode = ssl.CERT_NONE  # certificado autofirmado de Riot, solo en localhost

    def _get(self, ruta, si_no_existe=_FALTA):
        req = urllib.request.Request(self._base + ruta, headers={"Authorization": self._auth,
                                                                  "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, context=self._ctx, timeout=8) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404 and si_no_existe is not _FALTA:
                return si_no_existe
            if e.code in (401, 403):
                raise ErrorRiot("El cliente de LoL cambió de sesión; lo vuelvo a intentar en un momento.", "cerrado") from e
            raise ErrorRiot(f"El cliente de LoL respondió con un error ({e.code}); puede que esté iniciando "
                            "sesión o actualizándose.", "cliente") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErrorRiot("El cliente de LoL no responde. ¿Está abierto?", "cerrado") from e

    def yo(self):
        return self._get("/lol-summoner/v1/current-summoner")

    def rangos(self):
        return (self._get("/lol-ranked/v1/current-ranked-stats", {}) or {}).get("queues") or []

    def maestria(self, cantidad=5):
        """Tu maestría con tus campeones, de mayor a menor (cantidad None: todos)."""
        lista = self._get("/lol-champion-mastery/v1/local-player/champion-mastery", []) or []
        return sorted(lista, key=lambda m: -(m.get("championPoints") or 0))[:cantidad]

    def fase(self):
        """En qué está el cliente: "Lobby", "Matchmaking", "ChampSelect", "InProgress"... (None si no se sabe)."""
        fase = self._get("/lol-gameflow/v1/gameflow-phase", None)
        return fase if isinstance(fase, str) else None

    def seleccion(self):
        """La sesión de la selección de campeones, o None si no hay ninguna. Trae datos de los demás jugadores:
        seleccion.limpiar() se queda solo con los campeones y descarta el resto en cuanto llega."""
        return self._get("/lol-champ-select/v1/session", None)

    def cola_actual(self):
        """(id de la cola, mapa, modo) de la partida que se está armando. De la sesión solo se usa la cola."""
        d = self._get("/lol-gameflow/v1/session", {}) or {}
        cola = (d.get("gameData") or {}).get("queue") or {}
        mapa = cola.get("mapId") or (d.get("map") or {}).get("id")
        return cola.get("id"), mapa, cola.get("gameMode") or (d.get("map") or {}).get("gameMode")

    def partidas(self, cantidad=PARTIDAS_A_LEER):
        """(plataforma, juegos) de tu historial. El cliente trae solo tu línea de cada partida."""
        d = self._get(f"/lol-match-history/v1/products/lol/current-summoner/matches?begIndex=0&endIndex={cantidad}",
                      {}) or {}
        return d.get("platformId"), (d.get("games") or {}).get("games") or []

    def region(self):
        return (self._get("/riotclient/region-locale", {}) or {}).get("region")


def _servidor(texto):
    t = (texto or "").strip().upper()
    return t if t in SERVIDORES else ALIAS_SERVIDOR.get(t, t)


# ---------------------------------------------------------------------------
# Perfil
# ---------------------------------------------------------------------------

def _posicion(linea):
    carril, rol = (linea.get("lane") or "").upper(), (linea.get("role") or "").upper()
    if carril in ("BOTTOM", "BOT"):
        return "UTILITY" if "SUPPORT" in rol else "BOTTOM"
    return {"TOP": "TOP", "JUNGLE": "JUNGLE", "MIDDLE": "MIDDLE", "MID": "MIDDLE"}.get(carril, "")


def resumen_partida(juego, puuid):
    """Solo tu línea de una partida del historial del cliente, o None si no estás en ella o si no cuenta
    (la herramienta de práctica no es una partida: arruinaría el KDA y los promedios)."""
    if (juego.get("gameMode") or "").upper() in MODOS_IGNORADOS:
        return None
    ids = juego.get("participantIdentities") or []
    mio = next((i.get("participantId") for i in ids if (i.get("player") or {}).get("puuid") == puuid), None)
    participantes = juego.get("participants") or []
    yo = next((p for p in participantes if mio is not None and p.get("participantId") == mio), None)
    if yo is None:
        return None
    st = yo.get("stats") or {}
    duracion = int(juego.get("gameDuration") or 0)
    if duracion > 36000:
        duracion //= 1000  # algunas partidas viejas la traen en milisegundos
    creada = juego.get("gameCreation")
    cola, mapa = juego.get("queueId"), juego.get("mapId")
    return {
        "id": f"{juego.get('platformId', '')}_{juego.get('gameId')}",
        "fecha": datetime.fromtimestamp(creada / 1000).isoformat(timespec="minutes") if creada else None,
        "cola": COLAS.get(cola) or juego.get("gameMode") or f"Cola {cola}",
        "mapa": mapa,
        "campeon_num": yo.get("championId"),
        "posicion": _posicion(yo.get("timeline") or {}) if mapa == MAPA_GRIETA else "",
        "victoria": bool(st.get("win")),
        "k": st.get("kills", 0), "d": st.get("deaths", 0), "a": st.get("assists", 0),
        "cs": (st.get("totalMinionsKilled") or 0) + (st.get("neutralMinionsKilled") or 0),
        "vision": st.get("visionScore", 0),
        "duracion": duracion,
        "rehecha": bool(st.get("gameEndedInEarlySurrender")),  # remake: no cuenta para los promedios
    }


def detalle_partida_reciente(cliente, icono_campeon, desde, dd=None):
    """Tus estadísticas de la partida que acabas de terminar, del historial del cliente (daño, oro,
    guardianes...): solo tu línea. None si todavía no aparece (el cliente tarda un poco en sumarla).

    icono_campeon: el id de Data Dragon del campeón que jugaste (para no confundirla con otra partida).
    desde: marca de tiempo (time.time()) antes de la cual la partida no puede haberse creado.
    Lanza ErrorRiot si el cliente no responde."""
    puuid = cliente.yo().get("puuid")
    _, juegos = cliente.partidas(5)
    for juego in juegos:
        if (juego.get("gameCreation") or 0) / 1000 < desde:
            continue
        ids = juego.get("participantIdentities") or []
        mio = next((i.get("participantId") for i in ids if (i.get("player") or {}).get("puuid") == puuid), None)
        yo = next((p for p in juego.get("participants") or [] if mio is not None and p.get("participantId") == mio),
                  None)
        if yo is None:
            continue
        if dd and icono_campeon and _campeon(yo.get("championId"), dd)[1] not in (icono_campeon, None):
            continue
        st, linea = yo.get("stats") or {}, yo.get("timeline") or {}
        return {
            "id": f"{juego.get('platformId', '')}_{juego.get('gameId')}",
            "cola": COLAS.get(juego.get("queueId")) or juego.get("gameMode") or "",
            "dano_campeones": st.get("totalDamageDealtToChampions"),
            "dano_fisico": st.get("physicalDamageDealtToChampions"),
            "dano_magico": st.get("magicDamageDealtToChampions"),
            "dano_verdadero": st.get("trueDamageDealtToChampions"),
            "dano_recibido": st.get("totalDamageTaken"),
            "dano_mitigado": st.get("damageSelfMitigated"),
            "curacion": st.get("totalHeal"),
            "dano_estructuras": st.get("damageDealtToTurrets"),
            "dano_objetivos": st.get("damageDealtToObjectives"),
            "oro": st.get("goldEarned"),
            "oro_gastado": st.get("goldSpent"),
            "vision": st.get("visionScore"),
            "guardianes": st.get("wardsPlaced"),
            "guardianes_destruidos": st.get("wardsKilled"),
            "guardianes_control": st.get("visionWardsBoughtInGame"),
            "control_segundos": st.get("timeCCingOthers"),
            "racha": st.get("largestKillingSpree"),
            "multikill": st.get("largestMultiKill"),
            "vida_mas_larga": st.get("longestTimeSpentLiving"),
            "torres": st.get("turretKills"),
            "primera_sangre": bool(st.get("firstBloodKill")),
            "primera_torre": bool(st.get("firstTowerKill") or st.get("firstTowerAssist")),
            "rendicion": bool(st.get("gameEndedInSurrender")),
            # Por tramos de 10 minutos ("0-10", "10-20"...); en ARAM suelen venir vacíos.
            "cs_por_tramo": linea.get("creepsPerMinDeltas") or {},
            "oro_por_tramo": linea.get("goldPerMinDeltas") or {},
        }
    return None


def detalle_partida(cliente, id_partida, dd=None):
    """Una partida de tu historial con los 10 campeones, para verla en detalle, con la nota de cada uno.
    Lanza ErrorRiot.

    De los demás jugadores solo se usa lo que pasó en la partida (campeón, KDA, objetos, daño...): sus
    nombres, Riot ID y rango no se leen ni se devuelven, y nada de esto se guarda en disco. La única
    identidad que se mira es la tuya (tu puuid), para saber cuál de los diez eres."""
    numero = str(id_partida or "").rsplit("_", 1)[-1]
    if not numero.isdigit():
        raise ErrorRiot("No reconozco esa partida.", "cliente")
    juego = cliente._get(f"/lol-match-history/v1/games/{numero}", None)
    if not juego or not juego.get("participants"):
        raise ErrorRiot("El cliente de LoL ya no tiene el detalle de esa partida.", "cliente")
    puuid = cliente.yo().get("puuid")
    mio = next((i.get("participantId") for i in juego.get("participantIdentities") or []
                if puuid and (i.get("player") or {}).get("puuid") == puuid), None)

    duracion = int(juego.get("gameDuration") or 0)
    if duracion > 36000:
        duracion //= 1000
    mapa, cola = juego.get("mapId"), juego.get("queueId")
    aram = mapa == 12
    grieta = mapa == MAPA_GRIETA

    def icono_runa(numero):
        r = dd.runa(numero) if dd and numero else None
        return {"icono": r["icono"], "nombre": r["nombre"]} if r else None

    jugadores = []
    for p in juego["participants"]:
        st = p.get("stats") or {}
        nombre, icono = _campeon(p.get("championId"), dd)
        objetos = [st.get(f"item{n}") or 0 for n in range(7)]
        hechizos = [dd.hechizo(p.get(f"spell{n}Id")) if dd else None for n in (1, 2)]
        # El carril y el rol que trae el cliente no son fiables ("SUPPORT" para los diez); el objeto de soporte sí.
        soporte = grieta and (bool(st.get("roleBoundItem")) or any(dd and dd.es_de_soporte(i) for i in objetos if i))
        jugadores.append({
            "yo": p.get("participantId") == mio,
            "equipo": p.get("teamId"),
            "victoria": bool(st.get("win")),
            "campeon": nombre, "icono": icono,
            "nivel": st.get("champLevel"),
            "posicion": "UTILITY" if soporte else _posicion(p.get("timeline") or {}) if grieta else "",
            "k": st.get("kills", 0), "d": st.get("deaths", 0), "a": st.get("assists", 0),
            "cs": (st.get("totalMinionsKilled") or 0) + (st.get("neutralMinionsKilled") or 0),
            "oro": st.get("goldEarned") or 0,
            "dano": st.get("totalDamageDealtToChampions") or 0,
            "aguante": (st.get("totalDamageTaken") or 0) + (st.get("damageSelfMitigated") or 0),
            "vision": st.get("visionScore") or 0,
            "objetivos": st.get("damageDealtToObjectives") or 0,
            "estructuras": st.get("damageDealtToTurrets") or 0,
            "control": st.get("timeCCingOthers") or 0,
            "objetos": [{"id": i, "nombre": (dd.nombre_objeto(i) if dd else None) or f"Objeto {i}"} if i else None
                        for i in objetos],
            "hechizos": [h for h in hechizos if h],
            "runas": [r for r in (icono_runa(st.get("perk0")), icono_runa(st.get("perkSubStyle"))) if r],
        })
    notas.calcular(jugadores, duracion / 60, aram)

    equipos = []
    for t in sorted(juego.get("teams") or [], key=lambda t: t.get("teamId") or 0):
        lado = t.get("teamId")
        suyos = [j for j in jugadores if j["equipo"] == lado]
        bans = []
        for b in t.get("bans") or []:
            if (b.get("championId") or -1) > 0:
                n, i = _campeon(b.get("championId"), dd)
                bans.append({"campeon": n, "icono": i})
        equipos.append({
            "lado": "azul" if lado == 100 else "rojo",
            "mio": any(j["yo"] for j in suyos),
            "victoria": t.get("win") == "Win",
            "k": sum(j["k"] for j in suyos), "d": sum(j["d"] for j in suyos), "a": sum(j["a"] for j in suyos),
            "oro": sum(j["oro"] for j in suyos),
            "torres": t.get("towerKills", 0), "inhibidores": t.get("inhibitorKills", 0),
            "dragones": t.get("dragonKills", 0), "barones": t.get("baronKills", 0),
            "heraldos": t.get("riftHeraldKills", 0), "larvas": t.get("hordeKills", 0),
            "bans": bans,
            "jugadores": suyos,
        })
    creada = juego.get("gameCreation")
    yo = next((j for j in jugadores if j["yo"]), None)
    return {
        "id": id_partida,
        "fecha": datetime.fromtimestamp(creada / 1000).isoformat(timespec="minutes") if creada else None,
        "cola": COLAS.get(cola) or juego.get("gameMode") or f"Cola {cola}",
        "duracion": duracion,
        "aram": aram, "grieta": grieta,
        "rehecha": any((p.get("stats") or {}).get("gameEndedInEarlySurrender") for p in juego["participants"]),
        "equipos": equipos,
        "yo": {"nota": yo["nota"], "puntos": yo["puntos"], "razones": yo.get("razones"), "escala": notas.escala(),
               "campeon": yo["campeon"], "icono": yo["icono"], "victoria": yo["victoria"]} if yo else None,
    }


def _leer_json(archivo, defecto):
    try:
        return json.loads(archivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defecto
    except (OSError, ValueError) as e:
        log.warning("No pude leer %s: %s", archivo, e)
        return defecto


def _guardar_json(archivo, datos):
    try:
        archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        temporal.replace(archivo)
    except OSError as e:
        log.warning("No pude guardar %s: %s", archivo, e)


def perfil_guardado():
    """El último perfil leído (para mostrarlo aunque el cliente esté cerrado)."""
    perfil = _leer_json(CARPETA / "perfil.json", None)
    return perfil if isinstance(perfil, dict) and perfil.get("riot_id") else None


def _campeon(numero, dd):
    return (dd.campeon_por_numero(numero) if dd else None) or (f"Campeón {numero}", None)


def actualizar_perfil(cliente, dd=None):
    """Lee tu perfil del cliente, lo guarda en datos/riot/perfil.json y lo devuelve. Lanza ErrorRiot."""
    yo = cliente.yo()
    puuid = yo.get("puuid")
    if not puuid:
        raise ErrorRiot("El cliente de LoL todavía está iniciando sesión.", "cliente")

    def opcional(consulta, defecto):
        # El rango, la maestría o el historial pueden fallar solos (p. ej. tras un parche): el resto vale.
        try:
            return consulta()
        except ErrorRiot as e:
            if e.tipo == "cerrado":
                raise
            log.warning("Perfil: %s", e)
            return defecto

    rangos = opcional(cliente.rangos, [])
    maestria = opcional(cliente.maestria, [])
    plataforma, juegos = opcional(cliente.partidas, (None, []))
    servidor = _servidor(opcional(cliente.region, None) or plataforma
                         or next((j.get("platformId") for j in juegos if j.get("platformId")), None))

    partidas = sorted((r for r in (resumen_partida(j, puuid) for j in juegos) if r),
                      key=lambda p: p["fecha"] or "", reverse=True)[:PARTIDAS_A_LEER]
    for p in partidas:
        p["campeon"], p["icono"] = _campeon(p.pop("campeon_num"), dd)

    nombre, tag = yo.get("gameName") or yo.get("displayName") or "?", yo.get("tagLine")
    perfil = {
        "riot_id": f"{nombre}#{tag}" if tag else nombre,
        "servidor": servidor,
        "servidor_nombre": SERVIDORES.get(servidor, servidor),
        "nivel": yo.get("summonerLevel"),
        "icono_perfil": yo.get("profileIconId"),
        "rangos": [_rango(r) for r in rangos if r.get("queueType") in COLAS_RANGO and _clasificado(r)],
        "maestria": [_maestria(m, dd) for m in maestria],
        "partidas": partidas,
        "actualizado": datetime.now().isoformat(timespec="minutes"),
    }
    perfil["resumen"] = resumir_partidas(partidas)
    _guardar_json(CARPETA / "perfil.json", perfil)
    return perfil


def _clasificado(r):
    return (r.get("tier") or "").upper() in TIERS


def _rango(r):
    tier = r.get("tier", "").upper()
    division = "" if tier in SIN_DIVISION else (r.get("division") or r.get("rank") or "")
    victorias, derrotas = r.get("wins", 0), r.get("losses", 0)
    return {
        "cola": COLAS_RANGO[r["queueType"]],
        "texto": f"{TIERS[tier]} {division if division != 'NA' else ''}".strip(),
        "lp": r.get("leaguePoints", 0),
        "victorias": victorias, "derrotas": derrotas,
        "porcentaje": round(100 * victorias / (victorias + derrotas)) if victorias + derrotas else None,
    }


def _maestria(m, dd):
    nombre, icono = _campeon(m.get("championId"), dd)
    return {"campeon": nombre, "icono": icono, "nivel": m.get("championLevel"), "puntos": m.get("championPoints", 0)}


def resumir_partidas(partidas):
    """Totales y promedios de tus últimas partidas (sin las rehechas)."""
    validas = [p for p in partidas if not p.get("rehecha")]
    victorias = sum(p["victoria"] for p in validas)
    por_campeon = {}
    for p in validas:
        c = por_campeon.setdefault(p["campeon"], {"campeon": p["campeon"], "icono": p.get("icono"),
                                                  "partidas": 0, "victorias": 0, "k": 0, "d": 0, "a": 0})
        c["partidas"] += 1
        c["victorias"] += p["victoria"]
        for k in ("k", "d", "a"):
            c[k] += p[k]
    campeones = sorted(por_campeon.values(), key=lambda c: (-c["partidas"], -c["victorias"]))
    for c in campeones:
        c["kda"] = round((c["k"] + c["a"]) / max(1, c["d"]), 1)
    roles = Counter(p["posicion"] for p in validas if p["posicion"])
    # CS y visión por minuto solo en la Grieta: en ARAM salen mucho más altos y no se comparan.
    grieta = [p for p in validas if p.get("mapa") == MAPA_GRIETA and p["duracion"] > 0]
    minutos = sum(p["duracion"] for p in grieta) / 60
    return {
        "partidas": len(validas),
        "victorias": victorias,
        "porcentaje": round(100 * victorias / len(validas)) if validas else None,
        "campeones": campeones,
        "roles": [{"posicion": r, "nombre": POSICIONES.get(r, r), "partidas": n} for r, n in roles.most_common()],
        "partidas_grieta": len(grieta),
        "cs_min": round(sum(p["cs"] for p in grieta) / minutos, 1) if minutos else None,
        "vision_min": round(sum(p["vision"] for p in grieta) / minutos, 2) if minutos else None,
        "muertes": round(sum(p["d"] for p in validas) / len(validas), 1) if validas else None,
        "kda": round(sum(p["k"] + p["a"] for p in validas) / max(1, sum(p["d"] for p in validas)), 1) if validas else None,
    }


# ---------------------------------------------------------------------------
# Texto para la IA
# ---------------------------------------------------------------------------

def _clave(texto):
    return "".join(ch for ch in (texto or "").lower() if ch.isalnum())


def _n(cantidad, singular, plural):
    return f"{cantidad} {singular if cantidad == 1 else plural}"


def texto_perfil(perfil, campeon=None, completo=False, icono=None):
    """El perfil en pocas líneas para la IA. campeon: el que juegas ahora, para decir cómo te va con él
    (icono: su id de Data Dragon, que no cambia con el idioma del cliente).

    Corto para los consejos en vivo (un modelo pequeño se distrae con mucho texto); completo para el chat.
    """
    if not perfil:
        return None
    r = perfil.get("resumen") or {}
    solo = next((x for x in perfil.get("rangos", []) if x["cola"] == "Solo/dúo"), None)
    flex = next((x for x in perfil.get("rangos", []) if x["cola"] == "Flexible"), None)

    def rango(x):
        return (f"{x['texto']} ({x['lp']} LP; {_n(x['victorias'], 'victoria', 'victorias')} y "
                f"{_n(x['derrotas'], 'derrota', 'derrotas')} esta temporada)")

    l = [f"- Tu rango en solo/dúo: {rango(solo) if solo else 'sin clasificar'}."]
    if flex and completo:
        l.append(f"- Tu rango en flexible: {rango(flex)}.")
    if r.get("partidas"):
        l.append(f"- En tus últimas {_n(r['partidas'], 'partida', 'partidas')} ganaste {r['victorias']} y perdiste "
                 f"{r['partidas'] - r['victorias']}; KDA medio {r['kda']}; mueres {r['muertes']} veces por partida.")
        if r.get("roles"):
            l.append("- Roles que más juegas: " + ", ".join(f"{x['nombre']} ({x['partidas']})" for x in r["roles"][:3]) + ".")
        if r.get("cs_min") is not None:
            l.append(f"- En la Grieta haces {r['cs_min']} CS por minuto y {r['vision_min']} de visión por minuto "
                     f"(promedio de {r['partidas_grieta']} partidas).")
        if campeon:
            c = next((x for x in r.get("campeones", []) if (icono and x.get("icono") == icono)
                      or _clave(x["campeon"]) == _clave(campeon)), None)
            if c:
                l.append(f"- Con {campeon} (tu campeón de ahora) jugaste {c['partidas']} de esas partidas "
                         f"y ganaste {c['victorias']}; KDA {c['kda']}.")
            else:
                l.append(f"- No jugaste {campeon} (tu campeón de ahora) en esas partidas.")
        if completo:
            l.append("- Tus campeones más jugados: " + "; ".join(
                f"{x['campeon']} ({_n(x['partidas'], 'partida', 'partidas')}, "
                f"{_n(x['victorias'], 'ganada', 'ganadas')}, KDA {x['kda']})"
                for x in r.get("campeones", [])[:5]) + ".")
            ultimas = []
            for p in [p for p in perfil.get("partidas", []) if not p.get("rehecha")][:5]:
                minutos = max(1, p["duracion"] / 60)
                ultimas.append(f"{'victoria' if p['victoria'] else 'derrota'} con {p['campeon']} ({p['cola']}, "
                               f"{p['k']}/{p['d']}/{p['a']}, {p['cs'] / minutos:.1f} CS/min, {round(minutos)} min)")
            if ultimas:
                l.append(f"- Tus {len(ultimas)} últimas, de la más reciente: " + "; ".join(ultimas) + ".")
    if completo and perfil.get("maestria"):
        l.append("- Tu mayor maestría: " + ", ".join(f"{m['campeon']} (nivel {m['nivel']})" for m in perfil["maestria"]) + ".")
    # Sin el Riot ID: a la IA no le hace falta para aconsejar.
    encabezado = "PERFIL DEL JUGADOR (datos de tu cuenta de Riot y de tus partidas anteriores, no de esta partida):"
    return "\n".join([encabezado] + l)
