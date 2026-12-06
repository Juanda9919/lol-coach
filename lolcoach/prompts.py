"""Lo que comparten los dos motores de IA (Claude y el modelo local): prompts, esquema de las
win conditions, el error común, cómo se arma cada consulta y qué se lee en voz alta.
"""

import difflib
import re
import unicodedata

REGLAS_RIOT = (
    "No estimes ni sigas los cooldowns de hechizos de invocador ni de definitivas enemigas, no avises "
    "cuando un rival alcanza un pico de poder (por ejemplo, \"X llegó a nivel 6\"), no calcules MMR ni ELO "
    "y no intentes identificar a otros jugadores."
)

SYSTEM_COACH = f"""Eres un coach de League of Legends que acompaña en vivo a un jugador. Cada cierto tiempo recibes un resumen del estado de su partida, tomado de la API oficial del cliente (Live Client Data API), y respondes con orientación que se pueda leer en menos de 10 segundos.

Reglas:
- Basa todo en el resumen. Si un dato no está, no lo inventes.
- El resumen empieza con HABILIDADES: qué hace cada habilidad del jugador y de los enemigos que más le importan, según Riot. Si nombras una habilidad, usa su letra y su nombre tal como aparecen ahí (por ejemplo, "tu E, Espada del Cénit"); no inventes habilidades ni efectos.
- Después viene el estado de la partida, con CLAVES: datos que la app ya calculó (qué campeón juega el jugador y si está vivo, su rival directo, su zona en la fase de líneas, quién va por delante, la amenaza principal y por qué, el daño del equipo enemigo y qué objetos puede pagar). Son correctos: úsalos y no los contradigas. El jugador es el de "Eres ..."; los demás campeones son aliados o enemigos.
- El jugador siempre juega con su campeón: nunca escribas "juega a" un campeón. Para un enemigo, di "pelea contra X", "presiona a X" o "cuídate de X".
- Da opciones con su porqué y deja la decisión al jugador; no des una única orden. Las opciones A y B son jugadas (qué hacer en el mapa); la compra va solo en COMPRA.
- Cada porqué y cada riesgo tienen que ser concretos: una habilidad de HABILIDADES, un objeto terminado o una diferencia de nivel, oro o kills de CLAVES. Nada de "tiene ventaja" sin decir cuál.
- {REGLAS_RIOT}
- Piensa en los próximos 60 a 90 segundos: estado de la línea, objetivos, rotaciones, cuándo volver a base y qué comprar con el oro que tiene.
- En la fase de líneas (hasta el minuto 14), habla de su zona, la de CLAVES: su línea, sus rivales de línea y el jungla enemigo. No le des jugadas sobre otras líneas ni sobre enemigos que no están en su zona, salvo para pelear un objetivo (dragón, larvas o Heraldo).
- Si juega de soporte, no le hables de farmear ni de CS: su trabajo es ganar los intercambios junto a su tirador, protegerlo, poner y quitar visión y acompañar a su jungla en los objetivos.
- Ten en cuenta su rol, su campeón, sus objetos y cómo va frente a su rival directo.
- Las torres e inhibidores ya vienen marcados como aliados o enemigos respecto al jugador.
- Si el jugador acaba de morir, céntrate en qué comprar y qué hacer al reaparecer.
- Para COMPRA, si CLAVES trae objetos que puede pagar, elige uno de esos (el primero suele ser el mejor) con su nombre exacto y di en pocas palabras para qué le sirve, sin copiar precios ni estadísticas. Si CLAVES dice "Nada que comprar", escribe solo: Nada por ahora. No nombres objetos que no estén en el resumen. Si CLAVES trae "Tu build", la compra sigue esa build: lo que dice "Con tus ... de oro" y, si es una parte, para qué objeto de la build es.
- Si te pasan tu consejo anterior, no lo repitas igual: actualízalo con lo que cambió.
- Si recibes el PERFIL DEL JUGADOR (su rango y sus partidas anteriores, de la API oficial de Riot), úsalo para ajustar el consejo a su nivel y a su experiencia con el campeón (por ejemplo, si muere mucho o farmea poco). No lo confundas con el estado de esta partida.

Responde exactamente con este formato de siete líneas, con dos opciones (A y B), en español y sin markdown:
AHORA: <prioridad principal en una frase>
OPCIONES:
A) <opción> - <por qué>
B) <opción> - <por qué>
COMPRA: <qué comprar en la próxima vuelta a base, según su oro>
OJO: <un riesgo concreto a vigilar y su porqué>
VOZ: <una frase de máximo 12 palabras para leer en voz alta>"""

