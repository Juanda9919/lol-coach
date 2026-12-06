"""Datos estáticos de Data Dragon: íconos de campeones, precio de objetos, clases de campeón,
qué objetos de la tienda le sirven a cada uno y qué hace cada habilidad de un campeón.

Se descargan una vez por parche y quedan en caché en datos/ddragon. Si no hay internet,
se usa la última versión guardada; si tampoco hay, la app funciona sin íconos ni precios.
"""

import json
import logging
import re
import threading
import urllib.request
from collections import Counter

from . import CARPETA_DATOS

BASE = "https://ddragon.leagueoflegends.com"
IDIOMA_NOMBRES = "es_MX"  # nombres de objetos en español para lo que se le pasa a la IA
log = logging.getLogger(__name__)

# Etiquetas de objetos de Data Dragon según el tipo de daño de quien los compra.
FISICO = {"Damage", "AttackSpeed", "CriticalStrike", "ArmorPenetration", "LifeSteal", "OnHit"}
MAGICO = {"SpellDamage", "MagicPenetration"}
MANA = {"Mana", "ManaRegen"}
NO_SUGERIR = {"Consumable", "Trinket", "Jungle", "Lane", "GoldPer", "Vision"}
NOMBRE_ETIQUETA = {
    "Damage": "daño", "SpellDamage": "poder", "Health": "vida", "Armor": "armadura",
    "SpellBlock": "resistencia mágica", "AttackSpeed": "velocidad de ataque", "CriticalStrike": "crítico",
    "AbilityHaste": "aceleración", "LifeSteal": "robo de vida", "ArmorPenetration": "penetración de armadura",
    "MagicPenetration": "penetración mágica", "Mana": "maná", "Boots": "botas",
}
BOTAS_BASICAS = 1001


def _clave(texto):
    return re.sub(r"[^a-z0-9]", "", (texto or "").lower())


def _texto_plano(html):
    """Texto de Data Dragon sin etiquetas: '<br>' a espacio, fuera '<...>' y los íconos '%i:OnHit%'."""
    texto = re.sub(r"<br\s*/?>", " ", html or "")
    texto = re.sub(r"<[^>]+>|%i:[^%]*%", "", texto)
    texto = re.sub(r"\(\s*\)", "", texto)  # lo que queda de '(%i:OnHit%)'
    return re.sub(r"\s+", " ", texto).strip()


def _frases(texto, cuantas=1, maximo=200):
    """Las primeras frases de un texto, sin pasar de maximo caracteres (si una sola ya pasa, se corta)."""
    partes = re.split(r"(?<=[.!?])\s+", texto)
    salida = ""
    for frase in partes[:cuantas]:
        if salida and len(salida) + 1 + len(frase) > maximo:
            break
        salida = f"{salida} {frase}".strip()
    if len(salida) > maximo:
        salida = salida[:maximo].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return salida


def _estadisticas(descripcion):
    """'<stats><attention>25</attention> de Daño de Ataque<br>...</stats>' -> ['+25 de daño de ataque', ...]."""
    m = re.search(r"<stats>(.*?)</stats>", descripcion or "", re.S)
    if not m:
        return []
    lineas = re.split(r"<br\s*/?>", m.group(1))
    textos = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t)).strip() for t in lineas]
    return [("+" + t if t[:1].isdigit() else t).lower() for t in textos if t]


