"""Lo que pasó en una partida, para el reporte del final.

Durante la partida se anota una muestra por minuto (tu CS, nivel, oro en objetos y KDA, la diferencia con
tu rival directo y el marcador de los equipos), los objetos que vas terminando y el tiempo que pasas
muerto. Al terminar se le suman tus muertes, kills y los objetivos, sacados de los eventos del juego.

Solo se guardan tus datos, las diferencias con tu rival y totales por equipo: a los demás jugadores se los
nombra por su campeón, nunca por su nombre de jugador.
"""

from .analisis import DRAGONES, NOMBRES_EVENTO, POSICIONES, Contexto, carril_estructura, es_aram, nombres_de

# Eventos de objetivos que no sirven en el reporte (avisos, no algo que alguien hizo).
EVENTOS_SIN_INTERES = {"InhibRespawningSoon", "InhibRespawned"}
MONSTRUOS = {"HordeKill": "a una larva del Vacío", "HeraldKill": "al Heraldo de la Grieta",
             "BaronKill": "al Barón Nashor", "AtakhanKill": "a Atakhan"}


class Bitacora:
    def __init__(self):
        self.muestras = []        # una por minuto de juego
        self.compras = []         # objetos terminados y botas, con el segundo en que aparecieron
        self.tiempo_muerto = 0.0  # segundos
        self._vistos = set()
        self._muerto = False
        self._minuto = -1
        self._primera = True

    def registrar(self, snap, dd=None):
        """Anota una lectura de la partida (las estadísticas que ve la interfaz)."""
        yo = snap.get("yo")
        if not yo:
            return
        seg = snap.get("segundos", 0) or 0
        for o in yo.get("objetos", []):
            iid = o.get("id")
            if o.get("slot") == 6 or iid in self._vistos:
                continue
            self._vistos.add(iid)
            tipo = dd.tipo_objeto(iid) if dd else None
            if tipo:
                # "ya_estaba": la app se abrió con la partida empezada y no sabe cuándo se compró.
                self.compras.append({"t": round(seg), "nombre": o.get("nombre", "?"), "tipo": tipo,
                                     "ya_estaba": self._primera and seg > 90})
        self._primera = False

        if yo.get("muerto") and not self._muerto:
            self.tiempo_muerto += yo.get("respawn", 0) or 0
        self._muerto = bool(yo.get("muerto"))

        minuto = int(seg // 60)
        if minuto > self._minuto:
            self._minuto = minuto
            eq = snap.get("equipos") or {}
            a, e = eq.get("aliado") or {}, eq.get("enemigo") or {}
            muestra = {"min": minuto, "cs": yo.get("cs", 0), "k": yo.get("k", 0), "d": yo.get("d", 0),
                       "a": yo.get("a", 0), "nivel": yo.get("nivel", 0), "valor": yo.get("valor", 0),
                       "vision": yo.get("vision", 0),
                       "kills_equipo": a.get("kills", 0), "kills_enemigos": e.get("kills", 0),
                       "valor_equipo": a.get("valor", 0), "valor_enemigos": e.get("valor", 0)}
            rival = snap.get("rival")
            if rival:
                muestra.update(dif_cs=yo.get("cs", 0) - rival["cs"], dif_nivel=yo.get("nivel", 0) - rival["nivel"],
                               dif_valor=yo.get("valor", 0) - rival["valor"])
            self.muestras.append(muestra)


def _quien(c, nombre):
    """El campeón de un jugador; si no es un jugador, qué fue (torre, súbditos, monstruo). Nunca el nombre."""
    if nombre in c.campeon_de:
        return c.campeon_de[nombre]
    n = (nombre or "").lower()
    if n.startswith("turret"):
        return "una torre"
    if "minion" in n:
        return "los súbditos"
    if n.startswith("sru_") or "monster" in n:
        return "un monstruo"
    return "algo del mapa"


def _texto_objetivo(c, e, lado):
    """El objetivo con el sujeto delante ("el equipo enemigo destruyó tu inhibidor de mid"): con "cayó un
    inhibidor aliado" los modelos pequeños no saben quién lo destruyó."""
    nombre = e.get("EventName", "")
    equipo = {"aliado": "tu equipo", "enemigo": "el equipo enemigo"}.get(lado, "alguien")
    if nombre in ("TurretKilled", "InhibKilled"):
        estructura = e.get(nombre) or ""
        carril = carril_estructura(estructura)
        de = f" de {carril}" if carril else ""
        torre = nombre == "TurretKilled"
        dueno = c.lado_equipo(c.dueno_de(e))
        if dueno == "aliado":
            return f"{equipo} destruyó {'una de tus torres' if torre else 'tu inhibidor'}{de}"
        if dueno == "enemigo":
            return f"{equipo} destruyó {'una torre enemiga' if torre else 'un inhibidor enemigo'}{de}"
        return f"{equipo} destruyó {'una torre' if torre else 'un inhibidor'}{de}"
    quien = _quien(c, e.get("KillerName"))
    robado = " (robado)" if str(e.get("Stolen")).lower() == "true" else ""
    if nombre == "DragonKill":
        cosa = f"al dragón {DRAGONES.get(e.get('DragonType'), e.get('DragonType') or '')}".strip()
    else:
        cosa = MONSTRUOS.get(nombre) or f"a {NOMBRES_EVENTO.get(nombre, nombre)}"
    return f"{equipo} ({quien}) mató {cosa}{robado}"


def datos_finales(data, snap, bitacora, dd=None):
    """Lo que el reporte necesita de la partida terminada. Lanza ValueError si no se sabe quién eres."""
    c = Contexto(data)
    yo = snap.get("yo")
    if not c.yo or not yo:
        raise ValueError("No sé qué campeón jugaste en esta partida.")
    mios = nombres_de(c.yo)

    muertes, kills, asistencias, multikills, primera_sangre = [], [], [], [], None
    for e in c.eventos:
        nombre, t = e.get("EventName"), round(e.get("EventTime") or 0)
        if nombre == "ChampionKill":
            ayudantes = e.get("Assisters") or []
            if e.get("VictimName") in mios:
                muertes.append({"t": t, "asesino": _quien(c, e.get("KillerName")),
                                "ayudantes": [_quien(c, x) for x in ayudantes]})
            elif e.get("KillerName") in mios:
                kills.append({"t": t, "victima": _quien(c, e.get("VictimName"))})
            elif any(x in mios for x in ayudantes):
                asistencias.append(t)
        elif nombre == "Multikill" and e.get("KillerName") in mios:
            multikills.append({"t": t, "racha": e.get("KillStreak")})
        elif nombre == "FirstBlood" and e.get("Recipient") in mios:
            primera_sangre = t

    objetivos = []
    for e in c.objetivos:
        if e.get("EventName") in EVENTOS_SIN_INTERES:
            continue
        lado = c.lado_evento(e)
        objetivos.append({"t": round(e.get("EventTime") or 0), "texto": _texto_objetivo(c, e, lado), "lado": lado})

    rival = snap.get("rival")
    equipos = {}
    for lado in ("aliado", "enemigo"):
        eq = (snap.get("equipos") or {}).get(lado) or {}
        equipos[lado] = {k: eq.get(k, 0) for k in ("kills", "valor", "torres", "inhibidores", "barones",
                                                    "heraldos", "larvas", "atakhan")}
        equipos[lado]["dragones"] = list(eq.get("dragones") or [])

    return {
        "campeon": yo.get("campeon"), "icono": yo.get("icono"),
        "posicion": POSICIONES.get(yo.get("posicion") or "", ""),
        "modo": c.gd.get("gameMode") or "", "aram": es_aram(c),
        "resultado": snap.get("terminada"),  # "Win", "Lose" o None si se cortó antes del final
        "segundos": round(snap.get("segundos") or 0),
        "nivel": yo.get("nivel", 0), "k": yo.get("k", 0), "d": yo.get("d", 0), "a": yo.get("a", 0),
        "cs": yo.get("cs", 0), "cs_min": yo.get("cs_min"), "kp": yo.get("kp"), "vision": yo.get("vision", 0),
        "valor": yo.get("valor", 0), "runa": yo.get("runa"),
        "objetos_finales": [o.get("nombre", "?") for o in yo.get("objetos", []) if o.get("slot") != 6],
        "rival": ({"campeon": rival["campeon"], "dif_cs": yo.get("cs", 0) - rival["cs"],
                   "dif_nivel": yo.get("nivel", 0) - rival["nivel"], "dif_valor": yo.get("valor", 0) - rival["valor"]}
                  if rival else None),
        "aliados": [j["campeon"] for j in snap.get("aliados", []) if not j.get("es_yo")],
        "enemigos": [j["campeon"] for j in snap.get("enemigos", [])],
        "equipos": equipos,
        "muertes": muertes, "kills": kills, "asistencias": asistencias, "multikills": multikills,
        "primera_sangre": primera_sangre,
        "objetivos": objetivos,
        "compras": list(bitacora.compras) if bitacora else [],
        "muestras": list(bitacora.muestras) if bitacora else [],
        "tiempo_muerto": round(bitacora.tiempo_muerto) if bitacora else None,
    }