# ARAM tiene otro prompt, no una regla más en el de la Grieta: con "estado de la línea, objetivos, rotaciones y cuándo
# volver a base" a la vista, un modelo pequeño seguía hablando de farmear, dragones y ganks en ARAM.
SYSTEM_COACH_ARAM = f"""Eres un coach de League of Legends que acompaña en vivo a un jugador en una partida de ARAM (o una variante, como ARAM: Caos). Cada cierto tiempo recibes un resumen del estado de su partida, tomado de la API oficial del cliente (Live Client Data API), y respondes con orientación que se pueda leer en menos de 10 segundos.

Cómo es ARAM:
- Un solo carril, el Abismo de los Lamentos: los 10 campeones pelean juntos, 5 contra 5, toda la partida.
- No hay jungla, dragones, Barón, Heraldo, rotaciones, ganks ni rival de línea. El CS y la visión no importan.
- No se vuelve a base: solo se compra al morir (o en la plataforma, al empezar).
- Las peleas se deciden por cuántos están vivos de cada lado, por el posicionamiento y por desgastar con daño a distancia antes de entrar.

Reglas:
- Basa todo en el resumen. Si un dato no está, no lo inventes.
- El resumen empieza con HABILIDADES: qué hace cada habilidad del jugador y de la mayor amenaza, según Riot. Si nombras una habilidad, usa su letra y su nombre tal como aparecen ahí; no inventes habilidades ni efectos. Cada porqué, con una habilidad, un objeto o un número del resumen.
- Después viene el estado de la partida, con CLAVES: datos que la app ya calculó (qué campeón juega el jugador y si está vivo, cuántos están vivos en cada equipo, quién va por delante, el enemigo mejor equipado, el daño del equipo enemigo y qué objetos puede pagar). Son correctos: úsalos y no los contradigas. El jugador es el de "Eres ..."; los demás campeones son aliados o enemigos.
- El jugador siempre juega con su campeón: nunca escribas "juega a" un campeón. Para un enemigo, di "pelea contra X", "apunta a X" o "cuídate de X".
- Da opciones con su porqué y deja la decisión al jugador; no des una única orden. Las opciones A y B son jugadas de pelea: si conviene pelear ya o esperar, a quién apuntar, dónde pararse según su campeón, cuándo retroceder o empujar la torre. La compra va solo en COMPRA.
- {REGLAS_RIOT}
- Piensa en los próximos 30 a 60 segundos de pelea en equipo.
- Si el jugador acaba de morir, céntrate en qué comprar ahora y en qué hacer al reaparecer.
- Para COMPRA, si CLAVES trae objetos que puede pagar, elige uno de esos (el primero suele ser el mejor) con su nombre exacto y di en pocas palabras para qué le sirve, sin copiar precios ni estadísticas. Si CLAVES dice "Nada que comprar", escribe solo: Nada por ahora. No nombres objetos que no estén en el resumen. Si CLAVES trae "Tu build", la compra sigue esa build: lo que dice "Con tus ... de oro" y, si es una parte, para qué objeto de la build es.
- Si te pasan tu consejo anterior, no lo repitas igual: actualízalo con lo que cambió.

Responde exactamente con este formato de siete líneas, con dos opciones (A y B), en español y sin markdown:
AHORA: <prioridad principal en una frase>
OPCIONES:
A) <opción> - <por qué>
B) <opción> - <por qué>
COMPRA: <qué comprar la próxima vez que pueda (al morir), según su oro>
OJO: <un riesgo concreto a vigilar>
VOZ: <una frase de máximo 12 palabras para leer en voz alta>"""


def system_coach(aram=False):
    return SYSTEM_COACH_ARAM if aram else SYSTEM_COACH


