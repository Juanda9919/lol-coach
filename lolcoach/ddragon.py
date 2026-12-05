"""Datos estáticos de Data Dragon: íconos de campeones, precio de objetos, clases de campeón y
qué objetos de la tienda le sirven a cada uno.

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

    def _datos(self, version, nombre, idioma="en_US"):
        sufijo = nombre if idioma == "en_US" else f"{idioma}_{nombre}"
        archivo = self._carpeta / f"{version}_{sufijo}.json"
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
                    "etiquetas": c.get("tags", []), "info": c.get("info", {})}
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
        clases = set(clases)
        ofensivas = FISICO if dano == "físico" else MAGICO
        contrarias = MAGICO if dano == "físico" else FISICO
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
