"""El reporte detallado del final de la partida.

- hechos(): todo lo que pasó, en frases (los modelos pequeños leen mal las tablas y los números sueltos),
  para que la IA escriba el análisis: qué pasó, qué se hizo bien y mal, momentos clave y sugerencias.
- html() y texto(): el reporte completo (análisis de la IA más los datos), para guardarlo y enviarlo
  por correo. El HTML usa tablas y estilos en línea, que es lo que entienden los clientes de correo.
- guardar() / cargar(): partidas/reportes/reporte_<id>.json (los datos) y .html (el reporte).

Solo lleva tus datos; a los demás jugadores se los nombra por su campeón.
"""

import html as _html
import json
import logging
import re
from datetime import datetime

from . import CARPETA_PARTIDAS
from .analisis import mmss, nombre_modo

CARPETA_REPORTES = CARPETA_PARTIDAS / "reportes"
ID_VALIDO = re.compile(r"^\d{8}_\d{6}$")
URL_ICONO = "https://ddragon.leagueoflegends.com/cdn/{version}/img/champion/{icono}.png"
RESULTADOS = {"Win": "Victoria", "Lose": "Derrota"}
MULTIKILLS = {2: "doble kill", 3: "triple kill", 4: "cuádruple kill", 5: "pentakill"}
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
MAX_CONSEJOS = 10
LEGAL = ("LoL Coach no está respaldado por Riot Games y no refleja las opiniones de Riot Games ni de nadie "
         "involucrado oficialmente en la producción o administración de las propiedades de Riot Games. Riot Games "
         "y todas las propiedades asociadas son marcas comerciales o marcas registradas de Riot Games, Inc.")
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Formatos
# ---------------------------------------------------------------------------

def _n(x):
    """12.345 (miles con punto, como en español)."""
    return f"{round(x or 0):,}".replace(",", ".")


def _dec(x):
    return f"{x:.1f}".replace(".", ",")


def _duracion(segundos):
    m, s = divmod(int(segundos or 0), 60)
    texto = f"{m} minuto{'' if m == 1 else 's'}"
    return texto + (f" y {s} segundo{'' if s == 1 else 's'}" if s else "")