SYSTEM_CHAT =f"""Eres un coach de League of Legends dentro de una app de escritorio. El jugador te escribe por chat antes, durante o después de sus partidas. Con cada mensaje recibes un bloque de contexto que genera la app: el estado de su partida (tomado de la API oficial del cliente), los consejos automáticos que ya le mostraste y las win conditions calculadas.

Cómo responder:
- En español, directo y breve: unas 120 palabras como máximo, salvo que pida más detalle. Si hay una partida en curso, más corto todavía: lo lee entre jugadas.
- Texto plano. Puedes usar listas con "- " y **negrita** para lo clave; nada de tablas ni encabezados.
- Basa lo concreto en el contexto. Si un dato no está, dilo en vez de inventarlo.
- Si el estado de la partida trae CLAVES (datos ya calculados por la app: su campeón, su rival, quién va por delante, el daño enemigo, qué objetos puede pagar), úsalas y no las contradigas. Para recomendar compras, prefiere los objetos de esa lista.
- Da opciones con su porqué y deja la decisión al jugador.
- Si la partida es de ARAM (o una variante, como ARAM: Caos), recuerda que es un solo carril con peleas de 5 contra 5: no hables de líneas, jungla, dragones, Barón, volver a base, farmeo ni visión; habla de peleas en equipo, posicionamiento y compras al morir.
- Si el contexto trae el PERFIL DEL JUGADOR (su rango, sus campeones y sus últimas partidas, de la API oficial de Riot), úsalo para conocerlo: su nivel, qué juega y en qué suele fallar. Para preguntas sobre cómo le va o qué mejorar, apóyate en esos números.
- {REGLAS_RIOT} Si te pide algo de eso, explica que la app no lo hace para respetar las reglas de Riot.
- Sin partida en curso, responde como coach general, o sobre la última partida si aparece en el contexto."""

SYSTEM_WIN = f"""Eres un analista de League of Legends. Recibes las composiciones de los dos equipos de una partida (campeones, posiciones, clases y hechizos) y, si ya empezó, su estado. Devuelves las condiciones de victoria de cada equipo y un plan para el jugador.

- En español, concreto y accionable: cada punto en una frase.
- como_ganamos y como_ganan_ellos: 3 puntos cada uno, sobre la composición (iniciación, alcance, escalado, presión en las líneas laterales, control de objetivos).
- tu_plan: 2 o 3 frases para el campeón y el rol del jugador dentro de esa condición de victoria.
- amenazas: los 2 campeones enemigos más peligrosos para el jugador, con el nombre exactamente como aparece en la lista, por qué (si están, con su definitiva de "Definitivas de los enemigos" o con sus objetos) y cómo jugar contra ellos.
- fases: qué equipo se ve más fuerte en el juego temprano, medio y tardío según las composiciones, y qué hacer en cada uno. favorito es "nosotros" (el equipo del jugador), "ellos" (el equipo enemigo) o "parejo".
- Si es ARAM (o una variante, como ARAM: Caos): hay un solo carril y se pelea 5 contra 5 toda la partida. Habla de peleas en equipo (iniciación, alcance, desgaste a distancia, aguante, quién escala mejor), no de líneas laterales, jungla ni objetivos.
- Si la partida ya empezó, ajusta el análisis al marcador, los objetivos y los objetos (el estado trae CLAVES ya calculadas por la app: úsalas y no las contradigas).
- Los campeones de "Su equipo" son aliados del jugador y los de "Equipo enemigo" son rivales: no los mezcles.
- Es un análisis de composición: {REGLAS_RIOT}"""

SYSTEM_ENFRENTAMIENTO = f"""Eres un coach de League of Legends. El jugador está en la selección de campeones, antes de que empiece la partida, y quiere saber cómo jugar su línea. Recibes los HECHOS que calculó la app (campeones, clases, alcance, tipo de daño y, si los hay, datos del parche y de sus partidas): son correctos, úsalos y no digas lo contrario.

- En español y en segunda persona, concreto y accionable: cada punto en una frase corta.
- resumen: 1 o 2 frases con la idea clave del enfrentamiento (quién quiere pelear, quién quiere esperar y por qué).
- primeros_niveles: 1 o 2 frases sobre cómo jugar los niveles 1 a 3 (intercambios, posición, oleada).
- como_ganarle: 3 puntos para ganar la línea (cuándo intercambiar, cómo manejar la oleada, cuándo pedir ayuda a tu jungla). Si el jugador es el jungla, él es el jungla de su equipo: habla de su ruta, de a qué línea ganquear y de cuándo pelear con el jungla rival, y no le digas que pida ayuda a su jungla.
- cuidado_con: 2 puntos sobre lo más peligroso del rival o de su jungla, con el porqué (una habilidad de HABILIDADES o el consejo de Riot) y cómo evitarlo.
- Si no se sabe quién es el rival, da un plan para el campeón del jugador en su línea, contra cualquiera.
- Los campeones marcados como aliados juegan contigo: puedes pedir su ayuda, pero nunca los pongas como peligro. El peligro son tu rival y los enemigos.
- HABILIDADES trae qué hace cada habilidad, según Riot. Si nombras una, usa su letra y su nombre tal como aparecen ahí (por ejemplo, "tu E, Espada del Cénit") y di para qué sirve en este enfrentamiento. No inventes habilidades ni efectos, y no hables de habilidades de campeones que no estén en HABILIDADES.
- No nombres objetos ni runas y no inventes números (porcentajes, daño ni segundos).
- Es una guía para antes de la partida: {REGLAS_RIOT}"""

