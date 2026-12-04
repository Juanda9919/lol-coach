"""La información del parche para la pestaña Parche (datos/parche.json).

- Las notas del parche: de la página oficial de Riot en español (leagueoflegends.com/es-mx), con los cambios a
  campeones, a objetos y el resto de secciones.
- Qué campeones están fuertes en cada línea: del servicio público de OP.GG (mcp-api.op.gg), gratis y sin cuenta
  ni clave. Riot no publica esta lista. No se le manda nada del jugador. Se puede desactivar en Ajustes.

Se actualiza una vez al día con una tarea programada de Windows (actualizar_parche.py; la crea tarea.py) y al
abrir la app si los datos son viejos. Si una fuente falla se conservan sus datos anteriores.
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

from . import CARPETA_DATOS

RUTA = CARPETA_DATOS / "parche.json"
LISTA_NOTAS = "https://www.leagueoflegends.com/es-mx/news/tags/patch-notes/"
URL_NOTAS = "https://www.leagueoflegends.com/es-mx/news/game-updates/league-of-legends-patch-{}-{}-notes/"
MCP_OPGG = "https://mcp-api.op.gg/mcp"
LINEAS = ("top", "jungle", "mid", "adc", "support")
CLIENTE = "LoLCoach/1.0"
HORAS_VIGENCIA = 20  # al abrir la app se actualiza si los datos tienen más de esto
log = logging.getLogger(__name__)


class ErrorParche(Exception):
    pass


def _pedir(url, datos=None, cabeceras=None, timeout=30):
    req = urllib.request.Request(url, data=datos, headers={"User-Agent": CLIENTE, **(cabeceras or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise ErrorParche(f"{url.split('/')[2]} respondió con el error {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        motivo = getattr(e, "reason", e)
        raise ErrorParche(f"No pude conectar con {url.split('/')[2]} ({motivo}). ¿Hay internet?") from e


# ---------------------------------------------------------------------------
# Notas del parche (oficiales de Riot)
# ---------------------------------------------------------------------------

def ultima_version():
    """(año, número) de las notas más recientes publicadas, p. ej. (26, 23)."""
    _, html = _pedir(LISTA_NOTAS)
    versiones = {(int(a), int(n)) for a, n in re.findall(r"league-of-legends-patch-(\d+)-(\d+)-notes", html)}
    if not versiones:
        raise ErrorParche("No encontré las notas del parche en la página de Riot (¿cambió la página?).")
    return max(versiones)


_ICONO = re.compile(r"/img/(champion|item|spell|passive)/([^/?#]+?)\.png")


def _icono(src):
    m = _ICONO.search(src or "")
    return {"tipo": m.group(1), "id": m.group(2)} if m else None


class _LectorNotas(HTMLParser):
    """Recorre el HTML de las notas y arma secciones -> bloques -> grupos -> líneas.

    sección: un <h2 id="patch-..."> ("Campeones", "Objetos", "ARAM"...).
    bloque: un <h3 class="change-title"> (un campeón u objeto) con su ícono y la explicación de Riot.
    grupo: un <h4> (una habilidad, "Estadísticas base"...) con sus líneas (<li>, <p> o una cita).
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.secciones = []
        self.imagen = None       # la infografía de "Versión en breve"
        self._dentro = False     # dentro de id="patch-notes-container"
        self._fin = False
        self._ignorar = 0        # <style> / <script>
        self._titulo = None      # (etiqueta, [textos], ícono) de un h2/h3/h4 abierto
        self._cita = None        # [textos] de un <blockquote> abierto
        self._parrafo = None     # [textos] de un <p> abierto (fuera de listas y citas)
        self._negrita = 0        # profundidad de <strong>/<b>
        self._suelto = False     # si el <p> abierto tiene texto fuera de la negrita
        self._items = []         # pila de [textos] de los <li> abiertos (listas anidadas)
        self._ultimo_icono = None

    # -- estructura --------------------------------------------------------
    def _seccion(self):
        return self.secciones[-1] if self.secciones else None

    def _bloque(self):
        s = self._seccion()
        if s is None:
            return None
        if not s["bloques"]:
            s["bloques"].append({"titulo": None, "icono": None, "contexto": "", "grupos": []})
        return s["bloques"][-1]

    def _grupo(self):
        b = self._bloque()
        if b is None:
            return None
        if not b["grupos"]:
            b["grupos"].append({"titulo": None, "icono": None, "lineas": []})
        return b["grupos"][-1]

    def _linea(self, tipo, partes, nivel=0):
        texto = " ".join("".join(partes).split())
        g = self._grupo()
        if texto and g is not None:
            g["lineas"].append({"tipo": tipo, "texto": texto, **({"nivel": nivel} if nivel else {})})

    # -- eventos del parser ------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == "patch-notes-container":
            self._dentro = True
        if not self._dentro or self._fin:
            return
        if tag in ("style", "script"):
            self._ignorar += 1
            return
        clase = a.get("class") or ""
        if tag == "h2":
            if not (a.get("id") or "").startswith("patch-"):
                self._fin = True  # "Contenido relacionado": ya no es parte de las notas
                return
            self._titulo = ("h2", [], a.get("id"))
        elif tag == "h3":
            self._titulo = ("h3", [], self._ultimo_icono)
        elif tag == "h4":
            self._titulo = ("h4", [], None)
        elif tag == "img":
            icono = _icono(a.get("src"))
            if self._titulo and self._titulo[0] == "h4" and icono:
                self._titulo = ("h4", self._titulo[1], icono)
            elif icono:
                self._ultimo_icono = icono
            s = self._seccion()
            if s and s["id"] == "patch-patch-highlights" and not self.imagen and "rgpub.io" in (a.get("src") or ""):
                self.imagen = a.get("src")
        elif tag == "blockquote":
            self._cita = []
        elif tag == "li":
            self._items.append([])
        elif tag == "p" and self._cita is None and not self._items:
            self._parrafo, self._suelto = [], False
        elif tag in ("strong", "b"):
            self._negrita += 1
        elif tag == "br":
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if not self._dentro or self._fin:
            return
        if tag in ("style", "script"):
            self._ignorar = max(0, self._ignorar - 1)
            return
        if self._titulo and tag == self._titulo[0]:
            etiqueta, partes, extra = self._titulo
            texto = " ".join("".join(partes).split())
            self._titulo = None
            if etiqueta == "h2":
                self.secciones.append({"id": extra, "titulo": texto, "bloques": []})
            elif etiqueta == "h3" and self._seccion() is not None:
                self._seccion()["bloques"].append({"titulo": texto, "icono": extra, "contexto": "", "grupos": []})
            elif etiqueta == "h4" and self._bloque() is not None:
                self._bloque()["grupos"].append({"titulo": texto, "icono": extra, "lineas": []})
            self._ultimo_icono = None
        elif tag == "blockquote" and self._cita is not None:
            texto = " ".join("".join(self._cita).split())
            self._cita = None
            b = self._bloque()
            # La explicación de Riot justo debajo del nombre del campeón u objeto va aparte; las demás, en orden.
            if b is not None and b["titulo"] and not b["grupos"] and not b["contexto"]:
                b["contexto"] = texto
            else:
                self._linea("cita", [texto])
        elif tag == "li" and self._items:
            partes = self._items.pop()
            self._linea("li", partes, len(self._items))
        elif tag in ("strong", "b"):
            self._negrita = max(0, self._negrita - 1)
        elif tag == "p" and self._parrafo is not None:
            partes, self._parrafo = self._parrafo, None
            texto = " ".join("".join(partes).split())
            g = self._grupo()
            if texto.startswith("/") and g is not None and g["titulo"] and not g["lineas"]:
                g["titulo"] += " " + texto  # "Q: Bumerán" + "/ Pedrada" (Riot lo parte en dos)
            elif texto and not self._suelto and len(texto) <= 60 and self._bloque() is not None:
                # Un párrafo todo en negrita es un subtítulo (el campeón en las secciones de ARAM o Arena):
                # empieza un grupo nuevo para no quedar pegado a la habilidad anterior.
                self._bloque()["grupos"].append({"titulo": None, "icono": None, "lineas": []})
                self._linea("sub", [texto])
            else:
                self._linea("p", partes)

    def handle_data(self, data):
        if not self._dentro or self._fin or self._ignorar:
            return
        if self._titulo:
            self._titulo[1].append(data)
        elif self._cita is not None:
            self._cita.append(data)
        elif self._items:
            self._items[-1].append(data)
        elif self._parrafo is not None:
            self._parrafo.append(data)
            if data.strip() and not self._negrita:
                self._suelto = True


