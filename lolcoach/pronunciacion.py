"""Los nombres de los campeones, escritos para que una voz en español los diga como en inglés.

Las voces de Piper y la de Windows leen con las reglas del español: "Twisted Fate" sonaba «tuisted fate»
y "Jhin", «jin» con jota. Antes de leer en voz alta, cada nombre se cambia por cómo suena en inglés
escrito a la española ("Tuísted Féit", "Yin"). En la pantalla no cambia nada.

Solo están los nombres que una voz en español lee distinto que en inglés (Lux, Zed o Teemo ya suenan
bien). La pronunciación es la oficial en inglés; la tilde marca la sílaba fuerte. Para un campeón nuevo,
basta con agregarlo aquí. Notas para escribirlos: la "sh" se lee bien al principio o al final de una
palabra, pero en medio suena a "s" (por eso "Lú shan"); "gü" para el sonido de "Gwen".
"""

import re

PRONUNCIACION = {
    "Aatrox": "Átrox",
    "Akshan": "Ak shán",
    "Alistar": "Álistar",
    "Ambessa": "Ambésa",
    "Amumu": "Ámumu",
    "Annie": "Áni",
    "Ashe": "Ash",
    "Aurelion Sol": "Orélion Sol",
    "Aurora": "Oróra",
    "Bel'Veth": "Bélvet",
    "Blitzcrank": "Blítscrank",
    "Braum": "Bráum",
    "Briar": "Bráiar",
    "Caitlyn": "Kéitlin",
    "Camille": "Kamíl",
    "Cassiopeia": "Kasiopía",
    "Cho'Gath": "Chógat",
    "Darius": "Dérius",
    "Diana": "Daiána",
    "Draven": "Dréiven",
    "Elise": "Elís",
    "Evelynn": "Évelin",
    "Ezreal": "Ésrial",
    "Fiddlesticks": "Fídelstiks",
    "Fizz": "Fis",
    "Gangplank": "Gángplank",
    "Graves": "Gréivs",
    "Gwen": "Güén",
    "Hecarim": "Jékarim",
    "Heimerdinger": "Jáimerdinguer",
    "Hwei": "Juéi",
    "Illaoi": "Iláui",
    "Irelia": "Airília",
    "Ivern": "Áivern",
    "Janna": "Yána",
    "Jarvan": "Yárvan",
    "Jarvan IV": "Yárvan Cuarto",
    "Jax": "Yax",
    "Jayce": "Yéis",
    "Jhin": "Yin",
    "Jinx": "Yinx",
    "K'Sante": "Kasántei",
    "Kai'Sa": "Káisa",
    "Kassadin": "Kásadin",
    "Kayle": "Kéil",
    "Kayn": "Kéin",
    "Kha'Zix": "Kasíks",
    "Kindred": "Kíndred",
    "Kog'Maw": "Kógmo",
    "LeBlanc": "Leblánk",
    "Lee Sin": "Li Sin",
    "Leona": "Lióna",
    "Lillia": "Lília",
    "Lissandra": "Lisándra",
    "Locke": "Lok",
    "Lucian": "Lú shan",
    "Malphite": "Málfait",
    "Malzahar": "Málsajar",
    "Maokai": "Máukai",
    "Master Yi": "Máster Yi",
    "Miss Fortune": "Mis Fórchun",
    "Mordekaiser": "Mordekáiser",
    "Naafiri": "Nafíri",
    "Nasus": "Néisus",
    "Nautilus": "Nótilus",
    "Neeko": "Níko",
    "Nidalee": "Nídali",
    "Nocturne": "Nókturn",
    "Nunu & Willump": "Núnu y Wílamp",
    "Nunu y Willump": "Núnu y Wílamp",
    "Olaf": "Ólaf",
    "Orianna": "Oriána",
    "Pantheon": "Pántion",
    "Poppy": "Pópi",
    "Pyke": "Páik",
    "Quinn": "Kuín",
    "Rell": "Rel",
    "Rengar": "Réngar",
    "Rumble": "Rámbel",
    "Ryze": "Ráis",
    "Sejuani": "Seuáni",
    "Seraphine": "Sérafin",
    "Shyvana": "Shaivána",
    "Singed": "Sín yed",
    "Sion": "Sáion",
    "Sivir": "Sívir",
    "Skarner": "Skárner",
    "Smolder": "Smólder",
    "Swain": "Suéin",
    "Sylas": "Sáilas",
    "Taric": "Tárik",
    "Teemo": "Tímo",
    "Trundle": "Trándel",
    "Tryndamere": "Tríndamir",
    "Twisted Fate": "Tuísted Féit",
    "Twitch": "Tuích",
    "Udyr": "Údir",
    "Urgot": "Érgot",
    "Vayne": "Véin",
    "Veigar": "Véigar",
    "Vel'Koz": "Vélkos",
    "Viego": "Viéigo",
    "Viktor": "Víktor",
    "Vladimir": "Vládimir",
    "Volibear": "Vóliber",
    "Warwick": "Wórik",
    "Willump": "Wílamp",
    "Wukong": "Wukóng",
    "Xayah": "Sáia",
    "Xerath": "Sérat",
    "Xin Zhao": "Shin Yáu",
    "Yasuo": "Yasúo",
    "Yorick": "Yórik",
    "Yuumi": "Yúmi",
    "Zaahen": "Sájen",
    "Zilean": "Sáilian",
    "Zoe": "Sóui",
    "Zyra": "Sáira",
}


def _patron(nombre):
    """La primera letra tal cual (en mayúscula: así "leona" o "vi" en una frase no se tocan) y el resto sin
    importar mayúsculas, con o sin apóstrofo ("Cho'Gath", "Chogath", "Cho Gath") y con «y»/«and»/«&»."""
    partes = []
    for i, c in enumerate(nombre):
        if c in "'’":
            partes.append(r"['’ ]?")
        elif c == " ":
            partes.append(r"\s+")
        elif c == "&":
            partes.append(r"(?:&|y|and)")
        else:
            partes.append(re.escape(c))
    return partes[0] + "(?i:" + "".join(partes[1:]) + ")"


_NOMBRES = sorted(PRONUNCIACION, key=len, reverse=True)  # los largos primero: "Jarvan IV" antes que "Jarvan"
_BUSCAR = re.compile(r"(?<![\w'’])(?:" + "|".join(f"(?P<n{i}>{_patron(n)})" for i, n in enumerate(_NOMBRES))
                     + r")(?![\w'’])")


def adaptar(frase):
    """La frase con los nombres de los campeones escritos para que la voz los diga como en inglés."""
    if not frase:
        return frase
    return _BUSCAR.sub(lambda m: PRONUNCIACION[_NOMBRES[int(m.lastgroup[1:])]], frase)