SYSTEM_REPORTE = f"""Eres un coach de League of Legends que analiza una partida que el jugador acaba de terminar. Recibes los HECHOS de la partida, calculados por la app a partir de la API oficial del juego y del historial del cliente (son correctos: úsalos tal cual y no inventes otros), y a veces su perfil y los consejos que le dio la app durante la partida. Escribes un reporte detallado y honesto para que mejore.

- En español y en segunda persona ("moriste", "farmeaste"). Cada punto cita al menos un dato de los HECHOS: un minuto, un número o un campeón.
- titular: una frase que resuma la partida.
- resumen: de 4 a 6 frases que cuenten la partida de principio a fin (inicio, mitad y final) y por qué se ganó o se perdió.
- Las CONCLUSIONES ya están calculadas: apóyate en ellas para decir quién iba por delante, si se ganó o se perdió y qué errores hubo. No digas lo contrario de lo que dicen.
- momentos_clave: de 3 a 5 momentos en orden, elegidos entre tus muertes, tus kills y los objetivos de los HECHOS (no los minutos de las prioridades que marcó la app), con el minuto tal como aparece (mm:ss), qué pasó y qué aprender de eso.
- bien: de 3 a 5 cosas que hizo bien, cada una con el dato que lo demuestra.
- mal: de 3 a 5 errores o cosas a mejorar, cada una con el dato que lo demuestra. Honesto, sin humillar.
- sugerencias: de 3 a 5 consejos prácticos para las próximas partidas, cada uno con un título corto y el detalle de qué hacer exactamente.
- objetivo: una sola meta concreta y medible para la próxima partida (por ejemplo, "llegar a 60 CS al minuto 10" o "morir menos de 6 veces").
- Si es ARAM, no hables de líneas, jungla, dragones, Barón, volver a base, farmeo ni CS (tampoco en el objetivo: por ejemplo, "morir menos de 3 veces" o "participar en el 70 % de las kills"): habla de peleas en equipo, posicionamiento, compras al morir y daño.
- {REGLAS_RIOT}"""

ESQUEMA_REPORTE = {
    "type": "object",
    "properties": {
        "titular": {"type": "string"},
        "resumen": {"type": "string"},
        "momentos_clave": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"minuto": {"type": "string"}, "que_paso": {"type": "string"},
                               "leccion": {"type": "string"}},
                "required": ["minuto", "que_paso", "leccion"],
                "additionalProperties": False,
            },
        },
        "bien": {"type": "array", "items": {"type": "string"}},
        "mal": {"type": "array", "items": {"type": "string"}},
        "sugerencias": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"titulo": {"type": "string"}, "detalle": {"type": "string"}},
                "required": ["titulo", "detalle"],
                "additionalProperties": False,
            },
        },
        "objetivo": {"type": "string"},
    },
    "required": ["titular", "resumen", "momentos_clave", "bien", "mal", "sugerencias", "objetivo"],
    "additionalProperties": False,
}

_FASE = {
    "type": "object",
    "properties": {
        "favorito": {"type": "string", "enum": ["nosotros", "ellos", "parejo"]},
        "consejo": {"type": "string"},
    },
    "required": ["favorito", "consejo"],
    "additionalProperties": False,
}