def leer_notas(html):
    """Secciones de las notas del parche, ya ordenadas. Lanza ErrorParche si no se reconoce la página."""
    lector = _LectorNotas()
    lector.feed(html)
    lector.close()
    secciones = []
    for s in lector.secciones:
        bloques = [b for b in s["bloques"] if b["titulo"] or b["contexto"] or any(g["lineas"] for g in b["grupos"])]
        for b in bloques:
            b["grupos"] = [g for g in b["grupos"] if g["lineas"] or g["titulo"]]
        if bloques:
            secciones.append({**s, "bloques": bloques})
    if not any(s["id"] == "patch-champions" for s in secciones) and len(secciones) < 2:
        raise ErrorParche("No reconocí el formato de las notas del parche (¿cambió la página de Riot?).")
    return secciones, lector.imagen


def notas(version=None):
    """Descarga y lee las notas oficiales. version: (año, número); por defecto, las más recientes."""
    version = version or ultima_version()
    url = URL_NOTAS.format(*version)
    _, html = _pedir(url)
    secciones, imagen = leer_notas(html)
    return {"version": f"{version[0]}.{version[1]}", "url": url, "imagen": imagen, "secciones": secciones}


# ---------------------------------------------------------------------------
# Campeones fuertes por línea (OP.GG)
# ---------------------------------------------------------------------------

