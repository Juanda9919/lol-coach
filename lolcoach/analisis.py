"""Convierte el JSON de allgamedata en:

- un resumen de texto compacto para enviar a la IA (resumir), que empieza con los datos clave ya
  calculados (claves),
- estadísticas estructuradas para la interfaz (estadisticas),
- la descripción de las composiciones para las win conditions (composiciones).

Solo usa información que el propio cliente muestra (el marcador con Tab, los eventos):
nada de cooldowns enemigos ni avisos de picos de poder del rival.
"""

import logging
import re
from datetime import datetime

from .build import NOMBRE_LINEA as LINEA_BUILD, con_cantidad, progreso as progreso_build
from .prompts import INICIO_ESTADO

log = logging.getLogger(__name__)
CONTRARIO = {"ORDER": "CHAOS", "CHAOS": "ORDER"}
_estructuras_avisadas = set()  # ids de torres que no se pudieron interpretar, para avisar una sola vez en el log
EVENTOS_OBJETIVO = ("Dragon", "Baron", "Herald", "Horde", "Atakhan", "Turret", "Inhib")
ORDEN_POSICIONES = {"TOP": 0, "JUNGLE": 1, "MIDDLE": 2, "BOTTOM": 3, "UTILITY": 4}
DRAGONES = {
    "Fire": "Infernal", "Water": "Océano", "Earth": "Montaña", "Air": "Nube",
    "Hextech": "Hextech", "Chemtech": "Quimtech", "Elder": "Ancestral",
}
POSICIONES = {"TOP": "Top", "JUNGLE": "Jungla", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Soporte"}
ROL = {"TOP": "top", "JUNGLE": "jungla", "MIDDLE": "mid", "BOTTOM": "tirador", "UTILITY": "soporte"}
# Hasta el minuto 14 caen las placas de las torres: es la fase de líneas, cuando a cada uno le importa su
# línea y quién puede llegar a ella. Antes, la IA le hablaba al soporte del top enemigo en el minuto 4.
FIN_FASE_LINEAS = 14 * 60
ABAJO = {"BOTTOM", "UTILITY"}
# gameMode de la Live Client Data API -> nombre en español (el de las notas del parche de Riot).
MODOS = {
    "CLASSIC": "Grieta del Invocador", "SWIFTPLAY": "Swiftplay", "ARAM": "ARAM", "KIWI": "ARAM: Caos",
    "URF": "URF", "ARURF": "ARURF", "ONEFORALL": "Uno para todos", "CHERRY": "Arena",
    "PRACTICETOOL": "Herramienta de práctica", "TUTORIAL": "Tutorial",
}
MODOS_ARAM = {"ARAM", "KIWI"}
MAPA_ARAM = 12  # el Abismo de los Lamentos: ahí se juega todo ARAM, también sus variantes
NOMBRES_EVENTO = {
    "HordeKill": "larva del Vacío", "HeraldKill": "Heraldo de la Grieta", "BaronKill": "Barón Nashor",
    "AtakhanKill": "Atakhan", "InhibRespawningSoon": "un inhibidor está por reaparecer",
    "InhibRespawned": "reapareció un inhibidor",
}


def mmss(segundos):
    s = int(segundos or 0)
    return f"{s // 60:02d}:{s % 60:02d}"


def nombres_de(p):
    return {n for n in (p.get("riotId"), p.get("riotIdGameName"), p.get("summonerName")) if n}


def _equipo_en_nombre(nombre):
    """ORDER o CHAOS si el id lo dice: T1/T2 (torres e inhibidores), T100/T200 (súbditos) u Order/Chaos."""
    n = nombre or ""
    if re.search(r"(?:^|_)T1(?:_|$)|T100(?!\d)|order", n, re.I):
        return "ORDER"
    if re.search(r"(?:^|_)T2(?:_|$)|T200(?!\d)|chaos", n, re.I):
        return "CHAOS"
    return None


def dueno_estructura(nombre):
    """Turret_T1_... / Barracks_T1_... pertenecen a ORDER; T2 a CHAOS. None si el id no lo dice."""
    return _equipo_en_nombre(nombre)


def carril_estructura(nombre):
    """Carril de una torre o inhibidor según su id: Turret_T1_L_03_A, Barracks_T2_R1 (L=top, C=mid, R=bot).

    En las torres, C agrupa mid y las de la base, así que ahí no se afirma ningún carril. El juego actual usa
    otro formato (Turret_TOrder_L1_P3_..., Inhib_TChaos_L1_P1_...): todavía no se sabe qué número es cada carril
    en la Grieta, así que con ese formato no se afirma ninguno (se anota en el log para comprobarlo).
    """
    partes = (nombre or "").split("_")
    if len(partes) < 3 or not partes[2]:
        return None
    tipo = partes[0].lower()
    if tipo == "turret":
        return {"L": "top", "R": "bot"}.get(partes[2].upper())
    if tipo == "barracks":
        return {"L": "top", "C": "mid", "R": "bot"}.get(partes[2][:1].upper())
    return None


def modo_es_aram(modo, mapa=None):
    """ARAM o una variante (ARAM: Caos es el modo KIWI), todas en el Abismo de los Lamentos."""
    return (modo or "").upper() in MODOS_ARAM or mapa == MAPA_ARAM


def nombre_modo(modo, mapa=None):
    """'KIWI' -> 'ARAM: Caos', 'CLASSIC' -> 'Grieta del Invocador'."""
    modo = (modo or "").upper()
    if modo in MODOS:
        return MODOS[modo]
    if mapa == MAPA_ARAM:
        return "ARAM"
    if mapa == 11:
        return "Grieta del Invocador"
    return modo.title() or "modo desconocido"


def es_aram(c):
    return modo_es_aram(c.gd.get("gameMode"), c.gd.get("mapNumber"))


def nombre_modo_de(c):
    return nombre_modo(c.gd.get("gameMode"), c.gd.get("mapNumber"))


def posicion(p, aram=False):
    """TOP, JUNGLE... o "" si no tiene. En ARAM y Swiftplay el juego manda "NONE" (y en ARAM no hay posiciones):
    tomarlo como una posición más emparejaba al jugador con un "rival directo" cualquiera."""
    pos = (p.get("position") or "").upper()
    return pos if pos in POSICIONES and not aram else ""


def nombre_interno(p):
    """'game_character_displayname_MonkeyKing' -> 'MonkeyKing' (el id que usa Data Dragon)."""
    raw = p.get("rawChampionName") or ""
    prefijo = "game_character_displayname_"
    return raw[len(prefijo):] if raw.startswith(prefijo) else p.get("championName", "")


class CampeonesFijos:
    """El campeón de cada jugador, fijo durante toda la partida.

    Neeko se disfraza de un campeón de su equipo y la Live Client Data API la reporta como ese campeón: en una
    partida real, el soporte enemigo apareció como un segundo Twitch y la IA aconsejó contra "Twitch". Un jugador
    no cambia de campeón en una partida, así que se recuerda el primero que se vio y se corrige cada lectura.
    La clave del jugador (su equipo y su Riot ID) queda solo en memoria y se borra con cada partida nueva.
    """
    CAMPOS = ("championName", "rawChampionName", "rawSkinName", "skinName", "skinID")

    def __init__(self):
        self._vistos = {}

    def reiniciar(self):
        self._vistos = {}

    def aplicar(self, data):
        for i, p in enumerate(data.get("allPlayers") or []):
            clave = (p.get("team"), p.get("riotId") or p.get("summonerName") or i)
            fijo = self._vistos.get(clave)
            if fijo is None:
                self._vistos[clave] = {k: p[k] for k in self.CAMPOS if k in p}
            elif fijo.get("championName") != p.get("championName"):
                if not fijo.get("_avisado"):
                    fijo["_avisado"] = True
                    log.info("La API reporta a %s como %s (un disfraz): se sigue usando %s",
                             fijo.get("championName"), p.get("championName"), fijo.get("championName"))
                p.update({k: v for k, v in fijo.items() if not k.startswith("_")})
        return data


class Contexto:
    """Lo que hace falta para interpretar una lectura de allgamedata desde el punto de vista del jugador."""

    def __init__(self, data):
        self.ap = data.get("activePlayer", {})
        self.jugadores = data.get("allPlayers", [])
        self.gd = data.get("gameData", {})
        self.eventos = data.get("events", {}).get("Events", [])

        mi_id = self.ap.get("riotId") or self.ap.get("summonerName") or ""
        self.yo = next((p for p in self.jugadores if mi_id in nombres_de(p)), None)
        self.mi_equipo = self.yo.get("team") if self.yo else None

        self.equipo_de, self.campeon_de = {}, {}
        for p in self.jugadores:
            for n in nombres_de(p):
                self.equipo_de[n] = p.get("team")
                self.campeon_de[n] = p.get("championName", n)

        self.aliados = [p for p in self.jugadores if p.get("team") == self.mi_equipo and p is not self.yo]
        self.enemigos = [p for p in self.jugadores if p.get("team") != self.mi_equipo]
        self.objetivos = [e for e in self.eventos if any(k in e.get("EventName", "") for k in EVENTOS_OBJETIVO)]
        self.fin = next((e for e in self.eventos if e.get("EventName") == "GameEnd"), None)

    @property
    def segundos(self):
        return float(self.gd.get("gameTime") or 0)

    def lado_equipo(self, equipo):
        """'aliado' / 'enemigo' respecto al jugador (si no se sabe su equipo, ORDER cuenta como aliado)."""
        if not equipo:
            return None
        return "aliado" if equipo == (self.mi_equipo or "ORDER") else "enemigo"

    def lado(self, nombre):
        eq = self.equipo_de.get(nombre)
        if not eq or not self.mi_equipo:
            return ""
        return " (aliado)" if eq == self.mi_equipo else " (enemigo)"

    def dueno_de(self, e):
        """Equipo dueño (ORDER/CHAOS) de la torre o inhibidor de un evento: lo dice su id o, si no, es el
        contrario del que la destruyó (un campeón o un súbdito, que se llaman Minion_T100... o Minion_T200...)."""
        nombre = e.get("EventName", "")
        estructura = e.get(nombre) or ""
        dueno = dueno_estructura(estructura)
        formato_conocido = re.match(r"(?:Turret|Barracks)_T[12]_", estructura)
        if dueno and not formato_conocido and estructura not in _estructuras_avisadas:
            # Formato sin carril conocido: se anota el id y el minuto (nunca nombres de jugadores) para poder
            # compararlo con el historial del cliente y saber qué carril es cada número.
            _estructuras_avisadas.add(estructura)
            log.info("Estructura destruida: %r en el minuto %s (mapa %s)", estructura, mmss(e.get("EventTime")),
                     self.gd.get("mapNumber"))
        if dueno:
            return dueno
        killer = e.get("KillerName") or ""
        destructor = self.equipo_de.get(killer)
        if not destructor and "minion" in killer.lower():
            destructor = _equipo_en_nombre(killer)
        if estructura not in _estructuras_avisadas:
            # Solo el id de la estructura y qué tipo de cosa la destruyó: nunca el nombre de un jugador.
            _estructuras_avisadas.add(estructura)
            tipo = ("un jugador" if killer in self.equipo_de else killer if "minion" in killer.lower()
                    else "otra cosa")
            log.info("No reconozco el equipo de la estructura %r (evento %s, claves %s, destruida por %s); "
                     "se deduce por quién la destruyó: %s", estructura, nombre, sorted(e), tipo, destructor or "no se sabe")
        return CONTRARIO.get(destructor)

    def lado_evento(self, e):
        nombre = e.get("EventName", "")
        if nombre in ("TurretKilled", "InhibKilled"):
            dueno = self.dueno_de(e)
            if not dueno:
                return None
            return "enemigo" if self.lado_equipo(dueno) == "aliado" else "aliado"  # quién la destruyó
        return self.lado_equipo(self.equipo_de.get(e.get("KillerName", "")))

    def texto_evento(self, e):
        t = mmss(e.get("EventTime"))
        nombre = e.get("EventName", "")
        killer = e.get("KillerName", "")
        quien = self.campeon_de.get(killer, killer)
        if nombre == "ChampionKill":
            victima = e.get("VictimName", "")
            return f"{t} {quien}{self.lado(killer)} mató a {self.campeon_de.get(victima, victima)}{self.lado(victima)}"
        if nombre in ("TurretKilled", "InhibKilled"):
            estructura = e.get("TurretKilled") or e.get("InhibKilled") or ""
            dueno = self.dueno_de(e)
            torre = nombre == "TurretKilled"
            texto = "una torre" if torre else "un inhibidor"
            if dueno and self.mi_equipo:
                aliado = dueno == self.mi_equipo
                texto += (" aliada" if aliado else " enemiga") if torre else (" aliado" if aliado else " enemigo")
            carril = carril_estructura(estructura)
            return f"{t} cayó {texto}" + (f" de {carril}" if carril else "")
        robado = " ROBADO" if str(e.get("Stolen")).lower() == "true" else ""
        if nombre == "DragonKill":
            tipo = DRAGONES.get(e.get("DragonType"), e.get("DragonType", "?"))
            return f"{t} dragón {tipo}{robado} para {quien}{self.lado(killer)}"
        legible = NOMBRES_EVENTO.get(nombre, nombre)
        if killer:
            return f"{t} {legible}{robado} para {quien}{self.lado(killer)}"
        return f"{t} {legible}"


# ---------------------------------------------------------------------------
# Resumen de texto para la IA
# ---------------------------------------------------------------------------

def linea_jugador(p, aram=False):
    """En ARAM sin posición, CS ni visión: con esos datos a la vista, un modelo pequeño habla de farmear."""
    sc = p.get("scores", {})
    objetos = []
    for i in p.get("items", []):
        nombre = i.get("displayName", "?")
        cantidad = i.get("count", 1)
        objetos.append(f"{nombre} x{cantidad}" if cantidad and cantidad > 1 else nombre)
    hechizos = p.get("summonerSpells", {})
    hs = "/".join(hechizos.get(k, {}).get("displayName", "?") for k in ("summonerSpellOne", "summonerSpellTwo"))
    estado = f"MUERTO, reaparece en {int(p.get('respawnTimer', 0))} s" if p.get("isDead") else "vivo"
    if aram:
        return (f"{p.get('championName', '?')} nivel {p.get('level')} | "
                f"KDA {sc.get('kills', 0)}/{sc.get('deaths', 0)}/{sc.get('assists', 0)} | {estado} | hechizos {hs} | "
                f"objetos: {', '.join(objetos) or 'ninguno'}")
    return (
        f"{p.get('championName', '?')} [{posicion(p) or 'sin posición'}] nivel {p.get('level')} | "
        f"KDA {sc.get('kills', 0)}/{sc.get('deaths', 0)}/{sc.get('assists', 0)} | CS {sc.get('creepScore', 0)} | "
        f"visión {sc.get('wardScore', 0):.0f} | {estado} | hechizos {hs} | "
        f"objetos: {', '.join(objetos) or 'ninguno'}"
    )


def _comparar(n, singular, plural):
    """Diferencia entre el jugador y su rival dicha en palabras: 'le llevas 2 niveles', 'te lleva 14 CS'."""
    if n > 0:
        return f"le llevas {n} {singular if n == 1 else plural}"
    if n < 0:
        return f"te lleva {-n} {singular if n == -1 else plural}"
    return f"igualados en {plural.removeprefix('de ')}"


def _veredicto(diferencia, umbral, delante, detras, parejo):
    if diferencia >= umbral:
        return delante
    if diferencia <= -umbral:
        return detras
    return parejo


def veredicto_numeros(diferencia):
    """En ARAM: qué significa tener más o menos jugadores vivos que el enemigo (diferencia = tuyos - suyos)."""
    if diferencia >= 2:
        return f"tu equipo tiene {diferencia} jugadores más, buen momento para pelear o empujar la torre"
    if diferencia == 1:
        return "tu equipo tiene uno más, ventaja si pelean juntos"
    if diferencia == 0:
        return "están parejos en número"
    if diferencia == -1:
        return "tu equipo tiene uno menos, mejor no forzar la pelea"
    return f"tu equipo tiene {-diferencia} menos, retrocede y espera a que reaparezcan"


def perfil_dano(enemigos, dd):
    """Reparte a los enemigos en daño físico, daño mágico y tanques. Devuelve (fisicos, magicos, tanques, defensa),
    con defensa 'Armor' o 'SpellBlock' si un tipo de daño domina claramente, o None."""
    fisicos, magicos, tanques = [], [], []
    for p in enemigos:
        interno, nombre = nombre_interno(p), p.get("championName", "?")
        tipo = dd.tipo_dano(interno)
        if dd.es_tanque(interno):
            tanques.append(nombre)
        elif tipo == "mágico":
            magicos.append(nombre)
        elif tipo == "físico":
            fisicos.append(nombre)
    defensa = None
    if len(fisicos) >= len(magicos) + 2:
        defensa = "Armor"
    elif len(magicos) >= len(fisicos) + 2:
        defensa = "SpellBlock"
    return fisicos, magicos, tanques, defensa


def con_rol(j, lado="enemigo"):
    """'Twitch (tirador enemigo)'; sin posición, 'Twitch (enemigo)'."""
    rol = ROL.get(j.get("posicion"))
    return f"{j['campeon']} ({rol + ' ' if rol else ''}{lado})"


def _estado(j):
    return f"muerto, reaparece en {j['respawn']} s" if j["muerto"] else "vivo"


def _frente_a_ti(n, singular, plural):
    """n = lo del rival menos lo tuyo: '1 más que tú', '2 niveles menos que tú', 'igual que tú'."""
    if n == 0:
        return "igual que tú"
    unidad = f" {singular if abs(n) == 1 else plural}" if singular else ""
    return f"{abs(n)}{unidad} {'más' if n > 0 else 'menos'} que tú"


def zona(s, aram=False):
    """Quiénes le importan al jugador ahora. En la fase de líneas: su línea (abajo, los dos de cada lado) y el
    jungla enemigo, que es quien puede llegar a ella. Después, y en ARAM, todo el equipo enemigo."""
    yo = s.get("yo") or {}
    pos = yo.get("posicion") or ""
    z = {"fase_lineas": not aram and bool(pos) and s["segundos"] < FIN_FASE_LINEAS,
         "posicion": pos, "companero": None, "rivales": [], "jungla": None}
    if not z["fase_lineas"]:
        return z
    if pos in ABAJO:
        z["companero"] = next((j for j in s["aliados"] if not j["es_yo"] and j["posicion"] in ABAJO - {pos}), None)
        # El rival directo (el de su misma posición) primero.
        z["rivales"] = sorted((j for j in s["enemigos"] if j["posicion"] in ABAJO), key=lambda j: j["posicion"] != pos)
    else:
        z["rivales"] = [j for j in s["enemigos"] if j["posicion"] == pos]
    if pos != "JUNGLE":
        z["jungla"] = next((j for j in s["enemigos"] if j["posicion"] == "JUNGLE"), None)
    return z


def amenazas(s, z, cuantas=1):
    """Los enemigos más peligrosos para el jugador: los mejor equipados y con más kills de su zona en la fase
    de líneas; después, de todo el equipo enemigo."""
    candidatos = (z["rivales"] + ([z["jungla"]] if z["jungla"] else [])) if z["fase_lineas"] else s["enemigos"]
    return sorted(candidatos, key=lambda j: j["valor"] + 300 * j["k"], reverse=True)[:cuantas]


def por_que_amenaza(j, yo, dd=None):
    """El porqué de una amenaza, con datos que el jugador ve con Tab: nivel, KDA, oro y objetos terminados."""
    partes = [f"nivel {j['nivel']} ({_frente_a_ti(j['nivel'] - yo['nivel'], 'nivel', 'niveles')})",
              f"KDA {j['k']}/{j['d']}/{j['a']}",
              f"{j['valor']} de oro en objetos ({_frente_a_ti(j['valor'] - yo['valor'], None, None)})"]
    if dd:
        terminados = [o["nombre"] for o in j["objetos"] if dd.tipo_objeto(o["id"]) == "terminado"]
        partes.append(f"objetos terminados: {', '.join(terminados)}" if terminados else "sin objetos terminados")
    return ", ".join(partes)


def claves(data, dd=None, con_compras=True, salida=None, plan=None):
    """Lo más importante, ya calculado, para el principio del resumen.

    Un modelo pequeño se equivoca mucho si tiene que deducir de las tablas quién es el jugador, quién es su
    rival o quién va mejor; con esto solo tiene que leerlo. Todo sale de lo que el jugador ve en el juego
    (el marcador con Tab y la tienda), nada de cooldowns ni avisos de picos de poder.

    Con salida (un dict), deja en salida["compra"] lo que puede comprar, para corregir el consejo y la voz
    (ver prompts.ajustar_compra): {"objetos": [{"nombre", "costo"}], "ya": bool, "nada": razón o None,
    "para": el objeto de la build al que apuntan esas partes, o None}.

    Con plan (build.armar_plan: la build de OP.GG), la compra sigue esa build; sin él, lo que mejor le encaja de
    la tienda según su clase.
    """
    c = Contexto(data)
    if not c.yo:
        return []
    s = estadisticas(data, dd)
    yo, rival = s["yo"], s["rival"]
    interno = nombre_interno(c.yo)
    dano = dd.tipo_dano(interno) if dd else None
    l = []

    aram = es_aram(c)
    pos = POSICIONES.get(yo["posicion"]) or (None if aram else "posición desconocida")
    clase = "tanque" if dd and dd.es_tanque(interno) else f"de daño {dano}" if dano else None
    detalles = ", ".join(x for x in (pos, clase) if x)
    estado = f"estás MUERTO (reapareces en {yo['respawn']} s)" if yo["muerto"] else "estás vivo"
    l.append(f"- Eres {yo['campeon']}{f' ({detalles})' if detalles else ''}, nivel {yo['nivel']}; "
             f"{estado}; tienes {yo['oro']} de oro sin gastar.")
    if aram:
        l.append(f"- Es {nombre_modo_de(c)}: un solo carril y peleas de 5 contra 5, sin jungla, dragones ni Barón. Solo "
                 "puedes comprar cuando mueres (o en la plataforma al empezar): no hay que volver a base.")
        vivos_a = sum(not j["muerto"] for j in s["aliados"])
        vivos_e = sum(not j["muerto"] for j in s["enemigos"])
        l.append(f"- Vivos ahora: tu equipo {vivos_a} de {len(s['aliados'])}, enemigos {vivos_e} de "
                 f"{len(s['enemigos'])}: {veredicto_numeros(vivos_a - vivos_e)}.")
        if not yo["muerto"] and yo.get("vida_max"):
            vida = round(100 * yo["vida"] / yo["vida_max"])
            l.append(f"- Tu vida: {vida} % ({'baja' if vida < 35 else 'media' if vida < 70 else 'alta'}).")
    otros = [j["campeon"] for j in s["aliados"] if not j["es_yo"]]
    l.append(f"- Tus aliados: {', '.join(otros) or 'ninguno'}. Tus enemigos: "
             f"{', '.join(j['campeon'] for j in s['enemigos']) or 'ninguno'}.")

    if rival:
        r = rival
        cs = f"visión {r['vision']}" if yo["posicion"] == "UTILITY" else f"{r['cs']} CS"
        l.append(f"- Tu rival directo es {r['campeon']}: nivel {r['nivel']}, KDA {r['k']}/{r['d']}/{r['a']}, "
                 f"{cs}, {'muerto ahora' if r['muerto'] else 'vivo'}.")
        veredicto = _veredicto(yo["valor"] - r["valor"], 700, f"vas por delante de {r['campeon']}",
                               f"vas por detrás de {r['campeon']}", f"vas parejo con {r['campeon']}")
        # En palabras y no con signos (+1, -14): los modelos pequeños leen mal quién le lleva ventaja a quién.
        # Al soporte no se le compara el CS (no farmea): con "te lleva 30 CS" la IA le hablaba de farmear.
        segundo = (_comparar(yo['vision'] - r['vision'], 'de visión', 'de visión') if yo["posicion"] == "UTILITY"
                   else _comparar(yo['cs'] - r['cs'], 'CS', 'CS'))
        l.append(f"- Contra {r['campeon']}: {_comparar(yo['nivel'] - r['nivel'], 'nivel', 'niveles')}, "
                 f"{segundo} y "
                 f"{_comparar(yo['valor'] - r['valor'], 'de oro en objetos', 'de oro en objetos')} "
                 f"(tú {yo['valor']}, {r['campeon']} {r['valor']}): {veredicto}.")
    elif not aram:
        l.append("- No hay un enemigo con tu misma posición: no tienes un rival directo claro.")

    z = zona(s, aram)
    if z["fase_lineas"]:
        def con_estado(j):
            return f"{con_rol(j)[:-1]}, nivel {j['nivel']}, {_estado(j)})"
        inicio = "- Tu zona ahora (fase de líneas, hasta el minuto 14): "
        rivales = " y ".join(con_estado(j) for j in z["rivales"]) or "nadie a la vista"
        if z["posicion"] in ABAJO:
            companero = f"{z['companero']['campeon']} (tu {ROL[z['companero']['posicion']]})" if z["companero"] else "tu compañero"
            texto = f"la línea de abajo, 2 contra 2: tú y {companero} contra {rivales}."
        elif z["posicion"] == "JUNGLE":
            texto = f"la jungla; tu rival es {rivales}."
        else:
            texto = f"la línea de {POSICIONES[z['posicion']]}, 1 contra 1 contra {rivales}."
        if z["jungla"]:
            texto += f" Puede llegar a tu línea: {con_estado(z['jungla'])}."
        l.append(inicio + texto)
    elif not aram and z["posicion"]:
        l.append("- Ya terminó la fase de líneas (minuto 14 o más): ahora cuentan las peleas en equipo y los objetivos.")

    a, e = s["equipos"]["aliado"], s["equipos"]["enemigo"]
    # También en palabras: con "0-1" los modelos pequeños no saben de quién es cada número.
    partes = [f"kills: tu equipo {a['kills']}, enemigos {e['kills']}"]
    if a["dragones"] or e["dragones"]:
        partes.append(f"dragones: tu equipo {len(a['dragones'])}, enemigos {len(e['dragones'])}")
    for campo, nombre in (("torres", "torres destruidas"), ("inhibidores", "inhibidores destruidos"),
                          ("larvas", "larvas"), ("heraldos", "Heraldo"), ("barones", "Barón"), ("atakhan", "Atakhan")):
        if a[campo] or e[campo]:
            partes.append(f"{nombre}: tu equipo {a[campo]}, enemigos {e[campo]}")
    equipo = _veredicto(a["valor"] - e["valor"], 2000, "tu equipo va por delante", "tu equipo va por detrás",
                        "la partida está pareja")
    l.append(f"- Marcador: {'; '.join(partes)}. Oro en objetos: tu equipo {a['valor']}, enemigos {e['valor']}: "
             f"{equipo}.")

    muertos = [f"{j['campeon']} ({j['respawn']} s)" for j in s["enemigos"] if j["muerto"]]
    if muertos:
        l.append("- Enemigos muertos ahora: " + ", ".join(muertos) + ".")
    muertos = [f"{j['campeon']} ({j['respawn']} s)" for j in s["aliados"] if j["muerto"] and not j["es_yo"]]
    if muertos:
        l.append("- Aliados muertos ahora: " + ", ".join(muertos) + ".")

    peligrosos = amenazas(s, z, 1 if z["fase_lineas"] or aram else 2)
    if peligrosos:
        if aram:
            inicio = "- El enemigo mejor equipado (la mayor amenaza): "
        elif z["fase_lineas"]:
            inicio = "- Amenaza principal en tu zona: "
        else:
            inicio = "- Amenazas principales: " if len(peligrosos) > 1 else "- Amenaza principal: "
        l.append(inicio + "; ".join(f"{con_rol(j)}: {por_que_amenaza(j, yo, dd)}" for j in peligrosos) + ".")
    if salida is not None:
        # Los campeones cuyas habilidades van en el resumen: el jugador y dos enemigos, los de su línea (o su
        # rival y el jungla) y después su rival y la amenaza principal. Con más, el consejo tardaba 3 s más.
        enemigos = list(z["rivales"]) + ([z["jungla"]] if z["jungla"] else [])
        if not z["fase_lineas"]:
            enemigos = ([rival] if rival else []) + peligrosos
        vistos, kits = set(), [(f"{yo['campeon']} (tú)", yo["icono"], False)]
        for j in enemigos:
            if j["campeon"] not in vistos and len(vistos) < 2:
                vistos.add(j["campeon"])
                extra = ", tu rival directo" if rival and j is rival else ""
                kits.append((f"{con_rol(j)[:-1]}{extra})", j["icono"], True))
        salida["kits"] = kits

    defensa = None
    if dd and c.enemigos:
        fisicos, magicos, tanques, defensa = perfil_dano(c.enemigos, dd)
        partes = []
        if fisicos:
            partes.append(f"{len(fisicos)} de daño físico ({', '.join(fisicos)})")
        if magicos:
            partes.append(f"{len(magicos)} de daño mágico ({', '.join(magicos)})")
        if tanques:
            partes.append(f"{len(tanques)} tanque{'s' if len(tanques) > 1 else ''} ({', '.join(tanques)})")
        conclusion = {"Armor": "la armadura te rinde más que la resistencia mágica",
                      "SpellBlock": "la resistencia mágica te rinde más que la armadura"}.get(defensa, "daño mixto")
        if partes:
            l.append(f"- Equipo enemigo: {'; '.join(partes)}. Conclusión: {conclusion}.")

    if dd and con_compras and plan and (dd.listo.is_set() and dd.version):
        mios = [i.get("itemID") for i in c.yo.get("items", []) if i.get("slot") != 6]  # el 6 es el trinket
        compra, lineas = _compra_build(plan, mios, yo["oro"], dd, c.segundos,
                                       ya=not aram or yo["muerto"] or c.segundos < 60)
        l.extend(lineas)
        if salida is not None:
            salida["compra"] = compra
    elif dd and dano and con_compras and (dd.listo.is_set() and dd.version):
        mios = [i.get("itemID") for i in c.yo.get("items", []) if i.get("slot") != 6]  # el 6 es el trinket
        usa_mana = (c.ap.get("championStats", {}).get("resourceType") or "").upper() == "MANA"
        sugerencias = dd.compras(yo["oro"], mios, dano, dd.etiquetas(interno), usa_mana=usa_mana,
                                 defensa=defensa, mapa=c.gd.get("mapNumber") or 11)
        # En ARAM solo se compra al morir (o en la plataforma, al empezar).
        ya = not aram or yo["muerto"] or c.segundos < 60
        compra = {"objetos": [{"nombre": o["nombre"], "costo": o["costo"]} for o in sugerencias],
                  "ya": ya, "nada": None}
        if sugerencias:
            textos = []
            for o in sugerencias:
                detalle = ", ".join(o["stats"])
                if o["termina"]:
                    detalle += "; más barato por componentes que ya llevas"
                if o["hacia"]:
                    detalle += f"; camino a {o['hacia']}, que usa algo que ya llevas"
                textos.append(f"{o['nombre']} por {o['costo']} de oro" + (f" ({detalle.strip('; ')})" if detalle else ""))
            cuando = "puedes comprar ya" if ya else "la próxima vez que mueras podrás comprar"
            l.append(f"- Con tus {yo['oro']} de oro {cuando}: {'; '.join(textos)}."
                     + (" El primero es el que más te conviene." if len(textos) > 1 else ""))
        else:
            # Sin nada que comprar, la razón exacta: con el inventario lleno, "junta más oro" no sirve de nada.
            if len(mios) >= 6 and all(dd.tipo_objeto(i) for i in mios):
                compra["nada"] = "ya tienes los 6 espacios con objetos terminados"
            elif len(mios) >= 6:
                compra["nada"] = (f"tienes los 6 espacios ocupados y con {yo['oro']} de oro todavía no alcanza para "
                                  "terminar lo que llevas")
            else:
                compra["nada"] = f"con {yo['oro']} de oro todavía no alcanza para ningún objeto útil"
            l.append(f"- Nada que comprar: {compra['nada']}.")
        if salida is not None:
            salida["compra"] = compra
    return l


def _y(nombres):
    nombres = list(nombres)
    return ", ".join(nombres[:-1]) + " y " + nombres[-1] if len(nombres) > 1 else "".join(nombres)


def _compra_build(plan, mios, oro, dd, segundos, ya):
    """(compra para salida["compra"], líneas de CLAVES) siguiendo la build de OP.GG: en qué va, cuál es el siguiente
    objeto y qué comprar ya con el oro que tiene (el objeto entero si alcanza, si no, sus partes)."""
    b = progreso_build(plan, mios, oro, dd, segundos)
    cuando = "puedes comprar ya" if ya else "la próxima vez que mueras podrás comprar"
    linea = LINEA_BUILD.get(plan["linea_build"])
    fuente = f"la más jugada de {plan['nombre_campeon']}{f' en {linea}' if linea else ''} según OP.GG"
    sig = b["pasos"][b["siguiente"]] if b["siguiente"] is not None else None
    orden = "; ".join(f"{k + 1}. {p['nombre']}" + (" (ya lo tienes)" if p["hecho"] else " (el siguiente)" if p is sig else "")
                      for k, p in enumerate(b["pasos"]))
    l = [f"- Tu build ({fuente}): {orden}."]
    compra = {"objetos": [{"nombre": o["nombre"], "costo": o["costo"]} for o in b["ahora"]], "ya": ya, "nada": None,
              "para": sig["nombre"] if sig and b["ahora"] and not b["ahora_completo"] and not b["empezando"] else None}
    if b["empezando"]:
        partes = [con_cantidad(o["nombre"], o["cantidad"]) for o in b["ahora"]]
        l.append(f"- Al empezar {cuando} lo inicial de tu build: {_y(partes)}. Después, tu primer objeto es "
                 f"{b['pasos'][0]['nombre']}." if b["pasos"] else f"- Al empezar {cuando}: {_y(partes)}.")
    elif sig is None:
        compra["nada"] = "ya completaste tu build"
        l.append("- Nada que comprar: ya completaste tu build.")
    elif b["ahora_completo"]:
        l.append(f"- Con tus {oro} de oro {cuando} {sig['nombre']}: te cuesta {b['le_falta']} de oro con lo que ya llevas.")
    elif b["ahora"]:
        partes = _y(f"{o['nombre']} ({o['costo']} de oro)" for o in b["ahora"])
        gasto = sum(o["costo"] for o in b["ahora"])
        l.append(f"- Con tus {oro} de oro {cuando} {partes}, {'partes' if len(b['ahora']) > 1 else 'una parte'} de "
                 f"{sig['nombre']}; para terminarlo después te faltarán {b['le_falta'] - gasto} de oro.")
    elif b["lleno"]:
        compra["nada"] = (f"tienes los 6 espacios ocupados y con {oro} de oro todavía no alcanza para avanzar "
                          f"{sig['nombre']}, el siguiente de tu build")
        l.append(f"- Nada que comprar: {compra['nada']}.")
    else:
        compra["nada"] = (f"con {oro} de oro todavía no alcanza: a {sig['nombre']}, el siguiente de tu build, le faltan "
                          f"{b['le_falta']} de oro con lo que ya llevas")
        l.append(f"- Nada que comprar: {compra['nada']}.")
    if plan["cambios"]:
        l.append("- La build está ajustada a este equipo enemigo: " + " ".join(plan["cambios"]))
    return compra, l


def texto_habilidades(kits, dd):
    """La sección HABILIDADES para la IA: qué hace cada habilidad, de Data Dragon (lo mismo que se lee en el
    juego). kits: [(rótulo, id del campeón, es_enemigo)]. Del jugador, sin su pasiva (la conoce); de los
    enemigos, todo y el consejo de Riot para jugar contra ellos. Sin enfriamientos: nada de seguir tiempos.
    Sin esto, el modelo inventaba combos ("presiona Q-W-E") y no sabía decir por qué un rival es peligroso."""
    if not dd:
        return []
    l = []
    for rotulo, cid, enemigo in kits:
        kit = dd.describir_kit(cid, "PQWER" if enemigo else "QWER")
        if kit:
            l.append(f"- {rotulo}: {kit}")
            contra = dd.consejo_contra(cid) if enemigo else None
            if contra:
                l.append(f"  Riot aconseja contra {rotulo.split(' (')[0]}: {contra}")
    if not l:
        return []
    return ["HABILIDADES (datos oficiales de Riot; si nombras una habilidad, usa su letra y su nombre de aquí):"] + l


def texto_definitivas(enemigos, dd):
    """Una línea por enemigo con su definitiva (R), para que las win conditions digan por qué es una amenaza.
    enemigos: [(nombre visible, id del campeón)]."""
    lineas = [f"  {nombre}: {kit}" for nombre, cid in enemigos
              if dd and (kit := dd.describir_kit(cid, "R"))]
    return (["Definitivas de los enemigos (datos oficiales de Riot):"] + lineas) if lineas else []


def resumir(data, dd=None, plan=None):
    """Convierte allgamedata en un texto corto y extrae el estado que dispara consultas.

    Con dd (Data Dragon) el texto empieza con las HABILIDADES del jugador y de los enemigos que más le importan, y
    el estado de la partida (desde INICIO_ESTADO) trae las CLAVES ya calculadas: rival, diferencias, daño enemigo
    y qué puede comprar (siguiendo su build de OP.GG si hay plan).
    """
    c = Contexto(data)
    ap, yo = c.ap, c.yo

    def kills(equipo):
        return sum(p.get("scores", {}).get("kills", 0) for p in equipo)

    aram = es_aram(c)
    info = {}
    lista = claves(data, dd, salida=info, plan=plan)
    # Las HABILIDADES primero: casi no cambian en toda la partida, y el modelo local retoma el pedido anterior
    # desde lo que no cambió (ver prompts.contenido_coach). Lo que cambia empieza en INICIO_ESTADO.
    l = texto_habilidades(info.get("kits", []), dd)
    if l:
        l.append("")
    l.append(f"{INICIO_ESTADO} {mmss(c.segundos)} | modo {nombre_modo_de(c)}"
             + (" (ARAM: un solo carril en el Abismo de los Lamentos, peleas de 5 contra 5)" if aram else ""))
    l.append(f"Marcador de kills: mi equipo {kills(c.aliados) + (kills([yo]) if yo else 0)} - enemigos {kills(c.enemigos)}")
    if lista:
        l.append("")
        l.append("CLAVES (calculadas por la app a partir de los datos; son correctas, úsalas tal cual):")
        l.extend(lista)
    l.append("")
    if lista:
        l.append("DETALLE:")

    st = ap.get("championStats", {})
    hab = ap.get("abilities", {})
    niveles = " ".join(f"{k}{hab[k].get('abilityLevel', 0)}" for k in ("Q", "W", "E", "R") if k in hab)
    runa = ap.get("fullRunes", {}).get("keystone", {}).get("displayName", "?")
    l.append(f"YO (equipo {c.mi_equipo or '?'}):")
    if yo:
        l.append("  " + linea_jugador(yo, aram))
    l.append(f"  oro actual {int(ap.get('currentGold', 0))} | habilidades {niveles or '?'} | runa clave {runa}")
    l.append(
        f"  vida {int(st.get('currentHealth', 0))}/{int(st.get('maxHealth', 0))} | "
        f"recurso {int(st.get('resourceValue', 0))}/{int(st.get('resourceMax', 0))} {st.get('resourceType', '')} | "
        f"AD {int(st.get('attackDamage', 0))} | AP {int(st.get('abilityPower', 0))} | "
        f"armadura {int(st.get('armor', 0))} | RM {int(st.get('magicResist', 0))}"
    )

    l.append("")
    l.append("ALIADOS:")
    l.extend("  " + linea_jugador(p, aram) for p in c.aliados)
    l.append("ENEMIGOS:")
    l.extend("  " + linea_jugador(p, aram) for p in c.enemigos)

    peleas = [e for e in c.eventos if e.get("EventName") == "ChampionKill"][-8:]
    if c.objetivos:
        l.append("")
        l.append("TORRES E INHIBIDORES:" if aram else "OBJETIVOS Y ESTRUCTURAS:")
        l.extend("  " + c.texto_evento(e) for e in c.objetivos)
    if peleas:
        l.append("ÚLTIMAS KILLS:")
        l.extend("  " + c.texto_evento(e) for e in peleas)

    estado = {
        "muerto": bool(yo and yo.get("isDead")),
        "ultimo_objetivo": max((e.get("EventID", -1) for e in c.objetivos), default=-1),
        "minuto": mmss(c.segundos),
        "segundos": c.segundos,
        "terminada": c.fin.get("Result", "terminada") if c.fin else None,
        "aram": aram,
        "compra": info.get("compra"),  # None si no se sabe (sin los datos de la tienda)
        # Para corregir la respuesta (prompts.corregir_habilidades y corregir_juega_a): los nombres de los
        # campeones y su id de Data Dragon.
        "campeones": {"yo": nombre_interno(yo) if yo else None,
                      "aliados": [(p.get("championName"), nombre_interno(p)) for p in c.aliados],
                      "enemigos": [(p.get("championName"), nombre_interno(p)) for p in c.enemigos]},
    }
    return "\n".join(l), estado


# ---------------------------------------------------------------------------
# Estadísticas para la interfaz
# ---------------------------------------------------------------------------

def _jugador(p, dd, es_yo=False, aram=False):
    sc = p.get("scores", {})
    objetos, valor = [], 0
    for i in p.get("items", []):
        cantidad = i.get("count", 1) or 1
        precio = dd.precio(i.get("itemID")) if dd else None
        if precio is None:
            precio = i.get("price") or 0
        valor += precio * cantidad
        objetos.append({"id": i.get("itemID"), "nombre": i.get("displayName", "?"),
                        "cantidad": cantidad, "slot": i.get("slot", 0)})
    interno = nombre_interno(p)
    return {
        "campeon": p.get("championName", "?"),
        "icono": (dd.id_campeon(interno) if dd else None) or interno,
        "posicion": posicion(p, aram),
        "nivel": p.get("level", 0),
        "k": sc.get("kills", 0), "d": sc.get("deaths", 0), "a": sc.get("assists", 0),
        "cs": sc.get("creepScore", 0),
        "vision": round(sc.get("wardScore", 0) or 0),
        "muerto": bool(p.get("isDead")),
        "respawn": int(p.get("respawnTimer", 0) or 0),
        "objetos": sorted(objetos, key=lambda o: o["slot"]),
        "valor": int(valor),
        "es_yo": es_yo,
    }


def _ordenar(jugadores):
    return sorted(jugadores, key=lambda j: ORDEN_POSICIONES.get(j["posicion"], 9))


def estadisticas(data, dd=None):
    """Estadísticas estructuradas de una lectura de allgamedata, listas para la interfaz."""
    c = Contexto(data)
    seg = c.segundos
    minutos = seg / 60

    aram = es_aram(c)
    aliados = [_jugador(p, dd, es_yo=p is c.yo, aram=aram) for p in ([c.yo] if c.yo else []) + c.aliados]
    enemigos = [_jugador(p, dd, aram=aram) for p in c.enemigos]

    def equipo(lista):
        return {"kills": sum(j["k"] for j in lista), "valor": sum(j["valor"] for j in lista),
                "cs": sum(j["cs"] for j in lista), "dragones": [], "barones": 0, "heraldos": 0,
                "larvas": 0, "atakhan": 0, "torres": 0, "inhibidores": 0}

    equipos = {"aliado": equipo(aliados), "enemigo": equipo(enemigos)}
    campos = {"BaronKill": "barones", "HeraldKill": "heraldos", "HordeKill": "larvas",
              "TurretKilled": "torres", "InhibKilled": "inhibidores"}
    eventos = []
    for e in c.eventos:
        nombre = e.get("EventName", "")
        lado = c.lado_evento(e)
        if lado:
            if nombre == "DragonKill":
                equipos[lado]["dragones"].append(DRAGONES.get(e.get("DragonType"), e.get("DragonType", "?")))
            elif nombre in campos:
                equipos[lado][campos[nombre]] += 1
            elif "Atakhan" in nombre:
                equipos[lado]["atakhan"] += 1
        if nombre == "ChampionKill" or e in c.objetivos:
            tipo = "kill" if nombre == "ChampionKill" else (
                "estructura" if nombre in ("TurretKilled", "InhibKilled") else "objetivo")
            eventos.append({"t": mmss(e.get("EventTime")), "texto": c.texto_evento(e).split(" ", 1)[1],
                            "lado": lado, "tipo": tipo})

    yo = None
    rival = None
    if c.yo:
        yo = next(j for j in aliados if j["es_yo"])
        st = c.ap.get("championStats", {})
        hab = c.ap.get("abilities", {})
        kills_equipo = equipos["aliado"]["kills"]
        yo.update({
            "oro": int(c.ap.get("currentGold", 0) or 0),
            "vida": int(st.get("currentHealth", 0) or 0),
            "vida_max": int(st.get("maxHealth", 0) or 0),
            "habilidades": {k: hab[k].get("abilityLevel", 0) for k in ("Q", "W", "E", "R") if k in hab},
            "runa": c.ap.get("fullRunes", {}).get("keystone", {}).get("displayName"),
            "cs_min": round(yo["cs"] / minutos, 1) if minutos >= 1 else None,
            "kp": round(100 * (yo["k"] + yo["a"]) / kills_equipo) if kills_equipo else None,
        })
        if yo["posicion"]:
            rival = next((j for j in enemigos if j["posicion"] == yo["posicion"]), None)

    return {
        "minuto": mmss(seg),
        "segundos": seg,
        "modo": c.gd.get("gameMode", ""),
        "modo_nombre": nombre_modo_de(c),
        "aram": aram,
        "yo": yo,
        "rival": rival,
        "aliados": _ordenar(aliados),
        "enemigos": _ordenar(enemigos),
        "equipos": equipos,
        "eventos": eventos[-15:][::-1],  # los más recientes primero
        "terminada": c.fin.get("Result", "terminada") if c.fin else None,
    }


def composiciones(data, dd=None):
    """Texto con las composiciones de ambos equipos para pedir las win conditions."""
    c = Contexto(data)
    aram = es_aram(c)

    def describir(p):
        interno = nombre_interno(p)
        # A los tanques no se les pone tipo de daño: los valores de Data Dragon no lo reflejan bien.
        dano = dd.tipo_dano(interno) if dd and not dd.es_tanque(interno) else None
        clases = ", ".join(x for x in ("/".join(dd.etiquetas(interno)) if dd else "",
                                       f"daño {dano}" if dano else "") if x)
        pos = POSICIONES.get(posicion(p, aram)) or ("" if aram else "sin posición")
        hechizos = p.get("summonerSpells", {})
        hs = "/".join(hechizos.get(k, {}).get("displayName", "?") for k in ("summonerSpellOne", "summonerSpellTwo"))
        datos = ", ".join(x for x in (pos, clases) if x)
        return f"{p.get('championName', '?')} ({datos + '; ' if datos else ''}hechizos {hs})"

    l = [f"Modo {nombre_modo_de(c)} | minuto {mmss(c.segundos)}"]
    if aram:
        l.append("Es ARAM: una sola línea y peleas de 5 contra 5, sin jungla, dragones ni Barón. Analiza las "
                 "peleas en equipo (iniciación, alcance, poke, aguante), no las líneas ni los objetivos de la Grieta.")
    if c.yo:
        runa = c.ap.get("fullRunes", {}).get("keystone", {}).get("displayName", "?")
        l.append(f"El jugador: {describir(c.yo)}, runa clave {runa}")
    # El jugador ya está arriba: si se repite en la lista de su equipo, el modelo local cree que hay dos.
    n = len(c.aliados)
    l.append(f"Su equipo ({'su compañero' if n == 1 else f'sus {n} compañeros'}):" if c.yo else "Su equipo:")
    l.extend("  " + describir(p) for p in c.aliados)
    l.append("Equipo enemigo:")
    l.extend("  " + describir(p) for p in c.enemigos)
    l.extend(texto_definitivas([(p.get("championName", "?"), nombre_interno(p)) for p in c.enemigos], dd))
    if c.segundos >= 120:
        # Solo lo ya calculado: con todo el detalle (cada kill, cada objetivo) los modelos pequeños
        # confunden quién tomó qué; para un análisis de composición basta con esto.
        lista = claves(data, dd, con_compras=False)
        l.append("")
        if lista:
            l.append(f"La partida ya empezó (minuto {mmss(c.segundos)}). Estado actual, calculado por la app:")
            l.extend(lista)
        else:
            l.append("La partida ya empezó.")
            l.append(resumir(data, dd)[0])
    return "\n".join(l)


def entrada_historial(snap, resultado):
    """Resumen de una partida terminada para el historial."""
    yo = snap.get("yo") or {}
    resultados = {"Win": "Victoria", "Lose": "Derrota"}
    return {
        "fecha": datetime.now().isoformat(timespec="minutes"),
        "campeon": yo.get("campeon"),
        "icono": yo.get("icono"),
        "posicion": yo.get("posicion"),
        "resultado": resultados.get(resultado),
        "k": yo.get("k", 0), "d": yo.get("d", 0), "a": yo.get("a", 0),
        "cs": yo.get("cs", 0),
        "cs_min": round(yo.get("cs", 0) / (snap["segundos"] / 60), 1) if snap.get("segundos", 0) >= 60 else None,
        "vision": yo.get("vision", 0),
        "nivel": yo.get("nivel", 0),
        "duracion": snap.get("minuto"),
        "segundos": snap.get("segundos", 0),
        "modo": snap.get("modo"),
        "aram": bool(snap.get("aram")),
    }