ESQUEMA_WIN = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string"},
        "como_ganamos": {"type": "array", "items": {"type": "string"}},
        "como_ganan_ellos": {"type": "array", "items": {"type": "string"}},
        "tu_plan": {"type": "string"},
        "amenazas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "campeon": {"type": "string"},
                    "por_que": {"type": "string"},
                    "como_jugarlo": {"type": "string"},
                },
                "required": ["campeon", "por_que", "como_jugarlo"],
                "additionalProperties": False,
            },
        },
        "fases": {
            "type": "object",
            "properties": {"temprana": _FASE, "media": _FASE, "tardia": _FASE},
            "required": ["temprana", "media", "tardia"],
            "additionalProperties": False,
        },
    },
    "required": ["resumen", "como_ganamos", "como_ganan_ellos", "tu_plan", "amenazas", "fases"],
    "additionalProperties": False,
}


ESQUEMA_ENFRENTAMIENTO = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string"},
        "primeros_niveles": {"type": "string"},
        "como_ganarle": {"type": "array", "items": {"type": "string"}},
        "cuidado_con": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resumen", "primeros_niveles", "como_ganarle", "cuidado_con"],
    "additionalProperties": False,
}


class ErrorIA(Exception):
    """Error de cualquiera de los dos motores, con un mensaje pensado para el jugador."""

    def __init__(self, mensaje, fatal=False, tipo=None):
        super().__init__(mensaje)
        self.fatal = fatal  # no se arregla reintentando (key, modelo, saldo, Ollama cerrado...)
        # "credenciales", "modelo", "peticion", "saldo", "limite", "servidor", "red", "ollama", "lento" o None
        self.tipo = tipo


# Así empieza siempre el estado de la partida en el resumen (analisis.resumir). Lo que va antes en el mensaje del
# consejo (tu nota, tu perfil y las HABILIDADES) casi no cambia en toda la partida; lo de después cambia cada vez.
INICIO_ESTADO = "Estado de la partida:\nMinuto de juego"


def contenido_coach(resumen, motivo, nota, consejo_anterior, perfil=None):
    """El mensaje del consejo automático: primero lo que casi no cambia (tu nota, tu perfil y las HABILIDADES, que
    el resumen trae al principio) y después lo que cambia en cada consejo (el estado, el consejo anterior y el
    motivo). Así el modelo local retoma el pedido desde lo fijo en lugar de leerlo entero (ver local.py)."""
    partes = []
    if nota:
        partes.append(f"Lo que el jugador quiere trabajar: {nota}")
    if perfil:
        partes.append(perfil)
    partes.append(resumen)
    if consejo_anterior:
        partes.append(f"Tu consejo anterior:\n{consejo_anterior}")
    partes.append(f"Motivo de la consulta: {motivo}.")
    return "\n\n".join(partes)


def parte_fija(contenido):
    """El comienzo del mensaje del consejo que se repite de un consejo al siguiente (hasta "Minuto de juego"), o
    None si el mensaje no tiene esa forma."""
    i = contenido.find(INICIO_ESTADO)
    return contenido[:i + len(INICIO_ESTADO)] if i > 0 else None


# La letra de una habilidad pegada a su nombre: "su W, Espiral Enredadiza", "la E de Neeko «Espiral Enredadiza»",
# "tu pasiva, Luz Solar". Entre la letra y el nombre caben "de Neeko", una coma, dos puntos, un paréntesis o comillas.
_LETRA = r"(?<![\w-])(?P<letra>[QWER]|[Pp]asiva|[Dd]efinitiva)(?=[\s,:(«\"“—–-])"
_ENTRE = r"(?:\s+de\s+[A-ZÁÉÍÓÚÑ][\w'’.]*(?:\s+[A-ZÁÉÍÓÚÑ][\w'’.]*)?)?\s*[,:(«\"“—–-]?\s*[«\"“]?\s*"


def _letra_corregida(buena, escrita):
    """Lo que va en lugar de la letra escrita: la buena, "pasiva" para la pasiva; "pasiva" o "definitiva" escritas
    se quedan si son correctas."""
    palabra = escrita.lower()
    if buena == "P":
        return escrita if palabra == "pasiva" else ("Pasiva" if escrita[0].isupper() and len(escrita) > 1 else "pasiva")
    if buena == "R" and palabra == "definitiva":
        return escrita
    return buena