def _plural(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


def _comparar_pasado(n, unidad, rival):
    """'Garen tenía 8 CS más que tú', 'tú tenías 8 CS más que Garen'. Con el sujeto explícito: con 'te
    llevaba / le llevabas' los modelos pequeños confunden quién iba por delante."""
    if n > 0:
        return f"tú tenías {_n(n)} {unidad} más que {rival}"
    if n < 0:
        return f"{rival} tenía {_n(-n)} {unidad} más que tú"
    return f"tú y {rival} tenían los mismos {unidad}"


VENTANA_OBJETIVO = 90  # segundos: una muerte (o kill) "antes" de un objetivo si este cae en ese margen
OBJETIVOS_EPICOS = ("dragón", "Heraldo", "Barón", "larva", "Atakhan")
POSICIONES_CON_CS = ("Top", "Mid", "ADC")  # a las que se les puede pedir una referencia de CS al minuto 10


def _conclusiones(d, extra, meta_cs):
    """Lo que la app ya puede concluir, en frases cortas: así el modelo no tiene que deducirlo (y no se equivoca)."""
    l = []
    gano = d.get("resultado")
    l.append({"Win": "Ganaste la partida.", "Lose": "Perdiste la partida."}.get(gano, "La partida no tiene resultado."))
    rival = (d.get("rival") or {}).get("campeon")
    hitos = [m for m in _hitos(d) if "dif_cs" in m]
    if rival and hitos:
        difs = [m["dif_cs"] for m in hitos]
        if all(x < 0 for x in difs):
            l.append(f"En CS fuiste por detrás de tu rival {rival} durante toda la partida.")
        elif all(x > 0 for x in difs):
            l.append(f"En CS fuiste por delante de tu rival {rival} durante toda la partida.")
        else:
            l.append(f"En CS contra tu rival {rival} fuiste a ratos por delante y a ratos por detrás.")
    if rival and d.get("rival"):
        r = d["rival"]
        l.append(f"Al final: {_comparar_pasado(r['dif_cs'], 'CS', rival)}; "
                 f"{_comparar_pasado(r['dif_valor'], 'de oro en objetos', rival)}.")
    diez = next((m for m in d.get("muestras") or [] if m["min"] == 10), None)
    if diez and not d["aram"] and d.get("posicion") in POSICIONES_CON_CS:
        nivel = "bien" if diez["cs"] >= 70 else "por debajo de lo recomendable"
        l.append(f"Al minuto 10 tenías {diez['cs']} CS; una referencia habitual es 70 o más, así que vas {nivel}.")
    if d.get("cs_min") is not None and not d["aram"]:
        l.append(f"Tu farmeo de toda la partida ({_dec(d['cs_min'])} CS por minuto) quedó "
                 f"{'por encima' if d['cs_min'] >= meta_cs else 'por debajo'} de tu meta de {_dec(meta_cs)}.")

    muertes = d["muertes"]
    if muertes:
        solas = sum(1 for m in muertes if not m["ayudantes"])
        if len(muertes) == 1:
            l.append("Moriste una sola vez, " + ("contra un solo enemigo." if solas else "contra dos o más enemigos."))
        else:
            l.append(f"De tus {len(muertes)} muertes, {_plural(solas, 'fue', 'fueron')} contra un solo enemigo y "
                     f"{len(muertes) - solas} contra dos o más (te atraparon o peleaste en inferioridad).")
        enemigos = [o for o in d["objetivos"] if o["lado"] == "enemigo"]
        for m in muertes:
            despues = next((o for o in enemigos if 0 <= o["t"] - m["t"] <= VENTANA_OBJETIVO), None)
            if despues:
                l.append(f"Moriste en el minuto {mmss(m['t'])} y {despues['t'] - m['t']} segundos después "
                         f"{despues['texto']}.")
    aliados = [o for o in d["objetivos"] if o["lado"] == "aliado"]
    for k in d["kills"]:
        despues = next((o for o in aliados if 0 <= o["t"] - k["t"] <= VENTANA_OBJETIVO), None)
        if despues:
            l.append(f"Hiciste una kill en el minuto {mmss(k['t'])} y {despues['t'] - k['t']} segundos después "
                     f"{despues['texto']}: buena forma de aprovecharla.")

    if not d["aram"]:
        epicos = {lado: sum(1 for o in d["objetivos"] if o["lado"] == lado and any(x in o["texto"] for x in OBJETIVOS_EPICOS))
                  for lado in ("aliado", "enemigo")}
        a, e = d["equipos"]["aliado"], d["equipos"]["enemigo"]
        if epicos["aliado"] or epicos["enemigo"]:
            l.append(f"Objetivos neutrales (dragones, Heraldo, larvas, Barón): tu equipo consiguió {epicos['aliado']} y el "
                     f"enemigo {epicos['enemigo']}.")
        if a["torres"] or e["torres"]:
            l.append(f"Torres: tu equipo destruyó {a['torres']} y el enemigo {e['torres']}.")
    if d.get("kp") is not None:
        nivel = "alta" if d["kp"] >= 60 else ("baja" if d["kp"] < 40 else "normal")
        l.append(f"Tu participación en las kills de tu equipo fue {nivel} ({d['kp']} %).")
    vision = (extra or {}).get("vision", d.get("vision"))
    if vision is not None and not d["aram"] and d.get("posicion") != "Soporte":
        por_minuto = vision / max(1.0, d["segundos"] / 60)
        nivel = "buena" if por_minuto >= 1 else "baja"
        l.append(f"Tu visión fue {nivel}: {_dec(por_minuto)} puntos por minuto (una referencia habitual es al menos 1).")
    return l


def _tramo(clave):
    """'0-10' -> 'de 0 a 10 minutos'; 'end' u otros, tal cual."""
    a, _, b = clave.partition("-")
    return f"de {a} a {b} minutos" if a.isdigit() and b.isdigit() else clave


def _fecha(iso):
    try:
        f = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ""
    return f"{f.day} de {MESES[f.month - 1]}, {f:%H:%M}"


def _consejos_elegidos(consejos):
    """Como mucho MAX_CONSEJOS, repartidos por toda la partida: (minuto, prioridad)."""
    lista = []
    for c in consejos or []:
        ahora = next((l.split(":", 1)[1].strip() for l in (c.get("texto") or "").splitlines()
                      if l.strip().upper().startswith("AHORA:")), None)
        if ahora:
            lista.append((c.get("minuto", "?"), ahora))
    if len(lista) > MAX_CONSEJOS:
        paso = len(lista) / MAX_CONSEJOS
        lista = [lista[int(i * paso)] for i in range(MAX_CONSEJOS)]
    return lista


def _hitos(d):
    """Las muestras de la bitácora en los minutos 5, 10, 15... (las que haya)."""
    por_minuto = {m["min"]: m for m in d.get("muestras") or []}
    return [por_minuto[m] for m in range(5, 95, 5) if m in por_minuto]


# ---------------------------------------------------------------------------
# Los hechos, en frases, para la IA
# ---------------------------------------------------------------------------

def hechos(d, extra=None, consejos=(), win=None, nota="", meta_cs=7.0, perfil=None):
    extra = extra or {}
    minutos = max(1.0, d["segundos"] / 60)
    l = ["HECHOS DE LA PARTIDA (calculados por la app a partir de los datos del juego; son correctos, úsalos tal cual):"]

    resultado = {"Win": "VICTORIA", "Lose": "DERROTA"}.get(d.get("resultado"),
                                                          "SIN RESULTADO (la partida se cortó antes del final)")
    nombre = extra.get("cola") or (nombre_modo(d.get("modo")) if d.get("modo") else "?")
    modo = f"{nombre} (una sola línea y peleas de 5 contra 5, sin jungla, dragones ni Barón)" if d["aram"] else nombre
    l.append(f"- Resultado: {resultado}, en {_duracion(d['segundos'])}. Modo: {modo}."
             + (" La partida terminó por rendición." if extra.get("rendicion") else ""))
    detalles = "".join([f" de {d['posicion']}" if d.get("posicion") else "",
                        f", con la runa clave {d['runa']}" if d.get("runa") else ""])
    l.append(f"- Jugaste {d['campeon']}{detalles}. Terminaste en nivel {d['nivel']}.")
    l.append(f"- Tus aliados: {', '.join(d['aliados']) or 'ninguno'}. Tus enemigos: {', '.join(d['enemigos']) or '?'}."
             + (f" Tu rival directo fue {d['rival']['campeon']}." if d.get("rival") else ""))
    l.append("")
    l.append("CONCLUSIONES (ya calculadas por la app; son correctas, básate en ellas):")
    l.extend(f"- {x}" for x in _conclusiones(d, extra, meta_cs))
    l.append("")
    l.append("DETALLE:")

    kda = (d["k"] + d["a"]) / max(1, d["d"])
    kp = f" Participaste en el {d['kp']} % de las kills de tu equipo." if d.get("kp") is not None else ""
    l.append(f"- KDA final: {_plural(d['k'], 'kill', 'kills')}, {_plural(d['d'], 'muerte', 'muertes')} y "
             f"{_plural(d['a'], 'asistencia', 'asistencias')} (KDA {_dec(kda)}).{kp}")

    # En ARAM el CS no se le da a la IA: un modelo pequeño lo comenta aunque se le pida que no.
    if d.get("cs_min") is not None and not d["aram"]:
        lado = "por encima de" if d["cs_min"] >= meta_cs else "por debajo de"
        l.append(f"- Farmeo: {d['cs']} CS, {_dec(d['cs_min'])} por minuto; tu meta es {_dec(meta_cs)} por minuto, "
                 f"así que quedaste {lado} tu meta.")
    tramos = [f"{_tramo(k)}: {_dec(v)}" for k, v in (extra.get("cs_por_tramo") or {}).items()
              if isinstance(v, (int, float))]
    if tramos and not d["aram"]:
        l.append("- CS por minuto en cada tramo de la partida: " + "; ".join(tramos) + ".")

    rival = (d.get("rival") or {}).get("campeon")
    for m in _hitos(d):
        cs = "" if d["aram"] else f"{m['cs']} CS, "
        frase = (f"- Al minuto {m['min']} tenías {cs}nivel {m['nivel']}, "
                 f"{_plural(m['k'], 'kill', 'kills')}, {_plural(m['d'], 'muerte', 'muertes')} y "
                 f"{_plural(m['a'], 'asistencia', 'asistencias')}")
        if rival and "dif_cs" in m:
            frase += (f"; {_comparar_pasado(m['dif_cs'], 'CS', rival)} y "
                      f"{_comparar_pasado(m['dif_valor'], 'de oro en objetos', rival)}")
        frase += f"; kills: tu equipo {m['kills_equipo']}, enemigos {m['kills_enemigos']}."
        l.append(frase)

    if extra.get("dano_campeones") is not None:
        partes = [f"{nombre} {_n(extra[clave])}" for clave, nombre in
                  (("dano_fisico", "físico"), ("dano_magico", "mágico"), ("dano_verdadero", "verdadero"))
                  if extra.get(clave)]
        l.append(f"- Daño a campeones: {_n(extra['dano_campeones'])} ({_n(extra['dano_campeones'] / minutos)} por "
                 f"minuto{'; ' + ', '.join(partes) if partes else ''}). Daño recibido: {_n(extra.get('dano_recibido'))}; "
                 f"daño mitigado: {_n(extra.get('dano_mitigado'))}.")
    if extra.get("oro") is not None:
        l.append(f"- Oro ganado: {_n(extra['oro'])} ({_n(extra['oro'] / minutos)} por minuto).")
    else:
        l.append(f"- Tu oro en objetos al final (solo tú): {_n(d['valor'])}.")
    if extra.get("guardianes") is not None:
        l.append(f"- Visión: puntuación de {extra.get('vision', d['vision'])}; pusiste "
                 f"{_plural(extra['guardianes'], 'guardián', 'guardianes')}, destruiste "
                 f"{extra.get('guardianes_destruidos', 0)} y compraste "
                 f"{_plural(extra.get('guardianes_control') or 0, 'guardián de control', 'guardianes de control')}.")
    else:
        l.append(f"- Visión: puntuación de {d['vision']}.")
    if extra.get("control_segundos"):
        l.append(f"- Inmovilizaste a enemigos durante {extra['control_segundos']} segundos en total.")
    if extra.get("dano_estructuras"):
        l.append(f"- Daño a estructuras: {_n(extra['dano_estructuras'])}"
                 + (f"; torres que destruiste tú: {extra['torres']}." if extra.get("torres") else "."))
    if extra.get("racha") or extra.get("multikill"):
        partes = []
        if extra.get("racha"):
            partes.append(f"tu mejor racha fue de {extra['racha']} kills sin morir")
        if (extra.get("multikill") or 0) >= 2:
            partes.append(f"tu mejor multikill fue una {MULTIKILLS.get(extra['multikill'], 'multikill')}")
        if partes:
            l.append("- " + " y ".join(partes).capitalize() + ".")
    if extra.get("primera_sangre") or d.get("primera_sangre") is not None:
        l.append("- Conseguiste la primera sangre de la partida.")
    if d.get("tiempo_muerto"):
        l.append(f"- Pasaste muerto {_duracion(d['tiempo_muerto'])} en total "
                 f"({round(100 * d['tiempo_muerto'] / max(1, d['segundos']))} % de la partida).")

    if d["muertes"]:
        l.append(f"- Tus {len(d['muertes'])} muertes, en orden:")
        for m in d["muertes"]:
            ayuda = f" con ayuda de {', '.join(m['ayudantes'])}" if m["ayudantes"] else " sin ayuda de nadie"
            l.append(f"  - minuto {mmss(m['t'])}: te mató {m['asesino']}{ayuda}")
        tempranas = sum(1 for m in d["muertes"] if m["t"] < 600)
        if tempranas and not d["aram"]:
            l.append(f"- Moriste {_plural(tempranas, 'vez', 'veces')} antes del minuto 10.")
    else:
        l.append("- No moriste en toda la partida.")
    if d["kills"]:
        l.append("- Tus kills: " + "; ".join(f"minuto {mmss(k['t'])} a {k['victima']}" for k in d["kills"]) + ".")
    for mk in d.get("multikills") or []:
        if (mk.get("racha") or 0) >= 2:
            l.append(f"- Minuto {mmss(mk['t'])}: hiciste una {MULTIKILLS.get(mk['racha'], 'multikill')}.")

    if d["objetivos"]:
        l.append("- Objetivos y estructuras, en orden:")
        l.extend(f"  - minuto {mmss(o['t'])}: {o['texto']}" for o in d["objetivos"])
    a, e = d["equipos"]["aliado"], d["equipos"]["enemigo"]
    partes = [f"kills: tu equipo {a['kills']}, enemigos {e['kills']}"]
    for campo, nombre in (("torres", "torres destruidas"), ("inhibidores", "inhibidores destruidos"),
                          ("larvas", "larvas del Vacío"), ("heraldos", "Heraldo"), ("barones", "Barón"),
                          ("atakhan", "Atakhan")):
        if a[campo] or e[campo]:
            partes.append(f"{nombre}: tu equipo {a[campo]}, enemigos {e[campo]}")
    if a["dragones"] or e["dragones"]:
        partes.append(f"dragones: tu equipo {len(a['dragones'])}, enemigos {len(e['dragones'])}")
    dif = a["valor"] - e["valor"]
    quien = (f"tu equipo tenía {_n(dif)} más" if dif > 0 else f"el equipo enemigo tenía {_n(-dif)} más" if dif < 0
             else "estaban iguales")
    l.append(f"- Marcador final: {'; '.join(partes)}. Oro en objetos sumando a los 5 jugadores de cada equipo: tu "
             f"equipo {_n(a['valor'])}, enemigos {_n(e['valor'])} ({quien}).")

    compras = [c for c in d.get("compras") or [] if not c.get("ya_estaba")]
    if compras:
        l.append("- Objetos que terminaste, en orden: " + "; ".join(
            f"{c['nombre']} (minuto {mmss(c['t'])})" for c in compras) + ".")
    if d.get("objetos_finales"):
        l.append(f"- Objetos al final de la partida: {', '.join(d['objetos_finales'])}.")

    elegidos = _consejos_elegidos(consejos)
    if elegidos:
        l.append("- Prioridades que te marcó la app durante la partida:")
        l.extend(f"  - minuto {minuto}: {texto}" for minuto, texto in elegidos)
    if win and win.get("tu_plan"):
        l.append(f"- Tu plan según las win conditions de la partida: {win['tu_plan']}")
    # En ARAM no va: el jugador la escribe pensando en partidas normales ("soy top, quiero mejorar mi farmeo") y un
    # modelo pequeño la aplica igual aunque se le diga que no.
    if nota and not d["aram"]:
        l.append(f"- Lo que el jugador quiere mejorar: {nota}")
    if perfil:
        l.extend(["", perfil])
    return "\n".join(l)


# ---------------------------------------------------------------------------
# Asunto, HTML y texto plano
# ---------------------------------------------------------------------------

def asunto(p):
    d = p["datos"]
    resultado = RESULTADOS.get(d.get("resultado"), "Partida")
    return (f"LoL Coach · {resultado} con {d['campeon']} ({d['k']}/{d['d']}/{d['a']}) · "
            f"{_fecha(p.get('fecha'))}")


def _tiles(p):
    """(etiqueta, valor, detalle) de las tarjetas de arriba."""
    d, x = p["datos"], p.get("extra") or {}
    minutos = max(1.0, d["segundos"] / 60)
    kda = (d["k"] + d["a"]) / max(1, d["d"])
    tiles = [("KDA", f"{d['k']} / {d['d']} / {d['a']}",
              f"KDA {_dec(kda)}" + (f" · {d['kp']} % de participación" if d.get("kp") is not None else ""))]
    if d.get("cs_min") is not None:
        tiles.append(("CS", str(d["cs"]), f"{_dec(d['cs_min'])} por minuto"
                      + ("" if d["aram"] else f" · meta {_dec(p.get('meta_cs', 7.0))}")))
    if x.get("dano_campeones") is not None:
        tiles.append(("Daño a campeones", _n(x["dano_campeones"]), f"{_n(x['dano_campeones'] / minutos)} por minuto"))
    if x.get("oro") is not None:
        tiles.append(("Oro ganado", _n(x["oro"]), f"{_n(x['oro'] / minutos)} por minuto"))
    else:
        tiles.append(("Oro en objetos", _n(d["valor"]), "al final de la partida"))
    tiles.append(("Visión", str(x.get("vision", d["vision"])),
                  f"{_plural(x['guardianes'], 'guardián puesto', 'guardianes puestos')}" if x.get("guardianes") is not None
                  else "puntuación de visión"))
    if d.get("tiempo_muerto") is not None:
        m, s = divmod(int(d["tiempo_muerto"]), 60)
        tiles.append(("Tiempo muerto", f"{m}:{s:02d}",
                      f"{round(100 * d['tiempo_muerto'] / max(1, d['segundos']))} % de la partida"))
    return tiles[:6]


def _filas_evolucion(d):
    filas = []
    for m in _hitos(d):
        filas.append((f"{m['min']}:00", m["cs"], m["nivel"], f"{m['k']}/{m['d']}/{m['a']}", _n(m["valor"]),
                      m.get("dif_cs"), f"{m['kills_equipo']} – {m['kills_enemigos']}"))
    return filas


def _dif_texto(n):
    if n is None:
        return "—"
    return f"+{n}" if n > 0 else ("±0" if n == 0 else f"−{-n}")


def _mas_estadisticas(p):
    d, x = p["datos"], p.get("extra") or {}
    filas = []
    for clave, nombre in (("dano_fisico", "Daño físico a campeones"), ("dano_magico", "Daño mágico a campeones"),
                          ("dano_verdadero", "Daño verdadero a campeones"), ("dano_recibido", "Daño recibido"),
                          ("dano_mitigado", "Daño mitigado"), ("curacion", "Curación"),
                          ("dano_estructuras", "Daño a estructuras"), ("dano_objetivos", "Daño a objetivos"),
                          ("oro_gastado", "Oro gastado")):
        if x.get(clave):
            filas.append((nombre, _n(x[clave])))
    if x.get("guardianes") is not None:
        filas.append(("Guardianes puestos / destruidos", f"{x['guardianes']} / {x.get('guardianes_destruidos', 0)}"))
        filas.append(("Guardianes de control comprados", str(x.get("guardianes_control") or 0)))
    if x.get("control_segundos"):
        filas.append(("Tiempo inmovilizando enemigos", f"{x['control_segundos']} s"))
    if x.get("racha"):
        filas.append(("Mejor racha sin morir", _plural(x["racha"], "kill", "kills")))
    if (x.get("multikill") or 0) >= 2:
        filas.append(("Mejor multikill", MULTIKILLS.get(x["multikill"], str(x["multikill"])).capitalize()))
    if x.get("vida_mas_larga"):
        filas.append(("Tiempo más largo sin morir", mmss(x["vida_mas_larga"])))
    tramos = [f"{_tramo(k)}: {_dec(v)}" for k, v in (x.get("cs_por_tramo") or {}).items()
              if isinstance(v, (int, float))]
    if tramos and not d["aram"]:
        filas.append(("CS por minuto por tramo", "; ".join(tramos)))
    filas.append(("Nivel final", str(d["nivel"])))
    if d.get("runa"):
        filas.append(("Runa clave", d["runa"]))
    if d.get("objetos_finales"):
        filas.append(("Objetos al final", ", ".join(d["objetos_finales"])))
    return filas


# Colores del correo (tema claro: es lo que mejor se ve en Gmail, Outlook y el móvil).
C = {"fondo": "#f3f4f6", "tarjeta": "#ffffff", "texto": "#111827", "texto2": "#4b5563", "borde": "#e5e7eb",
     "suave": "#f9fafb", "acento": "#1d4ed8", "bien": "#15803d", "bien_fondo": "#dcfce7", "mal": "#b91c1c",
     "mal_fondo": "#fee2e2"}
FUENTE = "'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def _e(texto):
    return _html.escape(str(texto if texto is not None else ""))


def _seccion(titulo, cuerpo):
    return (f'<tr><td style="padding:20px 28px 4px"><h2 style="margin:0 0 10px;font-size:17px;color:{C["texto"]}">'
            f'{_e(titulo)}</h2>{cuerpo}</td></tr>')


def _tabla(cabeceras, filas, numericas=()):
    th = "".join(f'<th align="{"right" if i in numericas else "left"}" style="padding:6px 8px;font-size:12px;'
                 f'color:{C["texto2"]};font-weight:600;border-bottom:1px solid {C["borde"]}">{_e(c)}</th>'
                 for i, c in enumerate(cabeceras))
    cuerpo = "".join(
        "<tr>" + "".join(f'<td align="{"right" if i in numericas else "left"}" valign="top" style="padding:6px 8px;'
                         f'font-size:13px;border-bottom:1px solid {C["borde"]}">{_e(v)}</td>' for i, v in enumerate(f))
        + "</tr>" for f in filas)
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="border-collapse:collapse"><tr>{th}</tr>{cuerpo}</table>')


def _lista(puntos, marca, color):
    return "".join(f'<p style="margin:0 0 8px;font-size:14px;line-height:1.5"><span style="color:{color};'
                   f'font-weight:700">{marca}</span>&nbsp; {_e(x)}</p>' for x in puntos)


def html(p):
    """El reporte completo en HTML (para el correo y para abrirlo en el navegador)."""
    d, a = p["datos"], p.get("analisis")
    resultado = RESULTADOS.get(d.get("resultado"))
    color, fondo = ((C["bien"], C["bien_fondo"]) if d.get("resultado") == "Win" else
                    (C["mal"], C["mal_fondo"]) if d.get("resultado") == "Lose" else (C["texto2"], C["suave"]))
    distintivo = (f'<span style="display:inline-block;margin-left:8px;padding:2px 10px;border-radius:999px;'
                  f'font-size:13px;font-weight:600;vertical-align:middle;color:{color};background:{fondo}">'
                  f'{_e(resultado or "Sin resultado")}</span>')
    modo = (p.get("extra") or {}).get("cola") or (nombre_modo(d.get("modo")) if d.get("modo") else "")
    detalle = " · ".join(x for x in (modo, d.get("posicion"), mmss(d["segundos"]), f"nivel {d['nivel']}") if x)
    icono = ""
    if p.get("version_dd") and d.get("icono"):
        url = URL_ICONO.format(version=p["version_dd"], icono=d["icono"])
        icono = (f'<td width="64" valign="middle"><img src="{_e(url)}" width="56" height="56" alt="{_e(d["campeon"])}" '
                 f'style="display:block;border-radius:10px;border:0"></td>')

    partes = [f'<tr><td style="padding:24px 28px 0;font-size:12px;color:{C["texto2"]};letter-spacing:.05em;'
              f'text-transform:uppercase">LoL Coach · Reporte de partida · {_e(_fecha(p.get("fecha")))}</td></tr>',
              f'<tr><td style="padding:12px 28px 4px"><table role="presentation" cellpadding="0" cellspacing="0"><tr>'
              f'{icono}<td valign="middle" style="padding-left:{14 if icono else 0}px">'
              f'<div style="font-size:24px;font-weight:700;color:{C["texto"]}">{_e(d["campeon"])}{distintivo}</div>'
              f'<div style="font-size:14px;color:{C["texto2"]};margin-top:2px">{_e(detalle)}</div></td></tr></table>'
              + (f'<p style="margin:16px 0 0;font-size:17px;line-height:1.45;font-weight:600;color:{C["texto"]}">'
                 f'{_e(a["titular"])}</p>' if a else "") + "</td></tr>"]

    celdas = [f'<td width="33%" valign="top" style="padding:6px"><div style="background:{C["suave"]};border:1px solid '
              f'{C["borde"]};border-radius:10px;padding:10px 12px"><div style="font-size:12px;color:{C["texto2"]}">'
              f'{_e(t)}</div><div style="font-size:20px;font-weight:700;margin-top:2px;color:{C["texto"]}">{_e(v)}</div>'
              f'<div style="font-size:12px;color:{C["texto2"]};margin-top:2px">{_e(s)}</div></div></td>'
              for t, v, s in _tiles(p)]
    filas = "".join("<tr>" + "".join(celdas[i:i + 3]) + "</tr>" for i in range(0, len(celdas), 3))
    partes.append(f'<tr><td style="padding:12px 22px 0"><table role="presentation" width="100%" cellpadding="0" '
                  f'cellspacing="0">{filas}</table></td></tr>')

    if a:
        partes.append(_seccion("Cómo fue la partida",
                               f'<p style="margin:0;font-size:14px;line-height:1.6">{_e(a["resumen"])}</p>'))
        if a["momentos_clave"]:
            momentos = "".join(
                f'<tr><td valign="top" width="58" style="padding:8px 8px 8px 0;font-size:13px;font-weight:700;'
                f'color:{C["acento"]};border-bottom:1px solid {C["borde"]}">{_e(m["minuto"])}</td>'
                f'<td style="padding:8px 0;font-size:14px;line-height:1.5;border-bottom:1px solid {C["borde"]}">'
                f'{_e(m["que_paso"])}<br><span style="color:{C["texto2"]}">Lección: {_e(m["leccion"])}</span></td></tr>'
                for m in a["momentos_clave"])
            partes.append(_seccion("Momentos clave", f'<table role="presentation" width="100%" cellpadding="0" '
                                                     f'cellspacing="0" style="border-collapse:collapse">{momentos}</table>'))
        partes.append(_seccion("Lo que hiciste bien", _lista(a["bien"], "✓", C["bien"])))
        partes.append(_seccion("Lo que hiciste mal", _lista(a["mal"], "✗", C["mal"])))
        sugerencias = "".join(
            f'<p style="margin:0 0 10px;font-size:14px;line-height:1.5"><strong>{i}. {_e(s["titulo"])}</strong><br>'
            f'{_e(s["detalle"])}</p>' for i, s in enumerate(a["sugerencias"], 1))
        partes.append(_seccion("Sugerencias para las próximas partidas", sugerencias))
        partes.append(f'<tr><td style="padding:12px 28px 4px"><div style="border:2px solid {C["acento"]};'
                      f'border-radius:10px;padding:12px 14px"><div style="font-size:12px;color:{C["acento"]};'
                      f'font-weight:700;text-transform:uppercase;letter-spacing:.04em">Tu objetivo para la próxima '
                      f'partida</div><div style="font-size:15px;margin-top:4px;line-height:1.5">{_e(a["objetivo"])}'
                      f'</div></div></td></tr>')
    else:
        partes.append(f'<tr><td style="padding:20px 28px 4px"><div style="background:{C["suave"]};border:1px solid '
                      f'{C["borde"]};border-radius:10px;padding:12px 14px;font-size:14px;line-height:1.5">'
                      f'<strong>Falta el análisis de la IA.</strong> {_e(p.get("error_ia") or "")} Puedes reintentarlo '
                      f'desde la pestaña Historial de la app. Abajo están todos los datos de la partida.</div></td></tr>')

    filas = _filas_evolucion(d)
    if filas:
        con_rival = any(f[5] is not None for f in filas)
        cab = ["Minuto", "CS", "Nivel", "K/D/A", "Oro en objetos"] + (["CS vs rival"] if con_rival else []) + ["Kills (tu equipo – enemigos)"]
        filas = [f[:5] + ((_dif_texto(f[5]),) if con_rival else ()) + f[6:] for f in filas]
        partes.append(_seccion("Cómo evolucionó tu partida", _tabla(cab, filas, numericas=range(1, len(cab) - 1))))
    if d["muertes"]:
        partes.append(_seccion(f"Tus muertes ({len(d['muertes'])})", _tabla(
            ["Minuto", "Te mató", "Con ayuda de"],
            [(mmss(m["t"]), m["asesino"], ", ".join(m["ayudantes"]) or "nadie (solo)") for m in d["muertes"]])))
    if d["kills"]:
        partes.append(_seccion(f"Tus kills ({len(d['kills'])})", _tabla(
            ["Minuto", "A quién"], [(mmss(k["t"]), k["victima"]) for k in d["kills"]])))
    if d["objetivos"]:
        lados = {"aliado": "Tu equipo", "enemigo": "Enemigo"}
        partes.append(_seccion("Objetivos y estructuras", _tabla(
            ["Minuto", "Qué pasó", "Para"],
            [(mmss(o["t"]), o["texto"][:1].upper() + o["texto"][1:], lados.get(o["lado"], "—")) for o in d["objetivos"]])))
    compras = d.get("compras") or []
    if compras:
        partes.append(_seccion("Objetos que terminaste", _tabla(
            ["Minuto", "Objeto"], [("ya lo tenías" if c.get("ya_estaba") else mmss(c["t"]), c["nombre"]) for c in compras])))
    partes.append(_seccion("Más estadísticas", _tabla(["Dato", "Valor"], _mas_estadisticas(p), numericas=(1,))))
    elegidos = _consejos_elegidos(p.get("consejos"))
    if elegidos:
        partes.append(_seccion("Lo que te marcó la app durante la partida",
                               _tabla(["Minuto", "Prioridad"], elegidos)))

    origen = "los datos del juego (API oficial Live Client Data)"
    if p.get("extra"):
        origen += " y el historial de tu cliente de LoL"
    pie = (f'Generado por LoL Coach{" con " + _e(p["modelo"]) if p.get("modelo") else ""} a partir de {origen}. '
           f'Solo incluye tus datos.<br><br>{_e(LEGAL)}')
    partes.append(f'<tr><td style="padding:24px 28px 24px;font-size:11px;line-height:1.5;color:{C["texto2"]}">'
                  f'{pie}</td></tr>')

    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(asunto(p))}</title></head>'
            f'<body style="margin:0;padding:0;background:{C["fondo"]};font-family:{FUENTE};color:{C["texto"]}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{C["fondo"]}">'
            f'<tr><td align="center" style="padding:24px 10px"><table role="presentation" width="100%" cellpadding="0" '
            f'cellspacing="0" style="max-width:680px;background:{C["tarjeta"]};border:1px solid {C["borde"]};'
            f'border-radius:12px">{"".join(partes)}</table></td></tr></table></body></html>')


