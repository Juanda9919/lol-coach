"""La nota de cada campeón en una partida terminada (S+, S, A, B, C o D), calculada por LoL Coach.

No es la nota que da Riot en el cliente (esa no se puede leer): compara a cada campeón con los otros nueve
de la misma partida en lo que se puede medir (KDA, participación en kills, daño o aguante, oro, CS, visión,
objetivos y control de masas) y suma un poco por ganar. Solo sirve para ver la partida: no se guarda ni
estima rango o MMR de nadie.
"""

LETRAS = ((85, "S+"), (75, "S"), (62, "A"), (48, "B"), (35, "C"), (0, "D"))
BONO_VICTORIA = 5

# Cuánto pesa cada medida, según el modo y el rol. Cada grupo suma 1.
PESOS_GRIETA = {"kda": .20, "participacion": .15, "impacto": .22, "oro": .10, "cs": .10, "vision": .08,
                "objetivos": .10, "control": .05}
PESOS_SOPORTE = {"kda": .20, "participacion": .20, "impacto": .15, "oro": .03, "vision": .22, "objetivos": .05,
                 "control": .15}
# En ARAM no hay CS ni visión que medir.
PESOS_ARAM = {"kda": .25, "participacion": .20, "impacto": .30, "oro": .10, "objetivos": .07, "control": .08}

NOMBRES = {
    "kda": "KDA", "participacion": "Participación en kills", "dano": "Daño a campeones",
    "aguante": "Daño recibido y mitigado", "oro": "Oro por minuto", "cs": "CS por minuto",
    "vision": "Visión por minuto", "objetivos": "Daño a objetivos", "estructuras": "Daño a torres",
    "control": "Control de masas",
}


def letra(puntos):
    return next(l for minimo, l in LETRAS if puntos >= minimo)


def escala():
    """Desde cuántos puntos empieza cada letra, de la C a la S+ (para dibujar la barra de la nota)."""
    return [{"letra": l, "desde": minimo} for minimo, l in reversed(LETRAS) if minimo > 0]


def _percentil(valores, i):
    """De 0 (el peor de la partida) a 1 (el mejor): a cuántos de los otros supera; los empates cuentan medio."""
    x, otros = valores[i], valores[:i] + valores[i + 1:]
    if not otros:
        return 0.5
    return (sum(v < x for v in otros) + 0.5 * sum(v == x for v in otros)) / len(otros)


def _puesto(valores, i):
    return 1 + sum(v > valores[i] for v in valores)


def _miles(n):
    return f"{round(n):,}".replace(",", ".")


def _decimal(x):
    return f"{x:.1f}".replace(".", ",")


def calcular(jugadores, minutos, aram):
    """Pone "nota" (letra), "puntos" (0-100) y, en el jugador con "yo", "razones" (lo mejor y lo peor).

    Cada jugador trae: equipo, victoria, k, d, a, dano, aguante, oro, cs, vision, objetivos, estructuras,
    control y posicion. Modifica la lista y la devuelve.
    """
    if not jugadores:
        return jugadores
    minutos = max(1.0, minutos)
    kills_equipo, dano_equipo, aguante_equipo = {}, {}, {}
    for j in jugadores:
        kills_equipo[j["equipo"]] = kills_equipo.get(j["equipo"], 0) + j["k"]
        dano_equipo[j["equipo"]] = dano_equipo.get(j["equipo"], 0) + j["dano"]
        aguante_equipo[j["equipo"]] = aguante_equipo.get(j["equipo"], 0) + j["aguante"]

    medidas = {
        "kda": [(j["k"] + j["a"]) / max(1, j["d"]) for j in jugadores],
        "participacion": [(j["k"] + j["a"]) / max(1, kills_equipo[j["equipo"]]) for j in jugadores],
        "dano": [j["dano"] / max(1, dano_equipo[j["equipo"]]) for j in jugadores],
        "aguante": [j["aguante"] / max(1, aguante_equipo[j["equipo"]]) for j in jugadores],
        "oro": [j["oro"] / minutos for j in jugadores],
        "cs": [j["cs"] / minutos for j in jugadores],
        "vision": [j["vision"] / minutos for j in jugadores],
        # En ARAM lo que cuenta son las torres; en la Grieta, también dragones, Barón y demás.
        "objetivos": [j["estructuras" if aram else "objetivos"] for j in jugadores],
        "control": [j["control"] for j in jugadores],
    }
    for i, j in enumerate(jugadores):
        pct = {m: _percentil(v, i) for m, v in medidas.items()}
        # Un tanque aporta aguantando y un tirador pegando: cuenta sobre todo lo mejor de los dos.
        pct["impacto"] = 0.7 * max(pct["dano"], pct["aguante"]) + 0.3 * min(pct["dano"], pct["aguante"])
        pesos = PESOS_ARAM if aram else PESOS_SOPORTE if j.get("posicion") == "UTILITY" else PESOS_GRIETA
        puntos = 100 * sum(peso * pct[m] for m, peso in pesos.items()) + (BONO_VICTORIA if j["victoria"] else 0)
        j["puntos"] = max(0, min(100, round(puntos)))
        j["nota"] = letra(j["puntos"])
        if j.get("yo"):
            j["razones"] = _razones(jugadores, i, medidas, pct, pesos, aram)
    return jugadores


def _razones(jugadores, i, medidas, pct, pesos, aram):
    """Lo que más subió y lo que más bajó la nota del jugador, en palabras."""
    j = jugadores[i]
    # El impacto se explica con su mitad más fuerte: el daño o el aguante.
    impacto = "dano" if pct["dano"] >= pct["aguante"] else "aguante"
    objetivos = "estructuras" if aram else "objetivos"
    # (valor, detalle): el valor va destacado y el detalle, si hay, debajo y más chico.
    textos = {
        "kda": (_decimal(medidas["kda"][i]), f"{j['k']}/{j['d']}/{j['a']}"),
        "participacion": (f"{round(100 * medidas['participacion'][i])} %", "de las kills de tu equipo"),
        "dano": (_miles(j["dano"]), f"{round(100 * medidas['dano'][i])} % del daño de tu equipo"),
        "aguante": (_miles(j["aguante"]), f"{round(100 * medidas['aguante'][i])} % del que recibió tu equipo"),
        "oro": (_miles(medidas["oro"][i]), None),
        "cs": (_decimal(medidas["cs"][i]), None),
        "vision": (_decimal(medidas["vision"][i]), None),
        "objetivos": (_miles(j[objetivos]), None),
        "control": (f"{_miles(j['control'])} s", None),
    }
    lista = []
    for m in pesos:
        clave = impacto if m == "impacto" else m
        nombre = NOMBRES["estructuras"] if m == "objetivos" and aram else NOMBRES[clave]
        valores = medidas[clave]
        valor, detalle = textos[clave]
        lista.append({"medida": nombre, "valor": valor, "detalle": detalle, "puesto": _puesto(valores, i),
                      "de": len(valores), "nivel": pct[clave], "peso": pesos[m]})
    # A igual puesto, primero lo que más pesa en la nota (el daño antes que el control de masas).
    fuertes = sorted((r for r in lista if r["nivel"] >= 0.6), key=lambda r: (-r["nivel"], -r["peso"]))[:3]
    flojas = sorted((r for r in lista if r["nivel"] <= 0.4), key=lambda r: (r["nivel"], -r["peso"]))[:3]
    quitar = ("nivel", "peso")
    return {"fuertes": [{k: v for k, v in r.items() if k not in quitar} for r in fuertes],
            "flojas": [{k: v for k, v in r.items() if k not in quitar} for r in flojas]}