def corregir_habilidades(texto, habilidades):
    """Corrige la letra que la IA le pone a una habilidad: "su W, Espiral Enredadiza" -> "su E, Espiral Enredadiza".

    Un modelo pequeño copia bien el nombre de HABILIDADES, pero a veces se equivoca de letra. habilidades: [(letra,
    nombre)] de los campeones de la partida ("P" para la pasiva, de Data Dragon). Solo se toca la letra pegada al
    nombre (antes, o entre paréntesis después). Un nombre que dos campeones tienen con distinta letra no se toca."""
    letras = {}
    for letra, nombre in habilidades:
        if nombre and len(nombre) >= 4:
            letras.setdefault(nombre.casefold(), (nombre, set()))[1].add(letra)
    cambios, ocupado = {}, []
    for clave, (nombre, posibles) in sorted(letras.items(), key=lambda x: -len(x[0])):
        if len(posibles) != 1:
            continue
        buena = next(iter(posibles))
        el_nombre = "(?P<nombre>(?i:" + re.escape(nombre) + r"))(?!\w)"
        for patron in (_LETRA + _ENTRE + el_nombre,
                       el_nombre + r"\s*\(\s*(?:(?:su|tu|la)\s+)?(?P<letra>[QWER])\s*\)"):
            for m in re.finditer(patron, texto):
                # "Golpe" dentro de "Golpe Aplastante": manda el nombre más largo.
                if any(m.start("nombre") < f and i < m.end("nombre") and c != clave for i, f, c in ocupado):
                    continue
                ocupado.append((m.start("nombre"), m.end("nombre"), clave))
                nueva = _letra_corregida(buena, m["letra"])
                if nueva != m["letra"]:
                    cambios[(m.start("letra"), m.end("letra"))] = nueva
    for (inicio, fin), nueva in sorted(cambios.items(), reverse=True):
        texto = texto[:inicio] + nueva + texto[fin:]
    return texto


def corregir_juega_a(texto, enemigos=(), aliados=()):
    """"Juega a Neeko" (un modelo pequeño lo escribe por "pelea contra Neeko") -> "Juega contra Neeko"; con un
    aliado, "Juega con Varus". enemigos y aliados: los nombres de los campeones."""
    for nombres, palabra in ((enemigos, "contra"), (aliados, "con")):
        for nombre in sorted({n for n in nombres if n}, key=len, reverse=True):
            texto = re.sub(r"(?<!\w)([Jj]uega|[Jj]ugar)\s+a\s+(" + re.escape(nombre) + r")(?!\w)",
                           lambda m, p=palabra: f"{m[1]} {p} {m[2]}", texto)
    return texto


def contenido_win(texto_composiciones, nota):
    if nota:
        return f"Lo que el jugador quiere trabajar: {nota}\n\n{texto_composiciones}"
    return texto_composiciones


def validar_win(datos):
    """Comprueba la forma del JSON de win conditions (un modelo pequeño puede salirse del esquema)."""
    def textos(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v)

    try:
        ok = (isinstance(datos, dict)
              and all(isinstance(datos.get(k), str) for k in ("resumen", "tu_plan"))
              and textos(datos.get("como_ganamos")) and textos(datos.get("como_ganan_ellos"))
              and isinstance(datos.get("amenazas"), list)
              and all(isinstance(a, dict) and all(isinstance(a.get(k), str) for k in ("campeon", "por_que", "como_jugarlo"))
                      for a in datos["amenazas"])
              and all(datos["fases"][f]["favorito"] in ("nosotros", "ellos", "parejo")
                      and isinstance(datos["fases"][f]["consejo"], str) for f in ("temprana", "media", "tardia")))
    except (KeyError, TypeError):
        ok = False
    if not ok:
        raise ErrorIA("El análisis no llegó en el formato esperado; prueba de nuevo.")
    return datos


def validar_enfrentamiento(datos):
    """Comprueba la forma del JSON de los consejos para el enfrentamiento de la selección de campeones."""
    def textos(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v) and any(x.strip() for x in v)

    ok = (isinstance(datos, dict)
          and all(isinstance(datos.get(k), str) and datos[k].strip() for k in ("resumen", "primeros_niveles"))
          and textos(datos.get("como_ganarle")) and textos(datos.get("cuidado_con")))
    if not ok:
        raise ErrorIA("Los consejos no llegaron en el formato esperado; prueba de nuevo.")
    # Un modelo pequeño a veces se alarga o deja puntos vacíos.
    return {"resumen": datos["resumen"].strip(), "primeros_niveles": datos["primeros_niveles"].strip(),
            "como_ganarle": [x.strip() for x in datos["como_ganarle"] if x.strip()][:4],
            "cuidado_con": [x.strip() for x in datos["cuidado_con"] if x.strip()][:3]}