def texto(p):
    """El reporte en texto plano (para los clientes de correo que no muestran HTML)."""
    d, a = p["datos"], p.get("analisis")
    l = [asunto(p), ""]
    for t, v, s in _tiles(p):
        l.append(f"{t}: {v} ({s})")
    if a:
        l += ["", a["titular"], "", "CÓMO FUE LA PARTIDA", a["resumen"], "", "MOMENTOS CLAVE"]
        l += [f"- {m['minuto']}: {m['que_paso']} Lección: {m['leccion']}" for m in a["momentos_clave"]]
        l += ["", "LO QUE HICISTE BIEN"] + [f"✓ {x}" for x in a["bien"]]
        l += ["", "LO QUE HICISTE MAL"] + [f"✗ {x}" for x in a["mal"]]
        l += ["", "SUGERENCIAS"] + [f"{i}. {s['titulo']}: {s['detalle']}" for i, s in enumerate(a["sugerencias"], 1)]
        l += ["", f"TU OBJETIVO PARA LA PRÓXIMA PARTIDA: {a['objetivo']}"]
    else:
        l += ["", f"Falta el análisis de la IA. {p.get('error_ia') or ''}"]
    if d["muertes"]:
        l += ["", "TUS MUERTES"] + [f"- {mmss(m['t'])}: {m['asesino']}"
                                    + (f" (con {', '.join(m['ayudantes'])})" if m["ayudantes"] else " (solo)")
                                    for m in d["muertes"]]
    if d["objetivos"]:
        l += ["", "OBJETIVOS Y ESTRUCTURAS"] + [f"- {mmss(o['t'])}: {o['texto']}" for o in d["objetivos"]]
    l += ["", "MÁS ESTADÍSTICAS"] + [f"- {n}: {v}" for n, v in _mas_estadisticas(p)]
    l += ["", LEGAL]
    return "\n".join(l)