class _LectorOpgg:
    """El formato compacto de OP.GG:

        class Top: champion,is_rip,play,...
        LolListLaneMetaChampions("en_US","all",Data(Positions([Top("Malphite",false,209149,...),...],[...])))

    Cada Clase(...) se convierte en un dict con los nombres de campo de su línea "class".
    """

    def __init__(self, texto):
        self.clases = {}
        cuerpo = []
        for linea in texto.splitlines():
            m = re.match(r"\s*class (\w+):\s*(.*)$", linea)
            if m:
                self.clases[m.group(1)] = [c.strip() for c in m.group(2).split(",") if c.strip()]
            elif linea.strip():
                cuerpo.append(linea)
        self.s = "\n".join(cuerpo)
        self.i = 0

    def leer(self):
        return self._valor()

    def _espacios(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def _valor(self):
        self._espacios()
        s, c = self.s, self.s[self.i]
        if c == '"':
            return self._cadena()
        if c == "[":
            self.i += 1
            return self._lista("]")
        m = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?").match(s, self.i)
        if m:
            self.i = m.end()
            t = m.group(0)
            return float(t) if any(x in t for x in ".eE") else int(t)
        m = re.compile(r"[A-Za-z_]\w*").match(s, self.i)
        if not m:
            raise ErrorParche(f"Respuesta de OP.GG con un formato desconocido cerca de: {s[self.i:self.i + 40]!r}")
        nombre = m.group(0)
        self.i = m.end()
        if self.i < len(s) and s[self.i] == "(":
            self.i += 1
            valores = self._lista(")")
            campos = self.clases.get(nombre)
            return dict(zip(campos, valores)) if campos else valores
        return {"true": True, "false": False, "null": None, "None": None, "True": True, "False": False}.get(nombre, nombre)

    def _lista(self, cierre):
        valores = []
        self._espacios()
        if self.s[self.i] == cierre:
            self.i += 1
            return valores
        while True:
            valores.append(self._valor())
            self._espacios()
            c = self.s[self.i]
            self.i += 1
            if c == cierre:
                return valores
            if c != ",":
                raise ErrorParche("Respuesta de OP.GG con un formato desconocido.")

    def _cadena(self):
        s, i = self.s, self.i + 1
        partes = []
        escapes = {"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\", "/": "/"}
        while s[i] != '"':
            if s[i] == "\\":
                sig = s[i + 1]
                if sig == "u":
                    partes.append(chr(int(s[i + 2:i + 6], 16)))
                    i += 6
                    continue
                partes.append(escapes.get(sig, sig))
                i += 2
                continue
            partes.append(s[i])
            i += 1
        self.i = i + 1
        return "".join(partes)


def leer_opgg(texto):
    """{"top": [...], "jungle": [...], ...} a partir de la respuesta de lol_list_lane_meta_champions."""
    texto = (texto or "").strip()
    try:
        datos = json.loads(texto) if texto[:1] in "{[" else _LectorOpgg(texto).leer()
    except (ValueError, IndexError) as e:
        raise ErrorParche(f"No entendí la respuesta de OP.GG: {e}") from e
    posiciones = ((datos or {}).get("data") or {}).get("positions") or {}
    lineas = {}
    for linea in LINEAS:
        lista = []
        for c in posiciones.get(linea) or []:
            if not isinstance(c, dict) or not c.get("champion"):
                continue
            partidas, victorias = c.get("play") or 0, c.get("win")
            lista.append({
                "campeon": c["champion"],
                "tier": c.get("tier"),
                "puesto": c.get("rank"),
                "puesto_anterior": c.get("rank_prev_patch") or None,
                "victorias": round(victorias / partidas, 4) if victorias is not None and partidas else c.get("win_rate"),
                "eleccion": c.get("pick_rate"),
                "baneo": c.get("ban_rate"),
                "rol": c.get("role_rate"),
                "kda": c.get("kda"),
                "partidas": partidas,
                "debil": bool(c.get("is_rip")),
            })
        lineas[linea] = sorted(lista, key=lambda x: (x["puesto"] is None, x["puesto"] or 0))
    if not any(lineas.values()):
        raise ErrorParche("OP.GG no devolvió campeones.")
    return lineas


def _mcp(metodo, params, sesion, id_=None):
    cuerpo = {"jsonrpc": "2.0", "method": metodo, **({"id": id_} if id_ else {}), **({"params": params} if params else {})}
    cab = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", **sesion}
    h, texto = _pedir(MCP_OPGG, json.dumps(cuerpo).encode("utf-8"), cab, timeout=60)
    h = {k.lower(): v for k, v in h.items()}
    if h.get("mcp-session-id"):
        sesion["Mcp-Session-Id"] = h["mcp-session-id"]
    if not texto.strip():
        return None
    if "event-stream" in h.get("content-type", ""):
        mensajes = [json.loads(l[5:]) for l in texto.splitlines() if l.startswith("data:")]
        return mensajes[-1] if mensajes else None
    return json.loads(texto)


def meta_opgg():
    """Campeones por línea con su tier (1 = OP ... 5 = débil), % de victorias, elección y baneo."""
    sesion = {}
    _mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "LoLCoach", "version": "1.0"}}, sesion, 1)
    _mcp("notifications/initialized", None, sesion)
    campos = [f"data.positions.{l}[].{{champion,is_rip,play,win,win_rate,pick_rate,ban_rate,role_rate,kda,tier,rank,"
              f"rank_prev_patch}}" for l in LINEAS]
    r = _mcp("tools/call", {"name": "lol_list_lane_meta_champions",
                            "arguments": {"lang": "en_US", "position": "all", "desired_output_fields": campos,
                                          "client_app": CLIENTE}}, sesion, 2)
    if not r or "error" in r:
        raise ErrorParche(f"OP.GG respondió con un error: {(r or {}).get('error', {}).get('message', 'sin respuesta')}")
    resultado = r.get("result") or {}
    textos = [c.get("text", "") for c in resultado.get("content") or [] if c.get("type") == "text"]
    if resultado.get("isError"):
        raise ErrorParche(f"OP.GG respondió con un error: {' '.join(textos)[:200]}")
    return leer_opgg("\n".join(textos))