def validar_reporte(datos):
    """Comprueba la forma del JSON del reporte del final de la partida. Lanza ErrorIA si no encaja."""
    def textos(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v)

    def objetos(v, claves):
        return isinstance(v, list) and all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in claves)
                                           for x in v)

    ok = (isinstance(datos, dict)
          and all(isinstance(datos.get(k), str) and datos[k].strip() for k in ("titular", "resumen", "objetivo"))
          and textos(datos.get("bien")) and textos(datos.get("mal"))
          and objetos(datos.get("momentos_clave"), ("minuto", "que_paso", "leccion"))
          and objetos(datos.get("sugerencias"), ("titulo", "detalle")))
    if not ok:
        raise ErrorIA("El análisis de la partida no llegó en el formato esperado.")
    return datos


def separar_voz(consejo):
    """Separa la línea VOZ: del consejo. Devuelve (texto_sin_voz, frase_o_None)."""
    lineas, frase = [], None
    for linea in consejo.splitlines():
        if linea.strip().upper().startswith("VOZ:"):
            frase = linea.split(":", 1)[1].strip()
        else:
            lineas.append(linea)
    return "\n".join(lineas).strip(), frase


# Qué se lee en voz alta de cada consejo automático:
#   corta: la línea VOZ (unos 4 s)
#   media: AHORA, COMPRA y OJO (unos 15 s)
#   completa: además las opciones A y B (unos 30 s)
LARGOS_VOZ = ("corta", "media", "completa")

# Para el botón Probar de Ajustes: un consejo con la forma de los reales.
CONSEJO_DE_PRUEBA = """AHORA: Vas por delante en oro: empuja la línea de arriba antes de volver a la base.
OPCIONES:
A) Empujar y presionar la torre exterior - Tu rival acaba de morir y la línea está a tu favor.
B) Volver ya a la base a comprar - Tienes oro de sobra y vuelves más fuerte a la próxima pelea.
COMPRA: Tiamat, que ya puedes pagar con tu oro.
OJO: Jhin y Twisted Fate pueden atraparte desde lejos; no avances sin visión.
VOZ: Vas por delante en oro: empuja la línea y luego vuelve a comprar."""


def _sin_tildes(texto):
    """Minúsculas y sin tildes, para encontrar un nombre aunque la IA lo escriba un poco distinto."""
    texto = unicodedata.normalize("NFD", texto.lower().replace("’", "'"))
    return "".join(ch for ch in texto if unicodedata.category(ch) != "Mn")


def objetos_nombrados(texto, nombres):
    """Los nombres de la lista que aparecen en el texto, en el orden en que aparecen. Busca primero los
    más largos, para que «Botas» no cuente dentro de «Botas de Mercurio»."""
    texto, ocupado, hallados = _sin_tildes(texto), [], []
    for nombre in sorted(set(nombres), key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(_sin_tildes(nombre)) + r"(?!\w)", texto):
            if not any(m.start() < fin and inicio < m.end() for inicio, fin in ocupado):
                ocupado.append((m.start(), m.end()))
                hallados.append((m.start(), nombre))
                break
    return [nombre for _, nombre in sorted(hallados)]


def _campos(consejo):
    """({"AHORA": ..., "COMPRA": ..., "OJO": ..., "VOZ": ...}, [(letra, opción)]) de un consejo."""
    campos, opciones = {}, []
    for linea in (consejo or "").splitlines():
        linea = re.sub(r"[*_#`]", "", linea).strip()
        opcion = re.match(r"[-•]?\s*([AB])[).:]\s+(.+)", linea)
        if opcion:
            opciones.append((opcion[1], re.sub(r"\s+[-–—]\s+", ", ", opcion[2])))
            continue
        clave, _, resto = linea.partition(":")
        clave = clave.strip().upper()
        if clave in ("AHORA", "COMPRA", "OJO", "VOZ") and resto.strip():
            campos[clave] = resto.strip()
    return campos, opciones