class DataDragon:
    def __init__(self, carpeta=CARPETA_DATOS / "ddragon"):
        self._carpeta = carpeta
        self.version = None
        self._campeones = {}  # clave normalizada -> {"id", "etiquetas", "info"}
        self._precios = {}    # id de objeto -> oro total
        self._objetos = {}    # id de objeto -> {"nombre", "total", "etiquetas", "desde", "mapas", "sugerible"}
        self._por_numero = {}  # número de campeón (el "key" de Data Dragon) -> info del campeón
        self._hechizos = {}    # número de hechizo de invocador -> {"id": "SummonerFlash", "nombre": "Destello"}
        self._runas = {}       # número de runa o de rama -> {"icono": "perk-images/...png", "nombre"}
        self._kits = {}        # id de campeón -> sus habilidades (ver kit) o None si no se pudo descargar
        self._bloqueo_kits = threading.Lock()
        self.listo = threading.Event()

    # -- carga -------------------------------------------------------------

    def cargar_en_segundo_plano(self, al_terminar=None):
        threading.Thread(target=self._cargar, args=(al_terminar,), daemon=True, name="ddragon").start()

    def _cargar(self, al_terminar):
        try:
            version = None
            try:
                version = self._descargar("/api/versions.json")[0]
            except Exception as e:  # sin internet o Data Dragon caído
                log.warning("No pude consultar la versión de Data Dragon: %s", e)
                version = self._ultima_version_en_cache()
            if version:
                campeones = self._datos(version, "champion")
                objetos = self._datos(version, "item")
                if campeones and objetos:
                    # Sin los nombres en español se usan los de en_US: la app sigue funcionando.
                    self._indexar(campeones, objetos, self._datos(version, "item", IDIOMA_NOMBRES),
                                  self._datos(version, "champion", IDIOMA_NOMBRES))
                    # Hechizos y runas: solo para los íconos del detalle de una partida. Si faltan, no pasa nada.
                    self._indexar_hechizos_y_runas(self._datos(version, "summoner", IDIOMA_NOMBRES),
                                                   self._datos(version, "runesReforged", IDIOMA_NOMBRES))
                    self.version = version
        finally:
            self.listo.set()
            if al_terminar:
                al_terminar()

    def _descargar(self, ruta):
        req = urllib.request.Request(BASE + ruta, headers={"User-Agent": "lol-coach"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)

    def _datos(self, version, nombre, idioma="en_US", archivo=None):
        sufijo = nombre if idioma == "en_US" else f"{idioma}_{nombre}"
        archivo = self._carpeta / (archivo or f"{version}_{sufijo}.json")
        if archivo.exists():
            try:
                return json.loads(archivo.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        try:
            data = self._descargar(f"/cdn/{version}/data/{idioma}/{nombre}.json")
        except Exception as e:
            log.warning("No pude descargar %s de Data Dragon: %s", nombre, e)
            return None
        try:
            self._carpeta.mkdir(parents=True, exist_ok=True)
            temporal = archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(data), encoding="utf-8")
            temporal.replace(archivo)
        except OSError as e:
            log.warning("No pude guardar la caché de Data Dragon: %s", e)
        return data

    def _ultima_version_en_cache(self):
        versiones = []
        for f in self._carpeta.glob("*_champion.json"):
            v = f.name.removesuffix("_champion.json")
            try:
                versiones.append((tuple(int(x) for x in v.split(".")), v))
            except ValueError:
                continue
        return max(versiones)[1] if versiones else None

    def _indexar(self, campeones, objetos, objetos_es=None, campeones_es=None):
        # Se arma todo aparte y se asigna al final: otros hilos pueden estar consultando mientras tanto.
        campeones_, precios, objetos_, por_numero = {}, {}, {}, {}
        nombres_es = {c.get("id"): c.get("name") for c in (campeones_es or {}).get("data", {}).values()}
        for c in campeones.get("data", {}).values():
            info = {"id": c.get("id"), "nombre": c.get("name"), "nombre_es": nombres_es.get(c.get("id")) or c.get("name"),
                    "etiquetas": c.get("tags", []), "info": c.get("info", {}),
                    "alcance": (c.get("stats") or {}).get("attackrange")}
            campeones_[_clave(c.get("id"))] = info
            campeones_[_clave(c.get("name"))] = info
            campeones_.setdefault(_clave(info["nombre_es"]), info)  # "Bardo", "Maestro Yi"
            try:
                por_numero[int(c.get("key"))] = info  # el número que usa la API de Riot (maestría)
            except (TypeError, ValueError):
                pass
        nombres = (objetos_es or {}).get("data", {})
        for iid, o in objetos.get("data", {}).items():
            try:
                iid = int(iid)
                oro = o.get("gold", {})
                total = int(oro.get("total", 0))
                desde = [int(x) for x in o.get("from", [])]
            except (TypeError, ValueError):
                continue
            precios[iid] = total
            etiquetas = set(o.get("tags", []))
            traducido = nombres.get(str(iid), {})
            objetos_[iid] = {
                "nombre": traducido.get("name") or o.get("name", "?"),
                "estadisticas": _estadisticas(traducido.get("description") or o.get("description")),
                "total": total,
                "etiquetas": etiquetas,
                "desde": desde,
                "mapas": {m for m, si in (o.get("maps") or {}).items() if si},
                "final": int(o.get("depth") or 1) >= 3,  # objeto terminado (legendario)
                # Lo que se puede sugerir: de la tienda normal, sin consumibles ni objetos de un campeón. Los ids
                # de 6 cifras son copias para modos especiales (Arena, ARAM: Caos...), con otros precios y efectos.
                "sugerible": (iid < 100000 and oro.get("purchasable") is True and o.get("inStore") is not False
                              and total > 0
                              and not o.get("hideFromAll") and not o.get("requiredChampion")
                              and not o.get("requiredAlly") and not o.get("consumed")
                              and not o.get("specialRecipe") and not etiquetas & NO_SUGERIR),
            }
        self._campeones, self._precios, self._objetos, self._por_numero = campeones_, precios, objetos_, por_numero

    def _indexar_hechizos_y_runas(self, hechizos, runas):
        por_numero = {}
        for h in ((hechizos or {}).get("data") or {}).values():
            try:
                por_numero[int(h.get("key"))] = {"id": h.get("id"), "nombre": h.get("name")}
            except (TypeError, ValueError):
                continue
        runas_ = {}
        for rama in runas if isinstance(runas, list) else []:
            runas_[rama.get("id")] = {"icono": rama.get("icon"), "nombre": rama.get("name")}
            for fila in rama.get("slots") or []:
                for r in fila.get("runes") or []:
                    runas_[r.get("id")] = {"icono": r.get("icon"), "nombre": r.get("name")}
        self._hechizos, self._runas = por_numero, runas_

    def cargar(self):
        """Carga en este mismo hilo (para la versión de consola y las pruebas)."""
        self._cargar(None)

    # -- consultas ---------------------------------------------------------

    def id_campeon(self, nombre):
        """Id de Data Dragon (el del nombre del ícono) a partir del nombre interno o visible."""
        info = self._campeones.get(_clave(nombre))
        return info["id"] if info else None

    def etiquetas(self, nombre):
        info = self._campeones.get(_clave(nombre))
        return info["etiquetas"] if info else []

    def nombre_campeon(self, nombre):
        """Nombre visible ('Wukong') a partir del interno ('MonkeyKing')."""
        info = self._campeones.get(_clave(nombre))
        return info["nombre"] if info else None

    def nombre_es(self, nombre):
        """Nombre en español de Latinoamérica ('Bardo', 'Maestro Yi') a partir del interno o del inglés."""
        info = self._campeones.get(_clave(nombre))
        return info["nombre_es"] if info else None

    def campeon_por_numero(self, numero):
        """(nombre visible, id del ícono) a partir del número de campeón de la API de Riot."""
        try:
            info = self._por_numero.get(int(numero))
        except (TypeError, ValueError):
            return None
        return (info["nombre"], info["id"]) if info else None

    def tipo_dano(self, nombre):
        """'físico' o 'mágico' según los valores de ataque y magia del campeón; None si no se conoce."""
        info = self._campeones.get(_clave(nombre))
        if not info or not info["info"]:
            return None
        return "mágico" if info["info"].get("magic", 0) > info["info"].get("attack", 0) else "físico"

    def alcance(self, nombre):
        """Alcance de los ataques básicos (125 a 650; hasta 250, cuerpo a cuerpo), o None si no se conoce."""
        info = self._campeones.get(_clave(nombre))
        return info.get("alcance") if info else None

    def es_tanque(self, nombre):
        """Si su clase principal es tanque (aguanta más de lo que pega)."""
        etiquetas = self.etiquetas(nombre)
        return bool(etiquetas) and etiquetas[0] == "Tank"

    def hechizo(self, numero):
        """{"id": "SummonerFlash", "nombre": "Destello"} de un hechizo de invocador, o None."""
        try:
            return self._hechizos.get(int(numero))
        except (TypeError, ValueError):
            return None

    def runa(self, numero):
        """{"icono": "perk-images/...png", "nombre"} de una runa o de una rama de runas, o None."""
        try:
            return self._runas.get(int(numero))
        except (TypeError, ValueError):
            return None

    def kit(self, nombre):
        """Las habilidades de un campeón, de Data Dragon en español (lo mismo que se lee en el juego):
        {"nombre", "pasiva": (nombre, texto), "habilidades": [("Q", nombre, texto), ...], "contra": [consejos
        de Riot para jugar contra él]}, o None. Sin enfriamientos: la app no sigue los tiempos de nadie.
        La primera vez descarga el archivo del campeón (unos 20 KB) y lo deja en caché para todo el parche."""
        info = self._campeones.get(_clave(nombre))
        if not info or not self.version:
            return None
        cid = info["id"]
        if cid in self._kits:
            return self._kits[cid]
        with self._bloqueo_kits:  # dos hilos pidiendo el mismo campeón: una sola descarga
            if cid in self._kits:
                return self._kits[cid]
            datos = self._datos(self.version, f"champion/{cid}", IDIOMA_NOMBRES,
                                archivo=f"{self.version}_{IDIOMA_NOMBRES}_campeon_{cid}.json")
            self._kits[cid] = kit = self._leer_kit(cid, datos)
        return kit

    @staticmethod
    def _leer_kit(cid, datos):
        c = ((datos or {}).get("data") or {}).get(cid)
        if not c or len(c.get("spells") or []) != 4:
            return None
        pasiva = c.get("passive") or {}
        return {
            "nombre": c.get("name") or cid,
            "pasiva": (pasiva.get("name", "?"), _texto_plano(pasiva.get("description"))),
            "habilidades": [(letra, h.get("name", "?"), _texto_plano(h.get("description")))
                            for letra, h in zip("QWER", c["spells"])],
            "contra": [_texto_plano(t) for t in c.get("enemytips") or [] if t],
        }

    def precargar_kits(self, nombres):
        """Descarga en segundo plano las habilidades que todavía no estén, para no esperar al pedir un consejo."""
        faltan = [n for n in nombres if n and (self._campeones.get(_clave(n)) or {}).get("id") not in self._kits]
        if faltan:
            threading.Thread(target=lambda: [self.kit(n) for n in faltan], daemon=True, name="kits").start()

    def describir_kit(self, nombre, cuales="PQWER", frases_r=2):
        """El kit en texto corto para la IA: 'pasiva Ilusión de Camaleón: ...; Q Estallido Floral: ...'."""
        kit = self.kit(nombre)
        if not kit:
            return None
        partes = []
        if "P" in cuales:
            partes.append(f"pasiva {kit['pasiva'][0]}: {_frases(kit['pasiva'][1], 1, 170).rstrip('.')}")
        for letra, nombre_h, texto in kit["habilidades"]:
            if letra in cuales:
                # La definitiva, con dos frases: suele ser lo que más importa saber del rival.
                partes.append(f"{letra} {nombre_h}: {_frases(texto, frases_r if letra == 'R' else 1, 200).rstrip('.')}")
        return "; ".join(partes) + "."

    def habilidades(self, nombres):
        """[(letra, nombre)] de las habilidades de esos campeones ("P" para la pasiva), para corregir la letra que
        escribe la IA (prompts.corregir_habilidades). Las de dos formas ("Búmeran / Pedrada") van también por
        separado. Si falta alguno, lo descarga."""
        lista = []
        for n in nombres:
            kit = self.kit(n) if n else None
            if not kit:
                continue
            for letra, nombre in [("P", kit["pasiva"][0])] + [(l, h) for l, h, _ in kit["habilidades"]]:
                lista.append((letra, nombre))
                if " / " in nombre:
                    lista.extend((letra, parte.strip()) for parte in nombre.split(" / "))
        return lista

    def consejo_contra(self, nombre):
        """Los consejos de Riot para jugar contra ese campeón (de Data Dragon), hasta 200 caracteres, o None."""
        kit = self.kit(nombre)
        return _frases(" ".join(kit["contra"]), 2, 200) if kit and kit["contra"] else None

    def es_de_soporte(self, item_id):
        """Si es el objeto de soporte (el que da oro: Atlas Mundial y sus mejoras)."""
        try:
            o = self._objetos.get(int(item_id))
        except (TypeError, ValueError):
            return False
        return bool(o) and "GoldPer" in o["etiquetas"]

    def nombre_objeto(self, item_id):
        try:
            o = self._objetos.get(int(item_id))
        except (TypeError, ValueError):
            return None
        return o["nombre"] if o else None

    def precio(self, item_id):
        try:
            return self._precios.get(int(item_id))
        except (TypeError, ValueError):
            return None

    def tipo_objeto(self, item_id):
        """'terminado' (objeto legendario), 'botas' (botas mejoradas) o None (componentes, consumibles...).
        Para la lista de compras del reporte del final de la partida."""
        try:
            o = self._objetos.get(int(item_id))
        except (TypeError, ValueError):
            return None
        if not o or o["etiquetas"] & {"Consumable", "Trinket"}:
            return None
        if o["final"]:
            return "terminado"
        if "Boots" in o["etiquetas"] and o["desde"]:
            return "botas"
        return None

    def _objeto(self, item_id):
        try:
            return self._objetos.get(int(item_id))
        except (TypeError, ValueError):
            return None

    def etiquetas_objeto(self, item_id):
        """Las etiquetas de Data Dragon de un objeto ('Armor', 'SpellBlock', 'Boots'...)."""
        o = self._objeto(item_id)
        return set(o["etiquetas"]) if o else set()

    def es_botas_mejoradas(self, item_id):
        """Si son botas mejoradas (cualquiera menos las Botas básicas de 300)."""
        o = self._objeto(item_id)
        return bool(o) and "Boots" in o["etiquetas"] and int(item_id) != BOTAS_BASICAS

    def para_comprar(self, item_id, llevo, oro):
        """Qué comprar ya para avanzar hacia un objeto: (compras, le_falta).

        llevo: Counter de ids que tienes (cada componente cuenta una vez). le_falta: lo que cuesta terminarlo con
        lo que ya llevas. compras: [(id, costo)]; si te alcanza, el objeto entero. Si no, las partes que puedes
        pagar, de la más cara a la más barata (y si una parte no alcanza, una parte de esa parte).
        """
        o = self._objeto(item_id)
        if not o:
            return [], None
        item_id = int(item_id)
        pagado, _ = self._receta(item_id, Counter(llevo))
        le_falta = o["total"] - pagado
        if le_falta <= oro:
            return [(item_id, le_falta)], le_falta
        disponibles, compras, restante = Counter(llevo), [], oro

        def recorrer(i):
            nonlocal restante
            faltan = []
            for comp in self._objetos[i]["desde"]:
                if disponibles[comp] > 0:
                    disponibles[comp] -= 1
                elif comp in self._objetos:
                    faltan.append(comp)
            # Primero la parte más cara que se pueda pagar: el mayor avance con el oro que hay.
            costos = {c: self._objetos[c]["total"] - self._receta(c, Counter(disponibles))[0] for c in faltan}
            for comp in sorted(faltan, key=lambda c: -costos[c]):
                costo = self._objetos[comp]["total"] - self._receta(comp, Counter(disponibles))[0]
                if costo <= restante:
                    self._receta(comp, disponibles)  # gasta lo que ya llevas de esa parte
                    compras.append((comp, costo))
                    restante -= costo
                else:
                    recorrer(comp)

        recorrer(item_id)
        return compras, le_falta

    def compras(self, oro, mis_objetos, dano, clases, usa_mana=False, defensa=None, mapa=11, maximo=4):
        """Objetos de la tienda que el jugador puede pagar ya y que le sirven a su campeón.

        mis_objetos: ids de lo que lleva (sin el trinket). dano: 'físico' o 'mágico'. clases: etiquetas
        del campeón. defensa: 'Armor' o 'SpellBlock' si el daño enemigo es casi todo de un tipo.
        Devuelve [{"nombre", "costo", "termina", "hacia", "stats"}], en este orden de prioridad: lo que
        se completa con componentes que ya lleva, lo que avanza un objeto que ya empezó, una defensa contra
        el daño enemigo y lo que mejor le encaja.
        """
        objetos = self._objetos
        if not objetos or not dano:
            return []
        tanque = bool(clases) and list(clases)[0] == "Tank"  # la primera etiqueta es la clase principal
        clases = set(clases)
        ofensivas = FISICO if dano == "físico" else MAGICO
        contrarias = MAGICO if dano == "físico" else FISICO
        if tanque:
            # Un tanque (Leona, Malphite...) compra vida y resistencias, no daño: con el daño físico de sus
            # números a Leona le salían Fauces de Malmortius, Rompecascos o El Llamado del Verdugo.
            ofensivas, contrarias = set(), FISICO | MAGICO
        if dano == "físico" and "Marksman" not in clases:
            ofensivas = ofensivas - {"AttackSpeed", "CriticalStrike"}  # crítico y velocidad: de tiradores
        if dano == "físico" and not clases & {"Assassin", "Marksman"}:
            ofensivas = ofensivas - {"ArmorPenetration"}  # la letalidad: de asesinos
        utiles = ofensivas | {"AbilityHaste", "CooldownReduction"} | (MANA if usa_mana else set())
        de_cerca = bool(clases & {"Tank", "Fighter"})  # los que pelean de cerca compran vida y resistencias
        if de_cerca:
            utiles |= {"Health"} | ({defensa} if defensa else {"Armor", "SpellBlock"})

        def sirve(o):
            et = o["etiquetas"]
            return (o["sugerible"] and str(mapa) in o["mapas"] and not et & contrarias
                    and (usa_mana or not et & MANA) and bool(et & (utiles - MANA)))  # solo maná no basta

        llevo = Counter()
        for i in mis_objetos:
            try:
                i = int(i)
            except (TypeError, ValueError):
                continue
            if i in objetos:
                llevo[i] += 1
        botas_mejoradas = any(i != BOTAS_BASICAS and "Boots" in objetos[i]["etiquetas"] for i in llevo)
        lleno = sum(llevo.values()) >= 6

        # Componentes que faltan para terminar objetos que ya empezó (que llevan algo de lo que tiene).
        hacia = {}  # componente -> (nombre del objeto final, oro ya pagado en él)
        for fid, f in objetos.items():
            if not f["final"] or fid in llevo or "Boots" in f["etiquetas"] or not sirve(f):
                continue
            pagado, faltan = self._receta(fid, Counter(llevo))
            for comp in faltan if pagado else ():
                if comp not in hacia or pagado > hacia[comp][1]:
                    hacia[comp] = (f["nombre"], pagado)

        candidatos, vistos = [], set()
        for iid, o in objetos.items():
            et = o["etiquetas"]
            if iid in llevo or o["nombre"] in vistos:
                continue
            if "Boots" in et:
                # Ya tiene botas mejoradas, o son de nivel 3 (salen de unas de nivel 2 y no se compran así).
                if botas_mejoradas or any(d != BOTAS_BASICAS and "Boots" in objetos.get(d, {}).get("etiquetas", ())
                                          for d in o["desde"]):
                    continue
                if not (iid == BOTAS_BASICAS and o["sugerible"]) and not sirve(o):
                    continue
            elif not sirve(o):
                continue
            pagado, _ = self._receta(iid, Counter(llevo))
            costo = o["total"] - pagado
            if costo <= 0 or costo > oro or (lleno and not pagado):
                continue
            vistos.add(o["nombre"])
            destino = hacia.get(iid)
            candidatos.append({
                "nombre": o["nombre"], "costo": costo, "total": o["total"], "termina": pagado > 0,
                "hacia": destino[0] if destino else None,
                # Las estadísticas reales de la tienda; si no vinieran, el tipo de estadística.
                "stats": o["estadisticas"][:3] or [NOMBRE_ETIQUETA[t] for t in NOMBRE_ETIQUETA if t in et][:2],
                "defensivo": bool(de_cerca and defensa and defensa in et),
                # cuántas estadísticas útiles da (aceleración y reducción de enfriamiento son lo mismo)
                "ajuste": len({"AbilityHaste" if t == "CooldownReduction" else t for t in et & utiles}),
            })

        elegidos = sorted((c for c in candidatos if c["termina"]), key=lambda c: -c["total"])[:2]
        por_destino = {}
        for c in sorted((c for c in candidatos if c["hacia"] and c not in elegidos), key=lambda c: -c["costo"]):
            por_destino.setdefault(c["hacia"], c)  # el componente más caro que pueda pagar de cada objeto
        elegidos += list(por_destino.values())[:2]
        mejor = lambda c: (-c["ajuste"], -c["costo"])  # noqa: E731
        if defensa and not any(c["defensivo"] for c in elegidos):
            elegidos += sorted((c for c in candidatos if c["defensivo"] and c not in elegidos), key=mejor)[:1]
        elegidos += sorted((c for c in candidatos if c not in elegidos), key=mejor)
        return [{k: c[k] for k in ("nombre", "costo", "termina", "hacia", "stats")} for c in elegidos[:maximo]]

    def _receta(self, iid, disponibles):
        """(oro ya pagado, componentes que faltan) de un objeto, según lo que lleva el jugador.

        disponibles se va gastando: cada componente que lleva cuenta una sola vez.
        """
        pagado, faltan = 0, []
        for comp in self._objetos[iid]["desde"]:
            if disponibles[comp] > 0:
                disponibles[comp] -= 1
                pagado += self._objetos.get(comp, {}).get("total", 0)
            elif comp in self._objetos:
                faltan.append(comp)
                sub_pagado, sub_faltan = self._receta(comp, disponibles)
                pagado += sub_pagado
                faltan += sub_faltan
        return pagado, faltan