# ---------------------------------------------------------------------------
# datos/parche.json
# ---------------------------------------------------------------------------

def cargar(ruta=None):
    ruta = ruta or RUTA
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("No pude leer %s: %s", ruta.name, e)
        return None


def guardar(datos, ruta=None):
    ruta = ruta or RUTA
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")  # la app y la tarea pueden escribir a la vez
    temporal.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    temporal.replace(ruta)


def antiguedad_horas(datos):
    try:
        return (datetime.now() - datetime.fromisoformat(datos["actualizado"])).total_seconds() / 3600
    except (TypeError, KeyError, ValueError):
        return float("inf")


def actualizar(con_opgg=True, ruta=None):
    """Baja las notas y (si con_opgg) la lista de OP.GG, y lo guarda. Una fuente que falla conserva sus datos
    anteriores y deja el motivo en "errores". Devuelve los datos guardados."""
    anterior = cargar(ruta) or {}
    datos = {"notas": anterior.get("notas"), "meta": anterior.get("meta") if con_opgg else None, "errores": {}}
    ahora = datetime.now().isoformat(timespec="seconds")
    try:
        n = notas()
        datos["notas"] = {**n, "actualizado": ahora}
        cambios = sum(len(s["bloques"]) for s in n["secciones"] if s["id"] == "patch-champions")
        log.info("Notas del parche %s leídas: %s secciones, %s campeones con cambios", n["version"],
                 len(n["secciones"]), cambios)
    except ErrorParche as e:
        datos["errores"]["notas"] = str(e)
        log.warning("No pude actualizar las notas del parche: %s", e)
    except Exception as e:  # una página rara no debe dejar la pestaña sin nada
        datos["errores"]["notas"] = f"Error al leer las notas del parche: {e}"
        log.exception("Error al leer las notas del parche")
    if con_opgg:
        try:
            lineas = meta_opgg()
            datos["meta"] = {"fuente": "OP.GG", "lineas": lineas, "actualizado": ahora}
            log.info("OP.GG: campeones por línea leídos (%s)",
                     ", ".join(f"{l} {len(v)}" for l, v in lineas.items()))
        except ErrorParche as e:
            datos["errores"]["meta"] = str(e)
            log.warning("No pude actualizar los campeones fuertes de OP.GG: %s", e)
        except Exception as e:
            datos["errores"]["meta"] = f"Error al leer los datos de OP.GG: {e}"
            log.exception("Error al leer los datos de OP.GG")
    # "actualizado": la última vez que algo salió bien (si todo falla, se reintenta antes); "intento": la última vez.
    algo_bien = "notas" not in datos["errores"] or (con_opgg and "meta" not in datos["errores"])
    datos["actualizado"] = ahora if algo_bien else anterior.get("actualizado")
    datos["intento"] = ahora
    guardar(datos, ruta)
    return datos