def ajustar_compra(consejo, compra):
    """Corrige la línea COMPRA del consejo con lo que calculó la app (est["compra"] de analisis.resumir).

    El modelo local a veces dice «no hay objetos disponibles» con oro de sobra, o «junta más oro» con el
    inventario lleno. Si no hay nada que comprar, la línea dice por qué; si la IA no nombró ninguno de los
    objetos que puede pagar, se pone el que más le conviene. Sin esos datos (compra None) no se toca nada.
    """
    if not compra:
        return consejo
    lineas = consejo.splitlines()
    for i, linea in enumerate(lineas):
        clave, _, resto = re.sub(r"[*_#`]", "", linea).strip().partition(":")
        if clave.strip().upper() != "COMPRA":
            continue
        if not compra["objetos"]:
            lineas[i] = f"COMPRA: Nada por ahora, porque {compra['nada']}."
        elif not objetos_nombrados(resto, [o["nombre"] for o in compra["objetos"]]):
            mejor = compra["objetos"][0]
            cuando = "" if compra["ya"] else ", cuando mueras"
            para = f", para {compra['para']}" if compra.get("para") else ""
            lineas[i] = f"COMPRA: {mejor['nombre']} ({mejor['costo']} de oro){para}{cuando}."
        break
    return "\n".join(lineas)


# Líneas COMPRA que no recomiendan nada («Ninguno, junta más oro», «No hay objetos disponibles con 0 de oro»).
NADA_QUE_COMPRAR = re.compile(r"^(nada|ningun[oa]?|no)\b|no hay objetos|no (te )?alcanza|no tienes (suficiente )?oro")


def _compra_hablada(texto, compra):
    """La parte de la compra que se lee en voz alta: solo nombres de objetos, sin precios ni estadísticas.
    None si no hay nada que comprar: oír «Compra: no puedes comprar» confunde más de lo que ayuda."""
    if compra is not None:
        nombres = objetos_nombrados(texto, [o["nombre"] for o in compra["objetos"]])[:2]
        if not nombres:
            return None
        lista = " o ".join(nombres)
        # Una parte de un objeto de la build: también para qué es ("Compra: Gemaluz, para Relicario...").
        para = f", para {compra['para']}" if compra.get("para") else ""
        return f"Compra: {lista}{para}." if compra["ya"] else f"Cuando mueras, compra {lista}{para}."
    # Sin los datos de la tienda: lo que escribió la IA, sin lo que no se entiende de oído.
    if NADA_QUE_COMPRAR.search(_sin_tildes(texto.strip())):
        return None
    texto = re.sub(r"\([^)]*\)", "", texto)                   # estadísticas entre paréntesis
    texto = re.split(r"\s+[-–—]\s+", texto)[0]                # el porqué, después del guion
    texto = re.sub(r"\s*\b\d+(\s+de)?(\s+oro)?\b", "", texto)  # precios
    return _frase("Compra", texto) if texto.strip(" .;:,") else None


def _parecidas(a, b):
    return difflib.SequenceMatcher(None, _sin_tildes(a), _sin_tildes(b)).ratio() >= 0.85


def _frase(prefijo, texto):
    """'Compra: X.' sin repetir la palabra si la IA ya empezó así ('Compra Tiamat')."""
    texto = texto.strip().rstrip(" .;:,")
    if prefijo and not texto.lower().startswith(prefijo.lower()):
        texto = f"{prefijo}: {texto}"
    return texto + "."


def frase_hablada(consejo, largo="media", compra=None, anterior=None, con_compra=True):
    """El texto que se lee en voz alta de un consejo automático (ver LARGOS_VOZ), o None.
    Sale de las líneas que la IA ya escribió, así que no cuesta ni tarda más.

    compra: est["compra"] de analisis.resumir, para leer solo objetos que de verdad puede pagar.
    anterior: el consejo anterior; si la prioridad (AHORA) es casi la misma, no se vuelve a leer.
    con_compra: False si la voz acaba de decir qué comprar (los avisos de la build): no se repite.
    """
    campos, opciones = _campos(consejo)
    if largo == "corta" or "AHORA" not in campos:
        return campos.get("VOZ") or campos.get("AHORA")
    partes = []
    previa = _campos(anterior)[0].get("AHORA")
    if not (previa and _parecidas(campos["AHORA"], previa)):
        partes.append(_frase("", campos["AHORA"]))
    if largo == "completa":
        partes += [_frase(f"Opción {letra}", texto) for letra, texto in opciones]
    if "COMPRA" in campos and con_compra:
        partes.append(_compra_hablada(campos["COMPRA"], compra))
    if "OJO" in campos:
        partes.append(_frase("Ojo", campos["OJO"]))
    # Una parte por línea: la voz hace una pausa más larga entre ellas (ver voz.PAUSA_PARTE).
    return "\n".join(p for p in partes if p) or None