# ---------------------------------------------------------------------------
# Guardar y cargar
# ---------------------------------------------------------------------------

def nuevo_id():
    return f"{datetime.now():%Y%m%d_%H%M%S}"


def ruta_html(rid):
    if not ID_VALIDO.match(rid or ""):
        raise ValueError("id de reporte no válido")
    return CARPETA_REPORTES / f"reporte_{rid}.html"


def guardar(rid, paquete):
    """Guarda los datos (para reintentar o reenviar) y el HTML. Devuelve la ruta del HTML."""
    ruta = ruta_html(rid)
    CARPETA_REPORTES.mkdir(parents=True, exist_ok=True)
    datos = ruta.with_suffix(".json")
    temporal = datos.with_suffix(".tmp")
    temporal.write_text(json.dumps(paquete, ensure_ascii=False), encoding="utf-8")
    temporal.replace(datos)
    ruta.write_text(html(paquete), encoding="utf-8")
    return ruta


def cargar(rid):
    """El paquete guardado de un reporte, o None."""
    try:
        return json.loads(ruta_html(rid).with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("No pude leer el reporte %s: %s", rid, e)
        return None


def existentes():
    """Los ids de los reportes guardados."""
    try:
        return {p.stem.removeprefix("reporte_") for p in CARPETA_REPORTES.glob("reporte_*.html")}
    except OSError:
        return set()
