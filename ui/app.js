"use strict";
// LoL Coach - interfaz. Python manda eventos con window.lolcoach.recibir({tipo, datos})
// y la interfaz llama a Python con window.pywebview.api.<método>().
(() => {
  const DD = "https://ddragon.leagueoflegends.com";
  const POS = { TOP: "Top", JUNGLE: "Jungla", MIDDLE: "Mid", BOTTOM: "ADC", UTILITY: "Soporte" };

  const S = {
    iniciado: false,
    ajustes: null, modelos: [], modelosLocales: [], apiKey: { origen: null }, ddv: null, hayEjemplo: false,
    local: null, descargando: false,
    voces: [], probandoVoz: false,
    estado: "esperando", partida: null, consejos: [], coachPausado: null,
    win: null, winCargando: false, winError: null,
    seleccion: { activa: false }, seleccionFin: null, selMontada: false,  // la selección de campeones
    historial: [], tab: "partida", chatOcupado: false, tablaCS: false,
    partidaAbierta: null, detalles: {}, versionDetalles: 0,  // el detalle de las partidas del historial
    perfil: { perfil: null, error: null, activado: true, cliente: false, actualizando: false },
    campeonPerfil: null, verTodosCampeones: false,  // detalle de un campeón en Tu perfil
    parche: null, lineaParche: null, verTodaLinea: false, detalleParche: null,  // pestaña Parche
    firmas: {}, montado: false, puntero: null,
  };
  const streams = new Map();

  const $ = (sel) => document.querySelector(sel);
  const api = () => window.pywebview.api;
  const nf = new Intl.NumberFormat("es-ES");
  const nf1 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const num = (n) => (n == null ? "—" : nf.format(n));
  const mmss = (t) => { const s = Math.max(0, Math.round(t)); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
  const norm = (t) => (t || "").toLowerCase().normalize("NFD").replace(/[^a-z0-9]/g, "");

  // ---------------------------------------------------------------- DOM
  // Todo el texto que viene de Python o de la IA entra con textContent, nunca como HTML.
  function h(tag, props, ...hijos) {
    const e = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v == null || v === false) continue;
        if (k === "class") e.className = v;
        else if (k === "text") e.textContent = v;
        else if (k === "style") e.style.cssText = v;
        else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
        else e.setAttribute(k, v === true ? "" : v);
      }
    }
    for (const c of hijos.flat(Infinity)) {
      if (c == null || c === false) continue;
      e.append(c instanceof Node ? c : String(c));
    }
    return e;
  }
  const NS = "http://www.w3.org/2000/svg";
  function sv(tag, attrs = {}, texto) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (texto != null) e.textContent = texto;
    return e;
  }

  function renderSi(clave, datos, fn) {
    const firma = JSON.stringify(datos);
    if (S.firmas[clave] === firma) return;
    S.firmas[clave] = firma;
    fn();
  }

  function avatar(icono, nombre, tam = 32, muerto = false) {
    const cont = h("span", { class: "avatar" + (muerto ? " muerto" : ""), style: `width:${tam}px;height:${tam}px` });
    const iniciales = () => h("span", { class: "avatar-ini", text: (nombre || "?").slice(0, 2) });
    if (S.ddv && icono) {
      const img = h("img", { src: `${DD}/cdn/${S.ddv}/img/champion/${encodeURIComponent(icono)}.png`,
        alt: "", width: tam, height: tam, draggable: "false" });
      img.addEventListener("error", () => img.replaceWith(iniciales()));
      cont.append(img);
    } else {
      cont.append(iniciales());
    }
    return cont;
  }

  function objeto(o) {
    const titulo = o.cantidad > 1 ? `${o.nombre} ×${o.cantidad}` : o.nombre;
    const cont = h("span", { class: "objeto", title: titulo, "aria-label": titulo });
    const texto = () => h("span", { text: (o.nombre || "?").slice(0, 2) });
    if (S.ddv && o.id) {
      const img = h("img", { src: `${DD}/cdn/${S.ddv}/img/item/${o.id}.png`, alt: "", draggable: "false" });
      img.addEventListener("error", () => img.replaceWith(texto()));
      cont.append(img);
    } else {
      cont.append(texto());
    }
    if (o.cantidad > 1) cont.append(h("span", { class: "objeto-cant", text: o.cantidad }));
    return cont;
  }

  // Diferencia con flecha: la flecha lleva el color (bueno/malo) y el número va en texto normal.
  function delta(diff, sufijo, { formato = num, masEsMejor = true } = {}) {
    if (diff == null || Number.isNaN(diff)) return null;
    const igual = Math.abs(diff) < 1e-9;
    const mejor = (diff > 0) === masEsMejor;
    return h("span", { class: "delta" },
      igual ? null : h("span", { class: "flecha " + (mejor ? "bueno" : "malo"), "aria-hidden": "true", text: diff > 0 ? "▲" : "▼" }),
      h("span", { text: igual ? "igual" : (diff > 0 ? "+" : "−") + formato(Math.abs(diff)) }),
      sufijo ? h("span", { class: "texto-2", text: " " + sufijo }) : null);
  }

  function tile(etiqueta, valor, sub) {
    return h("div", { class: "tile" },
      h("div", { class: "tile-etiqueta", text: etiqueta }),
      h("div", { class: "tile-valor", text: valor }),
      sub ? h("div", { class: "tile-sub" }, sub) : null);
  }

  const cajaError = (texto) => h("div", { class: "caja-error", role: "alert" },
    h("span", { class: "icono-error", "aria-hidden": "true", text: "⚠" }), h("span", { text: texto }));
  const cargando = (texto) => h("div", { class: "cargando" }, h("span", { class: "giro", "aria-hidden": "true" }), h("span", { text: texto }));

  // ---------------------------------------------------------------- estado de la barra
  const resultadoTexto = (r) => (r === "Win" ? "Victoria" : r === "Lose" ? "Derrota" : "");

  function renderEstado() {
    const p = S.partida;
    let clase = "", texto = "Esperando partida";
    const modo = p && p.modo_nombre ? ` · ${p.modo_nombre}` : "";
    if (enSeleccion()) { clase = "seleccion"; texto = `Selección de campeones · ${S.seleccion.cola}`; }
    else if (S.estado === "en_partida" && p) { clase = "en-partida"; texto = `En partida${modo} · ${p.minuto}`; }
    else if (S.estado === "terminada" && p) { clase = "terminada"; texto = "Partida terminada" + (p.terminada ? ` · ${resultadoTexto(p.terminada)}` : ""); }
    else if (S.estado === "demo" && p) { clase = "demo"; texto = `Partida de prueba${modo} · ${p.minuto}`; }
    else if (p) texto = "Esperando la siguiente partida";
    $("#estado").className = "estado " + clase;
    $("#estado-texto").textContent = texto;
  }

  // ---------------------------------------------------------------- pestaña Partida
  function renderPartida() {
    const panel = $("#tab-partida");
    const p = S.partida;
    // El atajo del chat sobre el rival de línea no tiene sentido en ARAM (no hay rival directo).
    const aram = enSeleccion() ? S.seleccion.modo === "aram" : p && p.aram;
    $("#chip-rival").textContent = aram ? "¿A quién apunto en las peleas?" : "¿Cómo juego contra mi rival?";
    // Durante la selección de campeones, su vista (aunque haya datos de la partida anterior).
    if (enSeleccion()) {
      if (!S.selMontada) {
        S.selMontada = true;
        S.montado = false;
        for (const k of Object.keys(S.firmas)) if (k === "vacio" || k.startsWith("sel-")) delete S.firmas[k];
        panel.replaceChildren(montarSeleccion());
      }
      pintarSeleccion();
      return;
    }
    if (S.selMontada) {
      S.selMontada = false;
      delete S.firmas.vacio;
    }
    if (!p) {
      S.montado = false;
      renderSi("vacio", [S.hayEjemplo], () => panel.replaceChildren(vistaVacia()));
      return;
    }
    if (!S.montado) {
      S.montado = true;
      S.firmas = { win: S.firmas.win, historial: S.firmas.historial };
      panel.replaceChildren(montarPartida());
    }
    // En ARAM no hay meta de CS que seguir: el gráfico se oculta (y vuelve en la siguiente partida de la Grieta).
    $("#p-grafico").hidden = !!p.aram;
    const anchoGrafico = $("#p-grafico-cuerpo").clientWidth;
    renderSi("banner", [S.estado, p.terminada, S.coachPausado], () => pintarBanner($("#p-banner")));
    renderSi("yo", [p.yo, p.minuto, p.rival && p.rival.valor, S.ddv, S.ajustes.meta_cs, p.aram, p.modo_nombre,
      p.aram ? promedioValor(p.enemigos) : null], () => pintarYo($("#p-yo")));
    renderSi("build", [p.build, S.ddv], () => pintarBuild($("#p-build"), p.build, false));
    renderSi("duelo", [p.yo, p.rival, S.ddv, p.aram, p.aram ? [p.aliados, p.enemigos] : null], () => pintarDuelo($("#p-duelo")));
    renderSi("objetivos", [p.equipos, p.aram], () => pintarObjetivos($("#p-objetivos")));
    if (anchoGrafico > 0) {
      renderSi("grafico", [p.cs_serie, S.ajustes.meta_cs, S.tablaCS, anchoGrafico], () => pintarGrafico($("#p-grafico-cuerpo")));
    }
    renderSi("aliados", [p.aliados, S.ddv], () => pintarEquipo($("#p-aliados"), p.aliados, "Tu equipo", "aliado"));
    renderSi("enemigos", [p.enemigos, S.ddv], () => pintarEquipo($("#p-enemigos"), p.enemigos, "Equipo enemigo", "enemigo"));
    renderSi("ajuste-objetos", [S.firmas.aliados, S.firmas.enemigos, $("#tab-partida").clientWidth], ajustarObjetos);
    renderSi("eventos", [p.eventos, p.aram], () => pintarEventos($("#p-eventos")));
  }

  const promedioValor = (lista) => (lista.length ? Math.round(lista.reduce((s, j) => s + j.valor, 0) / lista.length) : 0);

  // Los objetos de las tablas de equipos: en una fila si caben; si no, en dos filas; y si ni así caben, las
  // dos tablas una debajo de la otra (a todo el ancho). Se mide de verdad porque depende del ancho de la
  // ventana y de lo largo que sea cada KDA.
  function ajustarObjetos() {
    const tarjetas = [$("#p-aliados"), $("#p-enemigos")].filter(Boolean);
    const grid = $(".partida-grid");
    if (!tarjetas.length || !grid) return;
    const desborda = () => tarjetas.some((c) => {
      const tabla = c.querySelector("table");
      if (!tabla) return false;
      const cs = getComputedStyle(c);
      return tabla.offsetWidth > c.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) + 1;
    });
    grid.classList.remove("equipos-apilados");
    for (const c of tarjetas) c.classList.remove("objetos-2filas");
    if (!desborda()) return;
    for (const c of tarjetas) c.classList.add("objetos-2filas");
    if (!desborda()) return;
    for (const c of tarjetas) c.classList.remove("objetos-2filas");
    grid.classList.add("equipos-apilados");
  }

  function vistaVacia() {
    return h("div", { class: "vacio" },
      h("h2", { text: "Esperando una partida" }),
      h("p", { text: "Abre League of Legends y entra a una partida (una de práctica sirve). La app se conecta sola en cuanto termina la pantalla de carga y te muestra aquí tus estadísticas." }),
      h("p", { text: "Mientras tanto puedes chatear con el coach o probar la app con una partida guardada." }),
      h("div", { class: "acciones" },
        S.hayEjemplo ? h("button", { class: "boton primario", onclick: cargarEjemplo, text: "Ver la partida de ejemplo" }) : null,
        h("button", { class: "boton", onclick: cargarArchivo, text: "Cargar un allgamedata.json…" })));
  }

  function montarPartida() {
    const grafico = h("div", { class: "tarjeta span-2", id: "p-grafico" },
      h("div", { class: "grafico-cabecera" },
        h("h3", { class: "tarjeta-titulo", text: "Tu CS durante la partida" }),
        h("div", { class: "leyenda", id: "p-leyenda" }),
        h("button", { class: "boton-texto", id: "btn-tabla-cs", onclick: () => { S.tablaCS = !S.tablaCS; renderPartida(); }, text: "Ver como tabla" })),
      h("div", { id: "p-grafico-cuerpo" }));
    const grid = h("div", { class: "partida-grid" },
      h("div", { id: "p-banner", class: "span-2" }),
      h("div", { id: "p-yo", class: "tarjeta span-2" }),
      h("div", { id: "p-build", class: "tarjeta span-2", hidden: true }),
      h("div", { id: "p-duelo", class: "tarjeta" }),
      h("div", { id: "p-objetivos", class: "tarjeta" }),
      grafico,
      h("div", { id: "p-aliados", class: "tarjeta" }),
      h("div", { id: "p-enemigos", class: "tarjeta" }),
      h("div", { id: "p-eventos", class: "tarjeta span-2" }));
    new ResizeObserver(() => requestAnimationFrame(renderPartida)).observe(grafico);
    return grid;
  }

  function pintarBanner(cont) {
    const p = S.partida;
    let banner = null;
    if (S.estado === "demo") {
      banner = h("div", { class: "banner" },
        h("span", { class: "punto aliado" }),
        h("span", { text: "Partida de prueba: un instante fijo cargado desde un archivo. El coach automático no corre en este modo; el chat y las win conditions sí." }),
        h("button", { class: "boton", onclick: salirDemo, text: "Salir del modo de prueba" }));
    } else if (S.estado === "terminada") {
      banner = h("div", { class: "banner" }, h("span", { text: "La partida terminó" + (p.terminada ? `: ${resultadoTexto(p.terminada)}` : "") + ". Ya quedó guardada en el historial; pregúntale al coach qué mejorar." }));
    } else if (S.estado === "esperando") {
      banner = h("div", { class: "banner" }, h("span", { text: "Estos son los datos del final de tu última partida. Esperando la siguiente…" }));
    }
    if (S.coachPausado && S.estado === "en_partida") {
      banner = h("div", { class: "banner error" },
        h("span", { class: "icono-error", "aria-hidden": "true", text: "⚠" }),
        h("span", { text: S.coachPausado }),
        h("button", { class: "boton", onclick: reanudarCoach, text: "Reintentar" }));
    }
    cont.replaceChildren(...(banner ? [banner] : []));
    cont.hidden = !banner;
  }

  function pintarYo(cont) {
    const p = S.partida, yo = p.yo;
    if (!yo) {
      cont.replaceChildren(h("p", { class: "texto-2", text: "No encontré tu campeón en los datos de la partida (¿estás en modo espectador?)." }));
      return;
    }
    const meta = S.ajustes.meta_cs;
    const pct = yo.vida_max ? Math.max(0, Math.min(100, (100 * yo.vida) / yo.vida_max)) : 0;
    const nivelVida = pct > 50 ? "bueno" : pct > 25 ? "aviso" : "critico";
    const heroe = h("div", { class: "heroe" },
      avatar(yo.icono, yo.campeon, 64, yo.muerto),
      h("div", null,
        h("div", { class: "heroe-nombre", text: yo.campeon }),
        h("div", { class: "texto-2", text: [POS[yo.posicion] || p.modo_nombre, `Nivel ${yo.nivel}`, yo.runa].filter(Boolean).join(" · ") }),
        yo.muerto
          ? h("div", { class: "etiqueta-muerto" }, h("span", { class: "punto enemigo" }), `Muerto · reapareces en ${yo.respawn} s`)
          : h("div", { class: "vida" },
              h("div", { class: "vida-pista", role: "meter", "aria-valuemin": 0, "aria-valuemax": yo.vida_max, "aria-valuenow": yo.vida, "aria-label": "Vida" },
                h("div", { class: "vida-relleno " + nivelVida, style: `width:${pct}%` })),
              h("span", { class: "vida-texto", text: `Vida ${num(yo.vida)} / ${num(yo.vida_max)}` }))));

    if (p.aram) {
      // ARAM: sin CS ni visión (no cuentan en un solo carril) y sin rival directo: el valor se compara con el
      // promedio de los enemigos, y lo que pasa en la pelea va en la tarjeta «La pelea».
      const tilesAram = h("div", { class: "tiles tiles-4" },
        tile("Tiempo de juego", p.minuto),
        tile("KDA", `${yo.k}/${yo.d}/${yo.a}`, yo.kp != null ? `${yo.kp} % de participación` : null),
        tile("Oro disponible", num(yo.oro), "lo gastas al morir"),
        tile("Valor de objetos", num(yo.valor), p.enemigos.length ? delta(yo.valor - promedioValor(p.enemigos), "vs el promedio enemigo") : null));
      cont.replaceChildren(heroe, tilesAram);
      return;
    }
    const csSub = yo.cs_min == null ? "meta desde el minuto 1"
      : h("span", null, `${nf1.format(yo.cs_min)}/min · `, delta(yo.cs_min - meta, `vs meta ${nf1.format(meta)}`, { formato: (v) => nf1.format(v) }));
    const tiles = h("div", { class: "tiles" },
      tile("Tiempo de juego", p.minuto),
      tile("KDA", `${yo.k}/${yo.d}/${yo.a}`, yo.kp != null ? `${yo.kp} % de participación` : null),
      tile("CS", num(yo.cs), csSub),
      tile("Oro disponible", num(yo.oro), "para la próxima compra"),
      tile("Valor de objetos", num(yo.valor), p.rival ? delta(yo.valor - p.rival.valor, "vs tu rival") : null),
      tile("Visión", num(yo.vision), p.rival ? delta(yo.vision - p.rival.vision, "vs tu rival") : null));
    cont.replaceChildren(heroe, tiles);
  }

  function pintarDuelo(cont) {
    if (S.partida.aram) {
      pintarPelea(cont);
      return;
    }
    const { yo, rival } = S.partida;
    const titulo = h("h3", { class: "tarjeta-titulo", text: "Tu línea" });
    if (!yo || !rival) {
      cont.replaceChildren(titulo, h("p", { class: "texto-2", text: "Sin rival directo: este modo de juego no asigna posiciones." }));
      return;
    }
    const filas = [
      ["Nivel", yo.nivel, rival.nivel, true],
      ["Kills", yo.k, rival.k, true],
      ["Muertes", yo.d, rival.d, false],
      ["CS", yo.cs, rival.cs, true],
      ["Valor de objetos", yo.valor, rival.valor, true],
      ["Visión", yo.vision, rival.vision, true],
    ];
    const cabecera = h("div", { class: "duelo-cabecera" },
      h("div", { class: "duelo-lado" }, avatar(yo.icono, yo.campeon, 40, yo.muerto),
        h("div", null, h("div", { class: "fuerte", text: yo.campeon }), h("div", { class: "texto-2 chico", text: "Tú" }))),
      h("span", { class: "texto-2", text: "vs" }),
      h("div", { class: "duelo-lado derecha" },
        h("div", null, h("div", { class: "fuerte", text: rival.campeon }), h("div", { class: "texto-2 chico", text: rival.muerto ? `Muerto (${rival.respawn} s)` : "Rival directo" })),
        avatar(rival.icono, rival.campeon, 40, rival.muerto)));
    const tabla = h("table", { class: "tabla duelo" },
      h("thead", null, h("tr", null, h("th", { text: "" }), h("th", { class: "num", text: "Tú" }), h("th", { class: "num", text: "Rival" }), h("th", { class: "num", text: "Diferencia" }))),
      h("tbody", null, filas.map(([et, a, b, masEsMejor]) => h("tr", null,
        h("th", { scope: "row", text: et }),
        h("td", { class: "num", text: num(a) }),
        h("td", { class: "num", text: num(b) }),
        h("td", { class: "num" }, delta(a - b, null, { masEsMejor }))))));
    cont.replaceChildren(titulo, cabecera, tabla);
  }

  // ARAM: en vez de «Tu línea» (no hay rival directo), lo que decide una pelea de 5 contra 5. Todo sale del
  // marcador que el juego muestra con Tab: quién está muerto y cuánto le falta, y qué enemigo está mejor equipado.
  function veredictoNumeros(dif) {
    if (dif >= 2) return [`Tu equipo tiene ${dif} jugadores más: buen momento para pelear o empujar la torre.`, "bueno"];
    if (dif === 1) return ["Tu equipo tiene uno más: ventaja si pelean juntos.", "bueno"];
    if (dif === 0) return ["Están parejos en número.", null];
    if (dif === -1) return ["Tu equipo tiene uno menos: mejor no forzar la pelea.", "malo"];
    return [`Tu equipo tiene ${-dif} menos: retrocede y espera a que reaparezcan.`, "malo"];
  }

  function pintarPelea(cont) {
    const { aliados, enemigos } = S.partida;
    const vivos = (lista) => lista.filter((j) => !j.muerto).length;
    const va = vivos(aliados), ve = vivos(enemigos);
    const [veredicto, tono] = veredictoNumeros(va - ve);
    const lado = (lista, n, nombre, clase, derecha) => h("div", { class: "pelea-lado" + (derecha ? " derecha" : "") },
      h("div", { class: "texto-2 chico" }, h("span", { class: "punto " + clase }), " ", nombre),
      h("div", null, h("span", { class: "pelea-numero", text: n }), h("span", { class: "texto-2", text: ` de ${lista.length} vivos` })));
    const muertos = (lista, titulo) => {
      const m = lista.filter((j) => j.muerto).sort((a, b) => a.respawn - b.respawn);
      return m.length ? h("div", { class: "pelea-muertos" },
        h("span", { class: "texto-2 chico", text: titulo }),
        h("ul", { class: "pelea-lista" }, m.map((j) => h("li", null, avatar(j.icono, j.campeon, 24, true),
          h("span", { text: j.es_yo ? "Tú" : j.campeon }), h("span", { class: "texto-2", text: `${j.respawn} s` }))))) : null;
    };
    const fuerte = enemigos.length ? enemigos.reduce((a, b) => (b.valor > a.valor ? b : a)) : null;
    cont.replaceChildren(...[  // sin los huecos (null) de las listas vacías
      h("h3", { class: "tarjeta-titulo", text: "La pelea" }),
      h("div", { class: "pelea-vivos" }, lado(aliados, va, "Tu equipo", "aliado", false),
        h("span", { class: "texto-2", text: "vs" }), lado(enemigos, ve, "Enemigos", "enemigo", true)),
      h("p", { class: "pelea-veredicto" },
        tono ? h("span", { class: "flecha " + tono, "aria-hidden": "true", text: tono === "bueno" ? "▲" : "▼" }) : null,
        h("span", { text: veredicto })),
      muertos(enemigos, "Enemigos muertos"),
      muertos(aliados, "Tu equipo, muertos"),
      fuerte ? h("div", { class: "pelea-fuerte" },
        avatar(fuerte.icono, fuerte.campeon, 36, fuerte.muerto),
        h("div", null,
          h("div", { class: "texto-2 chico", text: "El enemigo mejor equipado" }),
          h("div", null, h("span", { class: "fuerte", text: fuerte.campeon }),
            h("span", { class: "texto-2", text: ` · ${fuerte.k}/${fuerte.d}/${fuerte.a} · ${num(fuerte.valor)} de oro en objetos` })))) : null,
    ].filter(Boolean));
  }

  function pintarObjetivos(cont) {
    const eq = S.partida.equipos;
    const aram = S.partida.aram;  // en ARAM no hay Barón, Heraldo, larvas ni dragones
    const conAtakhan = eq.aliado.atakhan + eq.enemigo.atakhan > 0;
    const columnas = [["kills", "Kills"], ["torres", "Torres"], ["inhibidores", "Inhib."]];
    if (!aram) columnas.push(["barones", "Barón"], ["heraldos", "Heraldo"], ["larvas", "Larvas"]);
    if (conAtakhan && !aram) columnas.push(["atakhan", "Atakhan"]);
    const fila = (lado, nombre) => [
      h("tr", null, h("th", { scope: "row" }, h("span", { class: "punto " + lado }), " ", nombre),
        columnas.map(([k]) => h("td", { class: "num", text: num(eq[lado][k]) }))),
      aram ? null : h("tr", null, h("td", { class: "dragones", colspan: columnas.length + 1 },
        "Dragones: ", eq[lado].dragones.length ? eq[lado].dragones.map((d) => h("span", { class: "chip-dragon", text: d })) : "ninguno")),
    ];
    const tabla = h("table", { class: "tabla objetivos-tabla" },
      h("thead", null, h("tr", null, h("th", { text: "" }), columnas.map(([, t]) => h("th", { class: "num", text: t })))),
      h("tbody", null, fila("aliado", "Tu equipo"), fila("enemigo", "Enemigos")));
    cont.replaceChildren(
      h("h3", { class: "tarjeta-titulo", text: aram ? "Marcador" : "Objetivos y marcador" }),
      tabla,
      h("div", { class: "comparadas" },
        barraComparada("Kills", eq.aliado.kills, eq.enemigo.kills),
        barraComparada("Valor de objetos", eq.aliado.valor, eq.enemigo.valor)));
  }

  function barraComparada(etiqueta, a, b) {
    return h("div", null,
      h("div", { class: "comparada-fila" },
        h("span", null, h("span", { class: "punto aliado" }), h("span", { class: "fuerte", text: num(a) }), h("span", { class: "texto-2 chico", text: "tu equipo" })),
        h("span", { class: "texto-2", text: etiqueta }),
        h("span", null, h("span", { class: "texto-2 chico", text: "enemigos" }), h("span", { class: "fuerte", text: num(b) }), h("span", { class: "punto enemigo" }))),
      h("div", { class: "seg", role: "img", "aria-label": `${etiqueta}: tu equipo ${num(a)}, enemigos ${num(b)}` },
        a > 0 ? h("span", { class: "seg-parte aliado", style: `flex-grow:${a}` }) : null,
        b > 0 ? h("span", { class: "seg-parte enemigo", style: `flex-grow:${b}` }) : null,
        a + b === 0 ? h("span", { class: "seg-parte", style: "flex-grow:1;background:var(--superficie-3)" }) : null));
  }

  function pintarEquipo(cont, lista, titulo, lado) {
    const total = lista.reduce((s, j) => s + j.valor, 0);
    cont.replaceChildren(
      h("h3", { class: "tarjeta-titulo" }, h("span", { class: "punto " + lado }), titulo,
        h("span", { class: "extra", text: `Valor total ${num(total)}` })),
      h("table", { class: "tabla marcador" },
        h("thead", null, h("tr", null, ["Campeón", "Nv", "KDA", "CS", "Valor", "Objetos"].map((t, i) => h("th", { class: i > 0 && i < 5 ? "num" : null, text: t })))),
        h("tbody", null, lista.map((j) => h("tr", { class: j.es_yo ? "yo" : null },
          h("td", null, h("div", { class: "campeon" }, avatar(j.icono, j.campeon, 28, j.muerto),
            h("div", { class: "campeon-nombre" },
              h("div", { text: j.campeon + (j.es_yo ? " (tú)" : "") }),
              h("div", { class: "chico " + (j.muerto ? "muerto-txt" : "texto-2"), text: j.muerto ? `Muerto · ${j.respawn} s` : POS[j.posicion] || "" })))),
          h("td", { class: "num", text: j.nivel }),
          h("td", { class: "num", text: `${j.k}/${j.d}/${j.a}` }),
          h("td", { class: "num", text: num(j.cs) }),
          h("td", { class: "num", text: num(j.valor) }),
          h("td", null, h("div", { class: "objetos" }, j.objetos.map(objeto))))))));
  }

  function pintarEventos(cont) {
    const ev = S.partida.eventos;
    cont.replaceChildren(
      h("h3", { class: "tarjeta-titulo", text: "Últimos eventos" }),
      ev.length
        ? h("ul", { class: "eventos" }, ev.map((e) => h("li", null,
            h("span", { class: "t", text: e.t }),
            h("span", { class: "punto " + (e.lado || "neutral") }),
            h("span", { class: "txt", title: e.texto, text: e.texto }))))
        : h("p", { class: "texto-2", text: S.partida.aram ? "Todavía no hay kills ni torres." : "Todavía no hay kills ni objetivos." }));
  }

  // ---------------------------------------------------------------- gráfico de CS
  function pasoBonito(x) {
    const e = Math.pow(10, Math.floor(Math.log10(x || 1)));
    const f = x / e;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * e;
  }
  const metaEn = (t, meta) => Math.max(0, ((t - 90) / 60) * meta); // los súbditos llegan a la línea hacia el 1:30

  function pintarGrafico(cont) {
    const serie = S.partida.cs_serie || [];
    const meta = S.ajustes.meta_cs;
    $("#btn-tabla-cs").textContent = S.tablaCS ? "Ver como gráfico" : "Ver como tabla";
    $("#p-leyenda").replaceChildren(
      h("span", null, h("span", { class: "clave-cs" }), "Tu CS"),
      h("span", null, h("span", { class: "clave-meta" }), `Meta (${nf1.format(meta)} por minuto)`));
    const grafAnterior = cont.querySelector("svg.grafico");
    const conFoco = grafAnterior && document.activeElement === grafAnterior;
    const idxAnterior = grafAnterior ? Number(grafAnterior.dataset.idx) : -1;
    cont.replaceChildren();
    ocultarTooltip();
    if (!serie.length) {
      cont.append(h("p", { class: "texto-2", text: "Sin datos de CS todavía." }));
      return;
    }
    if (S.tablaCS) {
      cont.append(tablaCS(serie, meta));
      return;
    }

    const W = Math.max(360, Math.floor(cont.clientWidth)), H = 236;
    const M = { t: 14, r: 78, b: 30, l: 44 };
    const pw = W - M.l - M.r, ph = H - M.t - M.b;
    const ultimo = serie[serie.length - 1];
    const tMax = Math.max(300, ultimo.t);
    const tope = Math.max(10, ...serie.map((q) => q.cs), metaEn(tMax, meta));
    const paso = pasoBonito(tope / 4);
    const yMax = Math.ceil(tope / paso) * paso;
    const X = (t) => M.l + (t / tMax) * pw;
    const Y = (v) => M.t + ph - (v / yMax) * ph;

    const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "grafico", role: "img", tabindex: "0",
      "aria-label": `Tu CS a lo largo de la partida: ${ultimo.cs} al minuto ${mmss(ultimo.t)}, con una meta de ${Math.round(metaEn(ultimo.t, meta))} para ese minuto. Usa las flechas para recorrer los puntos.` });
    for (let v = 0; v <= yMax + 1e-9; v += paso) {
      svg.append(sv("line", { x1: M.l, x2: M.l + pw, y1: Y(v), y2: Y(v), class: v === 0 ? "eje" : "rejilla" }));
      svg.append(sv("text", { x: M.l - 8, y: Y(v) + 4, "text-anchor": "end", class: "tick" }, nf.format(v)));
    }
    const pasoMin = [1, 2, 5, 10, 15].find((s) => tMax / 60 / s <= 8) || 20;
    for (let m = 0; m * 60 <= tMax; m += pasoMin) {
      svg.append(sv("text", { x: X(m * 60), y: H - 8, "text-anchor": "middle", class: "tick" }, String(m)));
    }
    svg.append(sv("text", { x: M.l + pw + 12, y: H - 8, class: "tick" }, "min"));

    if (tMax > 90) svg.append(sv("line", { x1: X(90), y1: Y(0), x2: X(tMax), y2: Y(metaEn(tMax, meta)), class: "linea-meta" }));
    const pts = serie.map((q) => [X(q.t), Y(q.cs)]);
    if (pts.length > 1) {
      const d = pts.map((pt, i) => `${i ? "L" : "M"}${pt[0].toFixed(1)} ${pt[1].toFixed(1)}`).join(" ");
      svg.append(sv("path", { d: `${d} L${pts[pts.length - 1][0].toFixed(1)} ${Y(0)} L${pts[0][0].toFixed(1)} ${Y(0)} Z`, class: "area-cs" }));
      svg.append(sv("path", { d, class: "linea-cs" }));
    }
    const [ux, uy] = pts[pts.length - 1];
    svg.append(sv("circle", { cx: ux, cy: uy, r: 4, class: "punto-cs" }));
    svg.append(sv("text", { x: ux + 10, y: uy + 4, class: "etiqueta-fin" }, `${ultimo.cs} CS`));
    if (tMax > 90) {
      const ym = Y(metaEn(tMax, meta));
      if (Math.abs(X(tMax) - ux) > 70 || Math.abs(ym - uy) > 16) {
        svg.append(sv("text", { x: X(tMax) + 10, y: ym + 4, class: "etiqueta-meta" }, `Meta ${Math.round(metaEn(tMax, meta))}`));
      }
    }

    // Capa de interacción: cruz vertical que se ajusta al punto más cercano + tooltip.
    const cruz = sv("g", { visibility: "hidden" });
    const linea = sv("line", { y1: M.t, y2: M.t + ph, class: "cruz-linea" });
    const pMeta = sv("circle", { r: 3.5, class: "punto-meta" });
    const pCs = sv("circle", { r: 4, class: "punto-cs" });
    cruz.append(linea, pMeta, pCs);
    svg.append(cruz);
    const capa = sv("rect", { x: M.l, y: M.t - 8, width: pw, height: ph + 16, fill: "transparent" });
    svg.append(capa);

    const mostrar = (i) => {
      svg.dataset.idx = i;
      const q = serie[i], x = X(q.t), mv = metaEn(q.t, meta);
      for (const [k, v] of [["x1", x], ["x2", x]]) linea.setAttribute(k, v);
      pCs.setAttribute("cx", x); pCs.setAttribute("cy", Y(q.cs));
      pMeta.setAttribute("cx", x); pMeta.setAttribute("cy", Y(mv));
      pMeta.setAttribute("visibility", q.t > 90 ? "visible" : "hidden");
      cruz.setAttribute("visibility", "visible");
      const r = svg.getBoundingClientRect();
      tooltip(`Minuto ${mmss(q.t)}`, [
        ["", num(q.cs), "Tu CS"],
        ["meta", q.t > 90 ? num(Math.round(mv)) : "—", "Meta"],
      ], r.left + (x / W) * r.width, r.top + (Y(q.cs) / H) * r.height);
    };
    const ocultar = () => { cruz.setAttribute("visibility", "hidden"); svg.dataset.idx = -1; ocultarTooltip(); };
    const masCercano = (clientX) => {
      const r = svg.getBoundingClientRect();
      const t = (((clientX - r.left) * (W / r.width) - M.l) / pw) * tMax;
      let mejor = 0;
      serie.forEach((q, i) => { if (Math.abs(q.t - t) < Math.abs(serie[mejor].t - t)) mejor = i; });
      return mejor;
    };
    capa.addEventListener("pointermove", (ev) => mostrar(masCercano(ev.clientX)));
    capa.addEventListener("pointerleave", ocultar);
    svg.addEventListener("focus", () => mostrar(Number(svg.dataset.idx) >= 0 ? Number(svg.dataset.idx) : serie.length - 1));
    svg.addEventListener("blur", ocultar);
    svg.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
      ev.preventDefault();
      const actual = Number(svg.dataset.idx);
      const base = actual >= 0 ? actual : serie.length - 1;
      mostrar(Math.max(0, Math.min(serie.length - 1, base + (ev.key === "ArrowRight" ? 1 : -1))));
    });
    cont.append(svg);
    if (serie.length < 3) cont.append(h("p", { class: "nota-grafico", text: "El gráfico se va completando a medida que avanza la partida." }));

    // El gráfico se repinta con cada lectura: conserva la cruz si el puntero o el foco estaban en él.
    if (conFoco) {
      svg.dataset.idx = Math.min(idxAnterior, serie.length - 1);
      svg.focus({ preventScroll: true });
    } else if (S.puntero) {
      const r = capa.getBoundingClientRect();
      const [px, py] = S.puntero;
      if (px >= r.left && px <= r.right && py >= r.top && py <= r.bottom) mostrar(masCercano(px));
    }
  }

  function tablaCS(serie, meta) {
    const filas = [];
    const fin = serie[serie.length - 1].t;
    for (let m = 1; m * 60 <= fin; m++) {
      let q = null;
      for (const p of serie) if (p.t <= m * 60) q = p;
      if (q) filas.push([mmss(m * 60), q.cs, m * 60]);
    }
    if (!filas.length || fin % 60) filas.push([mmss(fin), serie[serie.length - 1].cs, fin]);
    return h("div", { class: "tabla-cs" }, h("table", { class: "tabla" },
      h("thead", null, h("tr", null, ["Minuto", "Tu CS", "Meta", "Diferencia"].map((t, i) => h("th", { class: i ? "num" : null, text: t })))),
      h("tbody", null, filas.reverse().map(([m, cs, t]) => {
        const mv = Math.round(metaEn(t, meta));
        return h("tr", null, h("td", { text: m }), h("td", { class: "num", text: num(cs) }), h("td", { class: "num", text: num(mv) }),
          h("td", { class: "num" }, delta(cs - mv)));
      }))));
  }

  function tooltip(titulo, filas, x, y) {
    const t = $("#tooltip");
    t.replaceChildren(h("div", { class: "tt-titulo", text: titulo }),
      ...filas.map(([clave, valor, etiqueta]) => h("div", { class: "tt-fila" },
        h("span", { class: "tt-clave " + clave }), h("span", { class: "tt-valor", text: valor }), h("span", { class: "tt-etiqueta", text: etiqueta }))));
    t.hidden = false;
    const r = t.getBoundingClientRect();
    let left = x + 14, top = y - r.height - 10;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top < 8) top = y + 14;
    t.style.left = `${left}px`;
    t.style.top = `${top}px`;
  }
  const ocultarTooltip = () => { $("#tooltip").hidden = true; };

  // ---------------------------------------------------------------- selección de campeones (pestaña Partida)
  // Mientras eliges campeón: tus números con él, tu rival de línea probable (solo el campeón), consejos de la IA
  // para ese enfrentamiento y las win conditions, para leerlos con calma antes de que cargue la partida.
  const enSeleccion = () => !!(S.seleccion && S.seleccion.activa) && S.estado !== "en_partida" && S.estado !== "demo";
  const nombreLinea = (pos) => POS[pos] || "";
  const textoClases = (c) => (c.clases || []).map((x) => x[0].toUpperCase() + x.slice(1)).join(" · ");
  const textoAlcance = (c) => (c.alcance == null ? "" : `${c.distancia ? "a distancia" : "cuerpo a cuerpo"} (alcance ${c.alcance})`);
  const unir = (lista) => lista.filter(Boolean).join(" · ");
  const poner = (cont, ...hijos) => cont.replaceChildren(...hijos.filter(Boolean));  // replaceChildren(null) escribe "null"

  function montarSeleccion() {
    return h("div", { class: "partida-grid sel" },
      h("div", { id: "sel-cab", class: "span-2" }),
      h("div", { id: "sel-yo", class: "tarjeta" }),
      h("div", { id: "sel-rival", class: "tarjeta" }),
      h("div", { id: "sel-build", class: "tarjeta span-2", hidden: true }),
      h("div", { id: "sel-consejo", class: "tarjeta span-2" }),
      h("div", { id: "sel-win", class: "tarjeta span-2" }),
      h("div", { id: "sel-aliados", class: "tarjeta" }),
      h("div", { id: "sel-enemigos", class: "tarjeta" }),
      h("p", { class: "sel-nota span-2", text: "De la selección solo se leen campeones, posiciones y baneos: nunca nombres ni "
        + "Riot IDs, y no se guarda nada. La línea de cada rival es una estimación con la lista de OP.GG del parche "
        + "(el cliente no la dice)." }));
  }

  function pintarSeleccion() {
    const s = S.seleccion;
    const grieta = s.modo === "grieta";
    renderSi("sel-cab", [s.cola, s.fase], () => pintarCabSeleccion($("#sel-cab")));
    actualizarReloj();
    // Sin líneas (ARAM y otros modos) no hay rival de línea: tu campeón ocupa todo el ancho.
    $("#sel-yo").classList.toggle("span-2", !grieta);
    $("#sel-rival").hidden = !grieta;
    renderSi("sel-yo", [s.yo, s.numeros, s.modo, S.ddv], () => pintarSelYo($("#sel-yo")));
    if (grieta) {
      renderSi("sel-rival", [s.rival, s.yo, s.ciega, s.por_elegir, s.frecuentes, s.enemigos, S.ddv], () => pintarSelRival($("#sel-rival")));
    }
    renderSi("sel-build", [s.build, S.ddv], () => pintarBuild($("#sel-build"), s.build, true));
    $("#sel-consejo").hidden = !grieta;
    if (grieta) {
      renderSi("sel-consejo", [s.consejo, s.consejo_cargando, s.consejo_error, s.puede_consejo, s.yo && s.yo.fijado,
        !!s.rival, s.ciega, s.por_elegir, S.ddv], () => pintarSelConsejo($("#sel-consejo")));
    }
    renderSi("sel-aliados", [s.aliados, s.baneos.aliados, s.modo, S.ddv],
      () => pintarSelEquipo($("#sel-aliados"), "Tu equipo", s.aliados, s.baneos.aliados, "aliado"));
    renderSi("sel-enemigos", [s.enemigos, s.por_elegir, s.ciega, s.baneos.enemigos, s.modo, S.ddv],
      () => pintarSelEquipo($("#sel-enemigos"), "Equipo enemigo", s.enemigos, s.baneos.enemigos, "enemigo"));
    $("#sel-win").hidden = s.modo === "otro";
    if (s.modo !== "otro") {
      renderSi("sel-win", [s.win, s.win_cargando, s.win_error, s.puede_win, s.ciega, S.ddv], () => pintarSelWin($("#sel-win")));
    }
  }

  function pintarCabSeleccion(cont) {
    const s = S.seleccion;
    cont.replaceChildren(h("div", { class: "sel-cab" },
      h("div", { class: "sel-cab-texto" },
        h("h2", { text: "Selección de campeones" }),
        h("p", { class: "texto-2", text: `${s.cola} · Léelo con calma antes de que cargue la partida: las win conditions pasan solas a la partida.` })),
      h("div", { class: "sel-reloj" },
        h("span", { class: "sel-fase", text: s.fase || "" }),
        h("span", { class: "sel-segundos", id: "sel-segundos" }))));
  }

  // El reloj del turno: el cliente da los segundos que quedan y aquí se descuentan entre lectura y lectura.
  function actualizarReloj() {
    const el = document.getElementById("sel-segundos");
    if (el) el.textContent = S.seleccionFin == null ? "" : mmss(Math.max(0, (S.seleccionFin - Date.now()) / 1000));
  }

  function estadoCampeon(c) {
    if (c.fijado) return h("span", { class: "chip-estado fijado", text: "Fijado" });
    return h("span", { class: "chip-estado", text: "Sin fijar" });
  }

  function pintarSelYo(cont) {
    const s = S.seleccion, yo = s.yo, n = s.numeros;
    const titulo = h("h3", { class: "tarjeta-titulo" }, "Tu campeón", yo ? h("span", { class: "extra" }, estadoCampeon(yo)) : null);
    if (!yo) {
      cont.replaceChildren(titulo, h("p", { class: "vacio-simple", text: "Todavía no elegiste campeón. Cuando lo hagas, aquí verás tus números con él." }));
      return;
    }
    const linea = yo.posicion ? nombreLinea(yo.posicion) + (yo.posicion_estimada ? " (estimada)" : "") : "";
    const cab = h("div", { class: "sel-campeon" },
      avatar(yo.id, yo.nombre, 56),
      h("div", { class: "sel-campeon-texto" },
        h("div", { class: "sel-nombre", text: yo.nombre }),
        h("div", { class: "sel-sub", text: unir([linea, (yo.hechizos || []).map((x) => x.nombre).join(" y ")]) }),
        h("div", { class: "sel-sub", text: unir([textoClases(yo), textoAlcance(yo)]) })));
    const tiles = [];
    if (n && n.perfil) {
      tiles.push(n.partidas
        ? tile("Tus partidas con él", `${n.partidas} de ${n.de}`, `${n.victorias} ${n.victorias === 1 ? "ganada" : "ganadas"} (${Math.round((100 * n.victorias) / n.partidas)} %)`)
        : tile("Tus partidas con él", "Ninguna", `en tus últimas ${n.de}`));
      if (n.partidas) tiles.push(tile("Tu KDA con él", nf1.format(n.kda), n.medias ? n.medias.map((x) => nf1.format(x)).join(" / ") + " por partida" : ""));
    }
    if (n && n.maestria) tiles.push(tile("Maestría", `Nivel ${n.maestria.nivel}`, `${num(n.maestria.puntos)} puntos`));
    if (n && n.meta) {
      tiles.push(h("div", { class: "tile" },
        h("div", { class: "tile-etiqueta", text: `En el parche (${n.meta.linea})` }),
        h("div", { class: "tile-valor" }, h("span", { class: `tier tier-${n.meta.tier} tier-grande`, text: TIERS[n.meta.tier] || n.meta.tier })),
        h("div", { class: "tile-sub", text: `${pct(n.meta.victorias)} de victorias · OP.GG` })));
    }
    const pie = n && !n.perfil
      ? h("p", { class: "sel-ayuda", text: "Tus partidas con este campeón salen de tu perfil: actívalo en Ajustes → Perfil y reportes." })
      : null;
    poner(cont, titulo, cab, tiles.length ? h("div", { class: "tiles sel-tiles" }, ...tiles) : null, pie);
  }

  function pintarSelRival(cont) {
    const s = S.seleccion, r = s.rival, yo = s.yo;
    const certeza = r ? (r.prob >= 0.75 ? "muy probable" : r.prob >= 0.5 ? "probable" : "posible") : null;
    const titulo = h("h3", { class: "tarjeta-titulo" }, "Tu rival de línea",
      r ? h("span", { class: "extra" }, h("span", { class: "chip-estado", title: `${Math.round(r.prob * 100)} % según la estimación`, text: certeza })) : null);
    const vacio = (texto) => cont.replaceChildren(titulo, h("p", { class: "vacio-simple", text: texto }));
    if (!r) {
      if (s.ciega && s.frecuentes && s.frecuentes.length) {
        return poner(cont, titulo,
          h("p", { class: "sel-ayuda-arriba", text: `En esta cola los rivales no se ven hasta la pantalla de carga. Los más elegidos en ${nombreLinea(yo.posicion)} este parche, según OP.GG:` }),
          h("ul", { class: "sel-equipo" }, ...s.frecuentes.map((c) => h("li", { class: "sel-fila" },
            avatar(c.id, c.nombre, 32),
            h("span", { class: "sel-fila-nombre", text: c.nombre }),
            h("span", { class: "sel-pos" }, h("span", { class: `tier tier-${c.tier}`, text: TIERS[c.tier] || c.tier }),
              c.eleccion != null ? ` elegido en el ${pct(c.eleccion)} de las partidas` : "")))));
      }
      if (s.ciega) return vacio("En esta cola los rivales no se ven hasta la pantalla de carga: los consejos son para tu campeón en tu línea.");
      if (!yo || !yo.posicion) return vacio("Elige tu campeón y te digo contra quién juegas.");
      if (s.por_elegir) return vacio(`Tu rival todavía no eligió (faltan ${s.por_elegir} ${s.por_elegir === 1 ? "rival" : "rivales"}).`);
      return vacio(`No veo a nadie que suela jugar ${nombreLinea(yo.posicion)} en el equipo rival.`);
    }
    const cab = h("div", { class: "sel-campeon" },
      avatar(r.id, r.nombre, 56),
      h("div", { class: "sel-campeon-texto" },
        h("div", { class: "sel-nombre", text: r.nombre }),
        h("div", { class: "sel-sub", text: unir([nombreLinea(r.posicion) || null, textoClases(r)]) }),
        h("div", { class: "sel-sub", text: textoAlcance(r) })));
    const datos = [];
    if (yo && yo.alcance != null && r.alcance != null) {
      const dif = r.alcance - yo.alcance;
      datos.push(h("li", { text: dif > 50 ? `Pega desde más lejos que tú (${dif} más de alcance).`
        : dif < -50 ? `Tú pegas desde más lejos (${-dif} más de alcance).` : "Tienen un alcance parecido." }));
    }
    if (r.meta) {
      datos.push(h("li", null, h("span", { class: `tier tier-${r.meta.tier}`, text: TIERS[r.meta.tier] || r.meta.tier }),
        ` en ${r.meta.linea} este parche, con ${pct(r.meta.victorias)} de victorias (OP.GG).`));
    }
    // Quién más importa en tu zona del mapa: el jungla rival y, abajo, la otra mitad de la pareja rival.
    const zona = { BOTTOM: [["UTILITY", "Su soporte"]], UTILITY: [["BOTTOM", "Su tirador"]] }[yo.posicion] || [];
    if (yo.posicion !== "JUNGLE") zona.push(["JUNGLE", "Su jungla"]);
    const cerca = zona.map(([pos, rotulo]) => [rotulo, s.enemigos.find((e) => e.posicion === pos && e.id !== r.id)]).filter(([, e]) => e);
    if (cerca.length) {
      datos.push(h("li", { text: cerca.map(([rotulo, e]) => `${rotulo}: ${e.nombre}`).join(" · ") + " (estimado)." }));
    }
    poner(cont, titulo, cab, datos.length ? h("ul", { class: "sel-datos" }, ...datos) : null,
      h("p", { class: "sel-ayuda", text: "Estimado con las partidas por línea de la lista de OP.GG: el cliente no dice qué línea juega cada rival." }));
  }

  function pintarSelConsejo(cont) {
    const s = S.seleccion, c = s.consejo, yo = s.yo;
    const subtitulo = c
      ? `${c.rival ? `${c.campeon} contra ${c.rival}` : `${c.campeon} en ${c.linea}`} · por ${c.autor}`
      : "Consejos de la IA para el enfrentamiento, antes de que empiece la partida.";
    const boton = h("button", { class: "boton" + (c ? "" : " primario"), disabled: !s.puede_consejo || s.consejo_cargando,
      onclick: generarConsejoSel, text: s.consejo_cargando ? "Pensando…" : c ? "Actualizar" : "Generar" });
    const cab = h("div", { class: "sel-bloque-cab" },
      h("div", null, h("h3", { text: "Cómo jugar tu línea" }), h("p", { class: "texto-2 chico", text: subtitulo })), boton);
    const cuerpo = [];
    if (s.consejo_error && !s.consejo_cargando) cuerpo.push(cajaError(s.consejo_error));
    if (c) {
      const bloque = (titulo, contenido, clase) => h("div", { class: "sel-bloque" + (clase ? " " + clase : "") }, h("h4", { text: titulo }), contenido);
      const lista = (items) => h("ul", null, items.map((t) => h("li", { text: t })));
      cuerpo.push(h("div", { class: s.consejo_cargando ? "recargando" : "" },
        h("p", { class: "sel-resumen", text: c.resumen }),
        h("div", { class: "sel-cols" },
          bloque("Niveles 1 a 3", h("p", { text: c.primeros_niveles })),
          bloque(c.rival ? `Cómo ganarle a ${c.rival}` : "Cómo ganar tu línea", lista(c.como_ganarle)),
          bloque("Cuidado con", lista(c.cuidado_con), "peligro"))));
    } else if (s.consejo_cargando) {
      cuerpo.push(cargando(esLocal() ? "Preparando los consejos con la IA local… unos segundos." : "Preparando los consejos…"));
    } else if (!s.consejo_error) {
      let texto = "Elige tu campeón y te digo cómo jugar tu línea.";
      if (s.puede_consejo && !(yo && yo.fijado)) texto = "Los pido solos cuando fijes tu campeón (o pulsa Generar).";
      else if (s.puede_consejo && !s.rival && s.por_elegir) texto = "Los pido solos en cuanto se sepa quién es tu rival (o pulsa Generar).";
      else if (s.puede_consejo) texto = "Pulsa Generar para pedirlos.";
      cuerpo.push(h("p", { class: "vacio-simple", text: texto }));
    }
    cont.replaceChildren(cab, ...cuerpo);
  }

  function pintarSelEquipo(cont, titulo, lista, baneos, lado) {
    const s = S.seleccion;
    const enemigo = lado === "enemigo";
    const filas = lista.map((c) => {
      if (!c.nombre) {
        return h("li", { class: "sel-fila" + (c.yo ? " yo" : "") },
          h("span", { class: "avatar avatar-vacio", style: "width:32px;height:32px" }),
          h("span", { class: "pendiente", text: c.yo ? "Tú: todavía sin campeón" : "Eligiendo…" }),
          h("span", { class: "sel-pos", text: nombreLinea(c.posicion) }));
      }
      let pos = nombreLinea(c.posicion);
      if (pos && enemigo && c.prob != null && c.prob < 0.9) pos += ` · ${Math.round(c.prob * 100)} %`;
      else if (pos && c.posicion_estimada) pos += " (estimada)";
      return h("li", { class: "sel-fila" + (c.yo ? " yo" : "") + (c.fijado ? "" : " sin-fijar") },
        avatar(c.id, c.nombre, 32),
        h("span", { class: "sel-fila-nombre" }, h("span", { text: c.nombre }),
          c.yo ? h("span", { class: "texto-2", text: " (tú)" }) : null,
          !c.fijado ? h("span", { class: "texto-2", text: " · sin fijar" }) : null),
        h("span", { class: "sel-pos", text: s.modo === "grieta" ? pos : "" }));
    });
    if (enemigo && !s.ciega) {
      for (let i = 0; i < s.por_elegir; i++) {
        filas.push(h("li", { class: "sel-fila" }, h("span", { class: "avatar avatar-vacio", style: "width:32px;height:32px" }),
          h("span", { class: "pendiente", text: "Todavía no eligió" })));
      }
    }
    const cuerpo = enemigo && s.ciega && !lista.length
      ? h("p", { class: "vacio-simple", text: "En esta cola el equipo rival no se ve hasta la pantalla de carga." })
      : h("ul", { class: "sel-equipo" }, ...filas);
    const extra = enemigo && s.modo === "grieta" && lista.length ? h("span", { class: "extra texto-2", text: "líneas estimadas" }) : null;
    poner(cont,
      h("h3", { class: "tarjeta-titulo" }, h("span", { class: "punto " + lado }), titulo, extra),
      cuerpo,
      baneos.length ? h("div", { class: "sel-baneos" }, h("span", { text: "Baneos" }),
        ...baneos.map((b) => h("span", { title: b.nombre }, avatar(b.id, b.nombre, 24)))) : null);
  }

  function pintarSelWin(cont) {
    const s = S.seleccion, w = s.win;
    const cab = h("div", { class: "sel-bloque-cab" },
      h("div", null, h("h3", { text: "Win conditions" }),
        h("p", { class: "texto-2 chico", text: w ? `Por ${w.autor}. Cuando empiece la partida siguen en la pestaña Win conditions.`
          : "Cómo gana cada equipo según su composición, y qué te toca hacer a ti." })),
      h("div", { class: "sel-acciones" },
        w ? h("button", { class: "boton-texto", onclick: () => cambiarTab("win"), text: "Ver completas" }) : null,
        h("button", { class: "boton" + (w ? "" : " primario"), disabled: !s.puede_win || s.win_cargando, onclick: generarWin,
          text: s.win_cargando ? "Analizando…" : w ? "Actualizar" : "Generar" })));
    const cuerpo = [];
    if (s.win_error && !s.win_cargando) cuerpo.push(cajaError(s.win_error));
    if (w) {
      cuerpo.push(h("div", { class: s.win_cargando ? "recargando" : "" },
        h("p", { class: "sel-resumen", text: w.resumen }),
        h("div", { class: "sel-cols sel-cols-2" },
          h("div", { class: "sel-bloque" }, h("h4", { text: "Tu plan" }), h("p", { text: w.tu_plan })),
          h("div", { class: "sel-bloque peligro" }, h("h4", { text: "Amenazas para ti" }),
            h("ul", null, w.amenazas.map((a) => h("li", null, h("span", { class: "fuerte", text: a.campeon + ": " }), a.por_que)))))));
    } else if (s.win_cargando) {
      cuerpo.push(cargando(esLocal() ? "Analizando las composiciones con la IA local… puede tardar hasta un minuto." : "Analizando las composiciones…"));
    } else if (!s.win_error) {
      cuerpo.push(h("p", { class: "vacio-simple", text: s.ciega
        ? "En esta cola los rivales no se ven todavía: las win conditions se generan al empezar la partida."
        : s.puede_win ? "Pulsa Generar para analizar las composiciones." : "Se pueden generar cuando estén los 10 campeones a la vista." }));
    }
    cont.replaceChildren(cab, ...cuerpo);
  }

  async function generarConsejoSel() {
    S.seleccion = { ...S.seleccion, consejo_cargando: true, consejo_error: null };
    renderPartida();
    const r = await api().generar_consejo_seleccion();
    if (!r.ok) {
      S.seleccion = { ...S.seleccion, consejo_cargando: false, consejo_error: r.error };
      renderPartida();
    }
  }

  // ---------------------------------------------------------------- tu build (OP.GG)
  // El orden de objetos más jugado en OP.GG para tu campeón en tu línea, ajustado al equipo enemigo. En la partida
  // marca lo que ya tienes, el siguiente objeto y qué puedes comprar ya con tu oro.
  function iconoObjeto(id, nombre, tam) {
    const cont = h("span", { class: "icono-objeto", style: `width:${tam}px;height:${tam}px`, title: nombre || null });
    if (S.ddv && id) {
      const img = h("img", { src: `${DD}/cdn/${S.ddv}/img/item/${id}.png`, alt: "", draggable: "false" });
      img.addEventListener("error", () => img.remove());
      cont.append(img);
    }
    return cont;
  }

  function pintarBuild(cont, b, enSel) {
    cont.hidden = !b;
    if (!b) return;
    const titulo = (extra) => h("h3", { class: "tarjeta-titulo" }, "Tu build",
      extra ? h("span", { class: "extra texto-2 chico", text: extra }) : null);
    if (b.estado === "cargando") return poner(cont, titulo(), cargando("Buscando la build más jugada en OP.GG…"));
    if (b.estado === "apagado") {
      return poner(cont, titulo(), h("p", { class: "vacio-simple", text: "La build sale de OP.GG, que está apagado en Ajustes → Parche." }));
    }
    if (b.estado === "error") return poner(cont, titulo(), cajaError(`No pude traer la build de OP.GG: ${b.texto}`));
    const sig = enSel ? null : b.siguiente;
    const fuente = `Lo más jugado en OP.GG · ${b.campeon}${b.aram ? " en ARAM" : b.linea ? ` en ${b.linea}` : ""}`;
    const inicial = b.inicial.length && (enSel || b.empezando)
      ? h("div", { class: "build-inicial" + (!enSel && b.empezando ? " ahora" : "") },
        h("span", { class: "build-etiqueta", text: enSel ? "Para empezar" : "Compra para empezar" }),
        b.inicial.map((o) => h("span", { class: "build-chip" + (o.hecho ? " hecho" : "") },
          iconoObjeto(o.id, o.nombre, 22), o.cantidad > 1 ? `${o.nombre} ×${o.cantidad}` : o.nombre)))
      : null;
    const pasos = h("ol", { class: "build-pasos", "aria-label": "Orden de compra" }, b.pasos.map((p, k) => {
      const estado = p.hecho ? "ya lo tienes" : k === sig ? "el siguiente" : "";
      return h("li", { class: "build-paso" + (p.hecho && !enSel ? " hecho" : "") + (k === sig ? " siguiente" : ""),
        title: [p.nombre, p.costo ? `${num(p.costo)} de oro` : null, estado || null].filter(Boolean).join(" · ") },
        h("span", { class: "build-num", "aria-hidden": "true", text: p.hecho && !enSel ? "✓" : k + 1 }),
        h("span", { class: "build-icono" }, iconoObjeto(p.id, p.nombre, 40)),
        h("span", { class: "build-nombre", text: p.nombre }),
        h("span", { class: "build-sub", text: k === sig ? "Siguiente" : p.con ? `Hiciste ${p.con}`
          : p.tipo === "botas" ? "Botas" : p.costo ? `${num(p.costo)} de oro` : "" }),
        p.alternativas.length
          ? h("span", { class: "build-alt", title: `O también: ${p.alternativas.map((a) => a.nombre).join(" o ")}` },
            h("span", { text: "o también" }), p.alternativas.map((a) => iconoObjeto(a.id, a.nombre, 22)))
          : null,
        estado ? h("span", { class: "solo-lector", text: `, ${estado}` }) : null);
    }));
    let ahora = null;
    if (!enSel && !b.empezando) {
      if (sig == null) {
        ahora = h("p", { class: "build-ahora completa", text: "✓ Completaste tu build." });
      } else {
        const s = b.pasos[sig];
        const falta = Math.max(0, (b.le_falta || 0) - b.oro);
        const avance = b.le_falta ? Math.min(100, (100 * b.oro) / b.le_falta) : 0;
        ahora = h("div", { class: "build-ahora" },
          h("div", { class: "build-ahora-cab" },
            h("span", null, "Siguiente: ", h("span", { class: "fuerte", text: s.nombre })),
            h("span", { class: "texto-2", text: b.ahora_completo ? `ya te alcanza (${num(b.le_falta)} de oro)`
              : `te faltan ${num(falta)} de oro · ${s.costo && b.le_falta < s.costo ? "con tus partes cuesta" : "cuesta"} ${num(b.le_falta)}` })),
          h("div", { class: "build-medidor", role: "meter", "aria-label": `Oro para ${s.nombre}`, "aria-valuemin": 0,
            "aria-valuemax": b.le_falta || 0, "aria-valuenow": Math.min(b.oro, b.le_falta || 0) },
          h("span", { class: "build-medidor-relleno" + (b.ahora_completo ? " listo" : ""), style: `width:${avance}%` })),
          b.ahora.length && !b.ahora_completo
            ? h("div", { class: "build-ya" }, h("span", { class: "texto-2", text: "Con tu oro ya puedes comprar" }),
              b.ahora.map((o) => h("span", { class: "build-chip" }, iconoObjeto(o.id, o.nombre, 22), `${o.nombre} · ${num(o.costo)}`)),
              h("span", { class: "texto-2", text: `(partes de ${s.nombre})` }))
            : !b.ahora.length && b.oro < (b.le_falta || 0)
              ? h("p", { class: "texto-2 chico", text: "Todavía no te alcanza para ninguna de sus partes." }) : null);
      }
    }
    const notas = [];
    if (b.cambio_linea) notas.push(`Casi nadie juega ${b.campeon} en ${b.linea_tuya}: es su build de ${b.linea}.`);
    if (b.pocas) notas.push("OP.GG tiene pocas partidas de esta build: tómala como una orientación.");
    poner(cont, titulo(fuente), inicial, pasos, ahora,
      b.cambios.length ? h("div", { class: "build-cambios" }, h("span", { class: "build-etiqueta", text: "Ajustada a este equipo" }),
        h("ul", null, b.cambios.map((x) => h("li", { text: x })))) : null,
      notas.length ? h("p", { class: "build-nota texto-2", text: notas.join(" ") }) : null);
  }

  // ---------------------------------------------------------------- pestaña Win conditions
  // Durante la selección de campeones muestra las de la selección; después, las de la partida.
  function fuenteWin() {
    if (enSeleccion()) {
      const s = S.seleccion;
      return { w: s.win, cargando: s.win_cargando, error: s.win_error, puede: s.puede_win, seleccion: true, ciega: s.ciega,
        enemigos: s.enemigos.map((e) => [e.nombre, e.id]) };
    }
    return { w: S.win, cargando: S.winCargando, error: S.winError, puede: !!S.partida, seleccion: false,
      enemigos: S.partida ? S.partida.enemigos.map((e) => [e.campeon, e.icono]) : [] };
  }

  function renderWin() {
    const f = fuenteWin();
    renderSi("win", [f, S.ddv], () => pintarWin($("#tab-win"), f));
  }

  function pintarWin(panel, f) {
    const w = f.w;
    const cuando = w && (w.origen === "seleccion" ? "en la selección de campeones" : `al minuto ${w.minuto}`);
    const cabecera = h("div", { class: "seccion-cabecera" },
      h("div", null,
        h("h2", { text: "Win conditions" }),
        h("p", { class: "texto-2", text: w ? `Análisis de las composiciones hecho por ${w.autor || "Claude"} ${cuando}.` : "Cómo gana cada equipo según su composición, y qué te toca hacer a ti." })),
      h("button", { class: "boton primario", disabled: !f.puede || f.cargando, onclick: generarWin,
        text: f.cargando ? "Analizando…" : w ? "Actualizar" : "Generar" }));
    const cuerpo = [];
    if (!f.puede && !w && !f.cargando) {
      cuerpo.push(h("p", { class: "vacio-simple", text: !f.seleccion ? "Necesitas una partida (en vivo o de prueba) para analizar las composiciones."
        : f.ciega ? "Estás en la selección de campeones y en esta cola los rivales no se ven todavía: las win conditions se generan al empezar la partida."
          : "Estás en la selección de campeones: se pueden generar cuando estén los 10 campeones a la vista." }));
    } else if (f.error && !f.cargando) cuerpo.push(cajaError(f.error));
    if (f.cargando && !w) cuerpo.push(cargando(esLocal()
      ? "Analizando las composiciones con la IA local… puede tardar hasta un minuto, sobre todo la primera vez."
      : "Analizando las composiciones… tarda unos segundos."));
    if (w) cuerpo.push(contenidoWin(w, f.enemigos, f.cargando));
    else if (f.puede && !f.cargando && !f.error) cuerpo.push(h("p", { class: "vacio-simple", text: f.seleccion ? "Pulsa Generar para analizar las composiciones de la selección." : "Pulsa Generar para analizar las composiciones de esta partida." }));
    panel.replaceChildren(cabecera, ...cuerpo);
  }

  function contenidoWin(w, enemigos, recargando) {
    const icono = (nombre) => (enemigos.find(([c]) => norm(c) === norm(nombre)) || [])[1];
    const lista = (titulo, items, lado) => h("div", { class: "tarjeta" },
      h("h3", { class: "tarjeta-titulo" }, h("span", { class: "clave-linea " + lado }), titulo),
      h("ul", null, items.map((t) => h("li", { text: t }))));
    const favorito = (f) => {
      const [clase, texto] = f === "nosotros" ? ["aliado", "Favorece a tu equipo"] : f === "ellos" ? ["enemigo", "Favorece al enemigo"] : ["neutral", "Parejo"];
      return h("span", { class: "favorito" }, h("span", { class: "punto " + clase }), texto);
    };
    return h("div", { class: "win" + (recargando ? " recargando" : "") },
      h("p", { class: "win-resumen", text: w.resumen }),
      h("div", { class: "win-cols" },
        lista("Cómo gana tu equipo", w.como_ganamos, "aliado"),
        lista("Cómo gana el enemigo", w.como_ganan_ellos, "enemigo")),
      h("div", { class: "tarjeta" }, h("h3", { class: "tarjeta-titulo", text: "Tu plan" }), h("p", { text: w.tu_plan })),
      h("h3", { class: "seccion-titulo", text: "Amenazas para ti" }),
      h("div", { class: "win-amenazas" }, w.amenazas.map((a) => h("div", { class: "tarjeta" },
        h("div", { class: "amenaza-cab" }, avatar(icono(a.campeon), a.campeon, 40), h("span", { class: "fuerte", text: a.campeon })),
        h("p", null, h("span", { class: "texto-2", text: "Por qué: " }), a.por_que),
        h("p", null, h("span", { class: "texto-2", text: "Cómo jugarlo: " }), a.como_jugarlo)))),
      h("h3", { class: "seccion-titulo", text: "Fases de la partida" }),
      h("div", { class: "win-fases" }, [["temprana", "Juego temprano"], ["media", "Juego medio"], ["tardia", "Juego tardío"]].map(([k, t]) =>
        h("div", { class: "tarjeta" },
          h("div", { class: "fase-cab" }, h("span", { class: "fuerte", text: t }), favorito(w.fases[k].favorito)),
          h("p", { text: w.fases[k].consejo })))));
  }

  // ---------------------------------------------------------------- pestaña Historial
  const LEGAL_RIOT = "LoL Coach no está respaldado por Riot Games y no refleja las opiniones de Riot Games ni de nadie "
    + "involucrado oficialmente en la producción o administración de las propiedades de Riot Games. Riot Games y todas "
    + "las propiedades asociadas son marcas comerciales o marcas registradas de Riot Games, Inc.";
  const fechaCorta = (iso) => (iso ? new Date(iso).toLocaleString("es-ES", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");

  function renderHistorial() {
    renderSi("historial", [S.historial, S.ddv, S.perfil, S.ajustes && S.ajustes.meta_cs, S.campeonPerfil, S.verTodosCampeones, correoListo(),
      S.partidaAbierta, S.versionDetalles],
      () => {
        // Al repintar se crean filas nuevas: si el foco estaba en una partida, vuelve a la misma.
        const activo = document.activeElement;
        const id = activo && activo.matches && activo.matches("#tab-historial tr.fila-partida") ? activo.dataset.id : null;
        pintarHistorial($("#tab-historial"));
        const fila = id && document.querySelector(`#tab-historial tr.fila-partida[data-id="${CSS.escape(id)}"]`);
        if (fila) fila.focus({ preventScroll: true });
      });
  }

  // Tu perfil, leído del cliente de LoL: rango, campeones, maestría y últimas partidas.
  function pintarPerfil() {
    const P = S.perfil || {};
    const pf = P.perfil;
    const boton = !P.activado
      ? h("button", { class: "boton", onclick: () => abrirAjustes("perfil"), text: "Activar en Ajustes" })
      : h("button", { class: "boton", onclick: actualizarPerfil, disabled: P.actualizando || !P.cliente,
          title: P.cliente ? "Volver a leer tu perfil del cliente de LoL" : "Abre el cliente de LoL para actualizar",
          text: P.actualizando ? "Actualizando…" : "Actualizar" });
    const partes = [h("div", { class: "seccion-cabecera" },
      h("div", null, h("h2", { text: "Tu perfil" }),
        h("p", { class: "texto-2", text: "Tu rango, tus campeones y tus últimas partidas, leídos del cliente de LoL. El coach los usa para conocerte." })),
      boton)];
    if (!P.activado) {
      partes.push(h("p", { class: "vacio-simple", text: "Desactivado: el coach no usa tu perfil. Puedes activarlo en Ajustes." }));
      return h("div", { class: "perfil" }, partes);
    }
    if (P.error) {
      partes.push(h("div", { class: "caja-error", role: "alert" },
        h("span", { class: "icono-error", "aria-hidden": "true", text: "⚠" }), h("span", { text: P.error })));
    }
    if (!pf) {
      partes.push(P.actualizando
        ? cargando("Leyendo tu perfil del cliente de LoL…")
        : h("p", { class: "vacio-simple", text: "Abre el cliente de LoL y tu perfil se carga solo, sin Riot ID ni keys." }));
      return h("div", { class: "perfil" }, partes);
    }

    const icono = h("span", { class: "perfil-icono" });
    if (S.ddv && pf.icono_perfil != null) {
      const img = h("img", { src: `${DD}/cdn/${S.ddv}/img/profileicon/${pf.icono_perfil}.png`, alt: "", draggable: "false" });
      img.addEventListener("error", () => img.remove());
      icono.append(img);
    }
    partes.push(h("div", { class: "perfil-cab" }, icono, h("div", null,
      h("div", { class: "perfil-nombre", text: pf.riot_id }),
      h("div", { class: "texto-2" },
        [pf.nivel != null ? `Nivel ${pf.nivel}` : null, pf.servidor_nombre].filter(Boolean).join(" · ") + " · ",
        h("span", { class: "perfil-conexion" + (P.cliente ? " en-linea" : ""),
          text: P.cliente ? "conectado al cliente de LoL" : `cliente cerrado: datos del ${fechaCorta(pf.actualizado)}` })))));

    const r = pf.resumen || {};
    const rango = (cola) => {
      const x = (pf.rangos || []).find((q) => q.cola === cola);
      return x
        ? tile(cola, x.texto, `${x.lp} LP · ${x.victorias}V ${x.derrotas}D${x.porcentaje != null ? ` (${x.porcentaje} %)` : ""}`)
        : tile(cola, "Sin clasificar", "esta temporada");
    };
    partes.push(h("div", { class: "tiles perfil-tiles" },
      rango("Solo/dúo"),
      rango("Flexible"),
      tile(`Últimas ${r.partidas || 0} partidas`, r.partidas ? `${r.victorias}V ${r.partidas - r.victorias}D` : "—",
        r.porcentaje != null ? `${r.porcentaje} % de victorias` : "sin partidas"),
      tile("KDA medio", r.kda != null ? nf1.format(r.kda) : "—", r.muertes != null ? `${nf1.format(r.muertes)} muertes por partida` : null),
      tile("CS por minuto", r.cs_min != null ? nf1.format(r.cs_min) : "—",
        r.partidas_grieta ? `en la Grieta (${r.partidas_grieta}) · meta ${nf1.format(S.ajustes.meta_cs)}` : "solo cuenta la Grieta")));

    const filaCampeon = (icono, nombre, extra) => h("div", { class: "fila-campeon" },
      avatar(icono, nombre, 28), h("span", { text: nombre }), h("span", { class: "extra", text: extra }));
    // Los más jugados se pueden pulsar: abren el detalle de tus partidas con ese campeón.
    const todos = r.campeones || [];
    const elegido = todos.some((c) => c.campeon === S.campeonPerfil) ? S.campeonPerfil : null;
    const visibles = S.verTodosCampeones ? todos : todos.slice(0, 5);
    if (elegido && !visibles.some((c) => c.campeon === elegido)) visibles.push(todos.find((c) => c.campeon === elegido));
    const filaElegible = (c) => h("button", {
      type: "button", class: "fila-campeon", "data-campeon": c.campeon, "aria-expanded": String(c.campeon === elegido),
      "aria-controls": "perfil-detalle", title: `Ver tus partidas con ${c.campeon}`,
      onclick: () => elegirCampeon(c.campeon === elegido ? null : c.campeon) },
    avatar(c.icono, c.campeon, 28), h("span", { text: c.campeon }),
    h("span", { class: "extra", text: `${c.partidas} ${c.partidas === 1 ? "partida" : "partidas"} · ${c.victorias}V · KDA ${nf1.format(c.kda)}` }),
    h("span", { class: "chevron", "aria-hidden": "true", text: "›" }));
    partes.push(h("div", { class: "perfil-cols" },
      h("div", { class: "tarjeta" },
        h("h3", { class: "tarjeta-titulo" }, "Campeones más jugados (últimas partidas)",
          todos.length ? h("span", { class: "extra", text: "pulsa uno para ver el detalle" }) : null),
        todos.length
          ? h("div", { class: "lista-campeones" }, visibles.map(filaElegible))
          : h("p", { class: "texto-2", text: "Sin partidas recientes." }),
        todos.length > 5
          ? h("button", { type: "button", class: "boton-texto ver-todos", onclick: () => { S.verTodosCampeones = !S.verTodosCampeones; renderHistorial(); },
              text: S.verTodosCampeones ? "Ver solo los 5 primeros" : `Ver los ${todos.length} campeones` })
          : null),
      h("div", { class: "tarjeta" }, h("h3", { class: "tarjeta-titulo", text: "Más maestría" }),
        (pf.maestria || []).length
          ? h("div", { class: "lista-campeones" }, pf.maestria.map((m) => filaCampeon(m.icono, m.campeon, `Nivel ${m.nivel} · ${num(m.puntos)} pts`)))
          : h("p", { class: "texto-2", text: "Sin datos de maestría." }))));
    if (elegido) partes.push(detalleCampeon(pf, elegido));

    if ((pf.partidas || []).length) {
      // Cada partida se puede pulsar: se despliega debajo con los 10 campeones y la nota de cada uno.
      const filas = [];
      for (const p of pf.partidas) {
        const abierta = S.partidaAbierta === p.id;
        const alternar = () => abrirPartida(p.id);
        filas.push(h("tr", {
          class: "fila-partida" + (abierta ? " abierta" : ""), "data-id": p.id, tabindex: "0",
          "aria-expanded": String(abierta), "aria-controls": abierta ? "detalle-partida" : null,
          title: abierta ? "Cerrar el detalle" : "Ver el detalle de la partida",
          onclick: alternar,
          onkeydown: (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); alternar(); } } },
          h("td", { text: fechaCorta(p.fecha) }),
          h("td", null, h("div", { style: "display:flex;gap:8px;align-items:center" }, avatar(p.icono, p.campeon, 24), h("span", { text: p.campeon || "?" }))),
          h("td", { text: p.cola }),
          h("td", { text: POS[p.posicion] || "—" }),
          h("td", null, p.rehecha
            ? h("span", { class: "texto-2", text: "Rehecha" })
            : h("span", { class: "resultado" }, h("span", { class: "punto " + (p.victoria ? "victoria" : "derrota") }), p.victoria ? "Victoria" : "Derrota")),
          h("td", { class: "num", text: `${p.k}/${p.d}/${p.a}` }),
          h("td", { class: "num", text: p.duracion > 0 ? nf1.format(p.cs / (p.duracion / 60)) : "—" }),
          h("td", { class: "num" }, mmss(p.duracion), h("span", { class: "chevron-fila", "aria-hidden": "true", text: "›" }))));
        if (abierta) filas.push(h("tr", { class: "fila-detalle" }, h("td", { colspan: "8" }, detallePartida(p.id))));
      }
      partes.push(h("div", { class: "tarjeta" },
        h("h3", { class: "tarjeta-titulo" }, "Últimas partidas", h("span", { class: "extra", text: "pulsa una para ver el detalle" })),
        h("table", { class: "tabla tabla-partidas" },
          h("thead", null, h("tr", null, ["Fecha", "Campeón", "Cola", "Rol", "Resultado", "KDA", "CS/min", "Duración"].map((t, i) => h("th", { class: i >= 5 ? "num" : null, text: t })))),
          h("tbody", null, filas))));
    }
    partes.push(h("p", { class: "legal", text: LEGAL_RIOT }));
    return h("div", { class: "perfil" }, partes);
  }

  function elegirCampeon(nombre) {
    S.campeonPerfil = nombre;
    renderHistorial();
    // Al repintar se crean botones nuevos: el foco vuelve al del campeón y el detalle queda a la vista.
    const boton = document.querySelector(`#tab-historial .fila-campeon[data-campeon="${CSS.escape(nombre || "")}"]`);
    if (boton) boton.focus({ preventScroll: true });
    if (nombre) $("#perfil-detalle").scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // Tus partidas con un campeón (de las últimas que trae el perfil) y sus promedios.
  function detalleCampeon(pf, nombre) {
    const todas = (pf.partidas || []).filter((p) => p.campeon === nombre);
    const validas = todas.filter((p) => !p.rehecha);
    const n = validas.length;
    const sum = (lista, f) => lista.reduce((s, p) => s + f(p), 0);
    const victorias = validas.filter((p) => p.victoria).length;
    const muertes = sum(validas, (p) => p.d);
    const grieta = validas.filter((p) => p.mapa === 11 && p.duracion > 0);
    const minGrieta = sum(grieta, (p) => p.duracion) / 60;
    const csMin = minGrieta ? sum(grieta, (p) => p.cs) / minGrieta : null;
    const visionMin = minGrieta ? sum(grieta, (p) => p.vision) / minGrieta : null;
    const general = pf.resumen || {};
    const roles = {};
    for (const p of validas) if (p.posicion) roles[p.posicion] = (roles[p.posicion] || 0) + 1;
    const textoRoles = Object.entries(roles).sort((a, b) => b[1] - a[1]).map(([r, c]) => `${POS[r] || r} (${c})`).join(", ");
    const media = (f) => nf1.format(sum(validas, f) / Math.max(1, n));
    const maestria = (pf.maestria || []).find((m) => m.campeon === nombre);
    const icono = (todas[0] || {}).icono;

    const tiles = h("div", { class: "tiles detalle-tiles" },
      tile("Resultado", n ? `${victorias}V ${n - victorias}D` : "—", n ? `${Math.round((100 * victorias) / n)} % de victorias` : "solo rehechas"),
      tile("KDA", n ? nf1.format(sum(validas, (p) => p.k + p.a) / Math.max(1, muertes)) : "—",
        n ? `${media((p) => p.k)} / ${media((p) => p.d)} / ${media((p) => p.a)} de media` : null),
      tile("CS por minuto", csMin != null ? nf1.format(csMin) : "—",
        csMin != null ? `tu media: ${general.cs_min != null ? nf1.format(general.cs_min) : "—"} · meta ${nf1.format(S.ajustes.meta_cs)}` : "solo cuenta la Grieta"),
      tile("Visión por minuto", visionMin != null ? nf1.format(visionMin) : "—",
        visionMin != null ? `tu media: ${general.vision_min != null ? nf1.format(general.vision_min) : "—"}` : "solo cuenta la Grieta"),
      tile("Duración media", n ? mmss(sum(validas, (p) => p.duracion) / n) : "—",
        textoRoles ? `${Object.keys(roles).length > 1 ? "roles" : "rol"}: ${textoRoles}` : null),
      tile("Maestría", maestria ? `Nivel ${maestria.nivel}` : "—", maestria ? `${num(maestria.puntos)} pts` : "fuera de tus 5 con más maestría"));

    const tabla = h("table", { class: "tabla" },
      h("thead", null, h("tr", null, ["Fecha", "Cola", "Rol", "Resultado", "KDA", "CS/min", "Visión", "Duración"].map((t, i) => h("th", { class: i >= 4 ? "num" : null, text: t })))),
      h("tbody", null, todas.map((p) => h("tr", null,
        h("td", { text: fechaCorta(p.fecha) }),
        h("td", { text: p.cola }),
        h("td", { text: POS[p.posicion] || "—" }),
        h("td", null, p.rehecha
          ? h("span", { class: "texto-2", text: "Rehecha" })
          : h("span", { class: "resultado" }, h("span", { class: "punto " + (p.victoria ? "victoria" : "derrota") }), p.victoria ? "Victoria" : "Derrota")),
        h("td", { class: "num", text: `${p.k}/${p.d}/${p.a}` }),
        h("td", { class: "num", text: p.duracion > 0 ? nf1.format(p.cs / (p.duracion / 60)) : "—" }),
        h("td", { class: "num", text: num(p.vision) }),
        h("td", { class: "num", text: mmss(p.duracion) })))));

    return h("section", { class: "tarjeta detalle-campeon", id: "perfil-detalle", "aria-label": `Tus partidas con ${nombre}` },
      h("div", { class: "detalle-cab" }, avatar(icono, nombre, 40),
        h("div", null, h("div", { class: "fuerte", text: nombre }),
          h("div", { class: "texto-2", text: `${n} ${n === 1 ? "partida" : "partidas"}`
            + (todas.length > n ? ` y ${todas.length - n} ${todas.length - n === 1 ? "rehecha" : "rehechas"}` : "")
            + ` entre tus últimas ${(pf.partidas || []).length}` })),
        h("button", { type: "button", class: "boton-texto", onclick: () => elegirCampeon(null), text: "Cerrar" })),
      tiles, tabla,
      todas.length > n ? h("p", { class: "texto-2 nota-rehechas", text: "Las partidas rehechas no cuentan en los promedios." }) : null);
  }

  // ---- detalle de una partida del historial (se lee del cliente de LoL al abrirla; la app no lo guarda)
  function abrirPartida(id) {
    S.partidaAbierta = S.partidaAbierta === id ? null : id;
    renderHistorial();
    const fila = document.querySelector(`#tab-historial tr.fila-partida[data-id="${CSS.escape(id)}"]`);
    if (fila) fila.focus({ preventScroll: true });
    if (!S.partidaAbierta) return;
    const est = S.detalles[id];
    if (!est || est.error) cargarDetalle(id);
    const detalle = $("#detalle-partida");
    if (detalle) detalle.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function cargarDetalle(id) {
    S.detalles[id] = { cargando: true };
    S.versionDetalles++;
    renderHistorial();
    let r;
    try {
      r = await api().detalle_partida(id);
    } catch (e) {
      r = { ok: false, error: `No pude leer la partida: ${e}` };
    }
    S.detalles[id] = r.ok ? { datos: r.partida } : { error: r.error };
    S.versionDetalles++;
    renderHistorial();
  }

  const CLASE_NOTA = { "S+": "nota-smas", S: "nota-s", A: "nota-a", B: "nota-b", C: "nota-c", D: "nota-d" };
  const insigniaNota = (nota, puntos, grande = false) => h("span", {
    class: `nota ${CLASE_NOTA[nota] || ""}${grande ? " nota-grande" : ""}`,
    title: `${puntos} de 100 puntos`, "aria-label": `Nota ${nota}, ${puntos} de 100`, text: nota });

  // Ícono pequeño de Data Dragon (hechizo de invocador o runa); si no carga, queda el recuadro vacío.
  function iconoChico(src, titulo) {
    const cont = h("span", { class: "icono-chico", title: titulo, "aria-label": titulo });
    if (src) {
      const img = h("img", { src, alt: "", draggable: "false" });
      img.addEventListener("error", () => img.remove());
      cont.append(img);
    }
    return cont;
  }

  const miles = (n) => (n >= 10000 ? `${nf1.format(n / 1000)}k` : num(n));

  function detallePartida(id) {
    const est = S.detalles[id] || { cargando: true };
    const cont = (...hijos) => h("div", { class: "detalle-partida", id: "detalle-partida" }, hijos);
    if (est.cargando) return cont(cargando("Leyendo la partida del cliente de LoL…"));
    if (est.error) {
      return cont(cajaError(est.error),
        h("button", { type: "button", class: "boton-texto", onclick: () => cargarDetalle(id), text: "Reintentar" }));
    }
    const d = est.datos;
    const todos = d.equipos.flatMap((e) => e.jugadores);
    const maxDano = Math.max(1, ...todos.map((j) => j.dano));
    const minutos = Math.max(1, d.duracion / 60);
    const resultado = (victoria) => (d.rehecha ? "Rehecha" : victoria ? "Victoria" : "Derrota");
    const claseResultado = (victoria) => (d.rehecha ? "rehecha" : victoria ? "victoria" : "derrota");

    // Arriba: tu nota y la partida; debajo, lo que más la subió y lo que más la bajó.
    const yo = d.yo;
    let resumen = null;
    if (yo) {
      const escala = yo.escala || [];
      const siguiente = escala.find((e) => yo.puntos < e.desde);
      const faltan = siguiente && siguiente.desde - yo.puntos;
      const razon = (r) => h("li", { class: "dp-razon" },
        h("span", { class: "dp-razon-texto" }, h("span", { class: "dp-razon-medida", text: r.medida }),
          r.detalle ? h("span", { class: "dp-razon-detalle", text: r.detalle }) : null),
        h("span", { class: "dp-razon-valor", text: r.valor }),
        h("span", { class: "dp-puesto", title: `Puesto ${r.puesto} de los ${r.de} jugadores de la partida`, text: `${r.puesto}.º de ${r.de}` }));
      const grupo = (titulo, clase, lista) => (lista && lista.length
        ? h("section", { class: `dp-razones-grupo ${clase}` }, h("h4", { class: "dp-razones-titulo", text: titulo }), h("ul", null, lista.map(razon)))
        : null);
      const razones = yo.razones ? [grupo("Lo mejor", "bueno", yo.razones.fuertes), grupo("A mejorar", "flojo", yo.razones.flojas)].filter(Boolean) : [];
      resumen = [
        h("div", { class: "dp-cab" },
          insigniaNota(yo.nota, yo.puntos, true),
          h("div", { class: "dp-cab-texto" },
            h("div", { class: "dp-titulo" }, h("span", { class: `dp-resultado-texto ${claseResultado(yo.victoria)}`, text: resultado(yo.victoria) }), ` con ${yo.campeon}`),
            h("div", { class: "dp-meta", text: [d.cola, mmss(d.duracion), d.fecha ? fechaCorta(d.fecha) : null].filter(Boolean).join(" · ") })),
          h("div", { class: "dp-puntos" },
            h("div", { class: "dp-puntos-num" }, h("strong", { text: yo.puntos }), h("span", { class: "texto-2", text: "de 100" }),
              h("span", { class: "dp-puntos-falta", text: siguiente ? `A ${faltan} ${faltan === 1 ? "punto" : "puntos"} de la ${siguiente.letra}` : "La nota más alta" })),
            h("div", { class: "dp-medidor", role: "img", "aria-label": `${yo.puntos} de 100 puntos` },
              h("span", { class: `dp-medidor-relleno ${CLASE_NOTA[yo.nota] || ""}`, style: `width:${yo.puntos}%` }),
              escala.map((e) => h("span", { class: "dp-medidor-marca", style: `left:${e.desde}%`, title: `${e.letra} desde ${e.desde}` }))),
            h("div", { class: "dp-puntos-aviso", text: "Nota de LoL Coach, no la oficial de Riot" }))),
        razones.length ? h("div", { class: "dp-razones" }, razones) : null,
      ];
    }

    // [clave, título, ayuda]: la clave da el ancho fijo de la columna, igual en los dos equipos.
    const columnas = [["nota", "Nota"], ["campeon", "Campeón"], ["kda", "KDA"], ["kills", "P. en kills", "Participación en las kills de su equipo"],
      ["dano", "Daño", "Daño a campeones"], ["oro", "Oro", "Oro ganado"], ["cs", "CS"], d.aram ? null : ["vision", "Visión"], ["objetos", "Objetos"]].filter(Boolean);
    const NUMERICAS = new Set(["kda", "kills", "dano", "oro", "cs", "vision"]);
    const plural = (n, uno, varios) => `${n === 1 ? uno : varios}`;
    const equipo = (e) => {
      const kills = Math.max(1, e.k);
      // Cada dato con el número destacado y lo que es al lado.
      const dato = (valor, rotulo, ayuda) => h("span", { class: "dp-dato", title: ayuda || null }, h("strong", { text: valor }), rotulo);
      const datos = [
        dato(`${e.k}/${e.d}/${e.a}`, "K/D/A", "Asesinatos, muertes y asistencias de todo el equipo"),
        dato(miles(e.oro), "de oro"),
        dato(e.torres, plural(e.torres, "torre", "torres")),
        dato(e.inhibidores, plural(e.inhibidores, "inhibidor", "inhibidores")),
      ];
      if (d.grieta) {
        datos.push(dato(e.dragones, plural(e.dragones, "dragón", "dragones")), dato(e.barones, plural(e.barones, "barón", "barones")),
          dato(e.heraldos, plural(e.heraldos, "heraldo", "heraldos")), dato(e.larvas, plural(e.larvas, "larva", "larvas")));
      }
      const fila = (j) => h("tr", { class: j.yo ? "dp-yo" : null },
        h("td", null, insigniaNota(j.nota, j.puntos)),
        h("td", null, h("div", { class: "dp-campeon" },
          h("span", { class: "dp-avatar" }, avatar(j.icono, j.campeon, 32), j.nivel ? h("span", { class: "dp-nivel", text: j.nivel }) : null),
          h("span", { class: "dp-iconos" }, j.hechizos.map((x) => iconoChico(S.ddv ? `${DD}/cdn/${S.ddv}/img/spell/${encodeURIComponent(x.id)}.png` : null, x.nombre))),
          j.runas.length ? h("span", { class: "dp-iconos dp-runas" }, j.runas.map((x) => iconoChico(`${DD}/cdn/img/${x.icono}`, x.nombre))) : null,
          h("span", { class: "dp-nombre" }, h("span", { text: j.campeon, title: j.campeon }), j.yo ? h("span", { class: "dp-tu", text: "Tú" }) : null))),
        h("td", { class: "num" }, h("div", { text: `${j.k}/${j.d}/${j.a}` }), h("div", { class: "texto-2 dp-sub", text: `${nf1.format((j.k + j.a) / Math.max(1, j.d))} KDA` })),
        h("td", { class: "num", text: `${Math.round((100 * (j.k + j.a)) / kills)} %` }),
        h("td", { class: "num" }, h("div", { text: num(j.dano) }),
          h("div", { class: "dp-barra", "aria-hidden": "true" }, h("span", { style: `width:${(100 * j.dano) / maxDano}%` }))),
        h("td", { class: "num", text: miles(j.oro) }),
        h("td", { class: "num" }, h("div", { text: num(j.cs) }), h("div", { class: "texto-2 dp-sub", text: `${nf1.format(j.cs / minutos)}/min` })),
        d.aram ? null : h("td", { class: "num", text: num(j.vision) }),
        h("td", null, h("div", { class: "objetos" }, j.objetos.map((o) => (o ? objeto(o) : h("span", { class: "objeto objeto-vacio", "aria-hidden": "true" }))))));
      const nombre = e.mio ? "Tu equipo" : "Rivales";
      return h("section", { class: `dp-equipo ${e.mio ? "dp-mio" : "dp-rival"}`, "aria-label": `${nombre}, lado ${e.lado}` },
        h("div", { class: "dp-equipo-cab" },
          h("div", { class: "dp-equipo-titulo" },
            h("span", { class: "dp-equipo-nombre", text: nombre }),
            h("span", { class: `dp-lado dp-lado-${e.lado}`, text: `Lado ${e.lado}` }),
            h("span", { class: `dp-resultado ${claseResultado(e.victoria)}`, text: resultado(e.victoria) }),
            e.bans.length ? h("span", { class: "dp-bans" }, h("span", { class: "texto-2", text: "Bloqueos" }),
              e.bans.map((b) => h("span", { class: "dp-ban", title: `${b.campeon} (bloqueado)` }, avatar(b.icono, b.campeon, 20)))) : null),
          h("div", { class: "dp-equipo-datos" }, datos)),
        h("div", { class: "dp-tabla-cont" }, h("table", { class: "tabla dp-tabla" + (d.aram ? "" : " con-vision") },
          h("thead", null, h("tr", null, columnas.map(([k, t, ayuda]) => h("th", { class: `c-${k}${NUMERICAS.has(k) ? " num" : ""}`, title: ayuda || null, text: t })))),
          h("tbody", null, e.jugadores.map(fila)))));
    };
    // Tu equipo primero, como en el cliente.
    const equipos = [...d.equipos].sort((a, b) => Number(b.mio) - Number(a.mio));
    return cont(resumen, equipos.map(equipo),
      h("p", { class: "texto-2 dp-pie" },
        "La nota la calcula LoL Coach: compara a cada campeón con los otros 9 de la partida (KDA, participación en kills, daño o aguante, oro"
        + (d.aram ? "" : ", CS, visión") + ", objetivos y control). No es la nota oficial de Riot. ",
        "Los datos son del historial del cliente de LoL: de los demás jugadores solo se muestra su campeón, ni nombres ni rangos, y nada de esto se guarda."));
  }

  async function actualizarPerfil() {
    const r = await api().actualizar_perfil();
    if (!r.ok && !S.perfil.error) {
      S.perfil = { ...S.perfil, error: r.error };
      renderHistorial();
    }
  }

  function pintarHistorial(panel) {
    const H = S.historial;
    const perfil = pintarPerfil();
    const cabecera = h("div", { class: "seccion-cabecera" },
      h("div", null, h("h2", { text: "Partidas con la app" }), h("p", { class: "texto-2", text: "Las partidas en vivo que registró la app, de la más reciente a la más antigua." })),
      h("button", { class: "boton", onclick: () => api().abrir_partidas(), text: "Abrir carpeta de registros" }));
    if (!H.length) {
      panel.replaceChildren(perfil, cabecera, h("p", { class: "vacio-simple", text: "Todavía no hay partidas registradas. Se guardan solas al terminar cada partida en vivo (las de prueba no cuentan)." }));
      return;
    }
    const conResultado = H.filter((p) => p.resultado);
    const victorias = conResultado.filter((p) => p.resultado === "Victoria").length;
    const conCs = H.filter((p) => p.cs_min != null && !p.aram);  // el CS de ARAM no se compara con la meta
    const kdaMedio = H.reduce((s, p) => s + (p.k + p.a) / Math.max(1, p.d), 0) / H.length;
    const fecha = (iso) => new Date(iso).toLocaleString("es-ES", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    const tiles = h("div", { class: "tiles historial-tiles" },
      tile("Partidas", num(H.length)),
      tile("Victorias", conResultado.length ? `${Math.round((100 * victorias) / conResultado.length)} %` : "—",
        conResultado.length ? `${victorias} de ${conResultado.length} con resultado` : "sin resultados registrados"),
      tile("KDA medio", nf1.format(kdaMedio), "(kills + asistencias) / muertes"),
      tile("CS por minuto medio", conCs.length ? nf1.format(conCs.reduce((s, p) => s + p.cs_min, 0) / conCs.length) : "—",
        `en la Grieta · tu meta: ${nf1.format(S.ajustes.meta_cs)}`));
    const tabla = h("div", { class: "tarjeta" }, h("table", { class: "tabla" },
      h("thead", null, h("tr", null, ["Fecha", "Campeón", "Modo", "Rol", "Resultado", "KDA", "CS/min", "Visión", "Duración", "Reporte"].map((t, i) => h("th", { class: i >= 5 && i < 9 ? "num" : null, text: t })))),
      h("tbody", null, H.map((p) => h("tr", null,
        h("td", { text: fecha(p.fecha) }),
        h("td", null, h("div", { class: "campeon", style: "display:flex;gap:8px;align-items:center" }, avatar(p.icono, p.campeon, 24), h("span", { text: p.campeon || "?" }))),
        h("td", { text: p.modo_nombre || "—" }),
        h("td", { text: POS[p.posicion] || "—" }),
        h("td", null, p.resultado
          ? h("span", { class: "resultado" }, h("span", { class: "punto " + (p.resultado === "Victoria" ? "victoria" : "derrota") }), p.resultado)
          : h("span", { class: "texto-2", text: "Sin resultado" })),
        h("td", { class: "num", text: `${p.k}/${p.d}/${p.a}` }),
        h("td", { class: "num", text: p.cs_min != null && !p.aram ? nf1.format(p.cs_min) : "—", title: p.aram ? "En ARAM no se mide" : null }),
        h("td", { class: "num", text: p.aram ? "—" : num(p.vision), title: p.aram ? "En ARAM no se mide" : null }),
        h("td", { class: "num", text: p.duracion || "—" }),
        h("td", { class: "celda-reporte" }, p.reporte
          ? [h("button", { class: "boton-texto", onclick: () => abrirReporte(p.id), title: "Abrir el reporte en tu navegador", text: "Ver" }),
             correoListo() ? h("button", { class: "boton-texto", onclick: (ev) => enviarReporte(p.id, ev.currentTarget), title: `Enviarlo a ${S.correo.correo}`, text: "Enviar" }) : null]
          : h("span", { class: "texto-2", text: "—" })))))));
    panel.replaceChildren(perfil, cabecera, tiles, tabla);
  }

  // ---------------------------------------------------------------- pestaña Parche
  // Las notas oficiales de Riot (cambios a campeones, objetos y el resto) y los campeones fuertes por línea de OP.GG.
  const LINEAS_PARCHE = [["top", "Top"], ["jungle", "Jungla"], ["mid", "Mid"], ["adc", "ADC"], ["support", "Soporte"]];
  const LINEA_DE_POSICION = { TOP: "top", JUNGLE: "jungle", MIDDLE: "mid", BOTTOM: "adc", UTILITY: "support" };
  const TIERS = { 1: "OP", 2: "Fuerte", 3: "Bueno", 4: "Normal", 5: "Débil" };
  const pct = (x) => (x == null ? "—" : `${nf1.format(x * 100)} %`);
  // Elección y baneo llegan redondeados al punto: «13 %» en vez de «13,0 %».
  const pctMeta = (x) => (x == null ? "—" : Number.isInteger(Math.round(x * 1000) / 10) ? `${Math.round(x * 100)} %` : pct(x));
  const ESCALA_VICTORIAS = 0.04;  // la barra de victorias llega al borde a 4 puntos del 50 % (los pocos más lejos, también)
  const SECCIONES_PROPIAS = new Set(["patch-champions", "patch-items", "patch-patch-highlights"]);
  const VISIBLES_POR_LINEA = 15;

  function renderParche() {
    renderSi("parche", [S.parche, S.ddv, S.lineaParche || lineaPreferida(), S.verTodaLinea],
      () => pintarParche($("#tab-parche")));
  }

  // La línea que se muestra primero: la de la partida en curso o la que más juegas en tus últimas partidas.
  function lineaPreferida() {
    const yo = S.partida && S.partida.yo;
    if (yo && LINEA_DE_POSICION[yo.posicion]) return LINEA_DE_POSICION[yo.posicion];
    const cuenta = {};
    for (const p of ((S.perfil || {}).perfil || {}).partidas || []) {
      const l = LINEA_DE_POSICION[p.posicion];
      if (l) cuenta[l] = (cuenta[l] || 0) + 1;
    }
    const mejor = Object.entries(cuenta).sort((a, b) => b[1] - a[1])[0];
    return mejor ? mejor[0] : "top";
  }

  // Ícono de Data Dragon de un campeón, objeto, habilidad o pasiva (los ids vienen de las notas de Riot).
  // Si no hay ícono (o no carga) queda el recuadro vacío, para que todo siga alineado.
  function iconoParche(icono, nombre, tam) {
    if (icono && icono.tipo === "champion") return avatar(icono.id, nombre, tam);
    const cont = h("span", { class: "icono-parche", style: `width:${tam}px;height:${tam}px`, "aria-hidden": "true" });
    if (icono && S.ddv) {
      const img = h("img", { src: `${DD}/cdn/${S.ddv}/img/${icono.tipo}/${encodeURIComponent(icono.id)}.png`, alt: "", draggable: "false" });
      img.addEventListener("error", () => img.remove());
      cont.append(img);
    }
    return cont;
  }

  const seccionesParche = () => (((S.parche || {}).datos || {}).notas || {}).secciones || [];
  const seccionParche = (id) => seccionesParche().find((s) => s.id === id);
  // "Kayn (Rhaast)" -> "Kayn": así se reconoce al campeón en las secciones de Arena o ARAM.
  const sinAclaracion = (t) => (t || "").replace(/\s*\(.*\)\s*$/, "");

  // Nombre normalizado -> id de Data Dragon, para ponerle cara a los campeones que se nombran en el texto.
  function mapaCampeones(d) {
    const mapa = new Map();
    for (const lista of Object.values((d && d.meta && d.meta.lineas) || {})) {
      for (const c of lista) if (c.icono) mapa.set(norm(c.nombre), c.icono);
    }
    const camp = seccionParche("patch-champions");
    for (const b of (camp && camp.bloques) || []) {
      if (b.icono && b.icono.tipo === "champion") mapa.set(norm(sinAclaracion(b.titulo)), b.icono.id);
    }
    return mapa;
  }

  // Las líneas donde OP.GG tiene a un campeón, de la que más se juega a la que menos.
  function lineasDe(meta, id) {
    const r = [];
    if (!meta || !id) return r;
    for (const [k, t] of LINEAS_PARCHE) {
      const lista = (meta.lineas || {})[k] || [];
      const c = lista.find((x) => x.icono === id);
      if (c) r.push({ ...c, linea: k, nombreLinea: t, total: lista.length });
    }
    return r.sort((a, b) => (b.rol || 0) - (a.rol || 0));
  }

  const chipTier = (c) => h("span", { class: `tier tier-${c.tier}`, title: `Puesto ${c.puesto} de ${c.total} en ${c.nombreLinea} según OP.GG`,
    text: `${c.nombreLinea} · ${TIERS[c.tier] || c.tier}` });

  const vsAnterior = (c) => (c.puesto_anterior
    ? delta(c.puesto_anterior - c.puesto, sufijoPuestos(c.puesto_anterior - c.puesto), { formato: (x) => x })
    : h("span", { class: "texto-2", text: "nuevo" }));

  const tituloSeccionParche = (texto, cantidad, ayuda) => h("div", { class: "parche-titulo" },
    h("h3", null, texto, cantidad != null ? h("span", { class: "contador", text: cantidad }) : null),
    ayuda ? h("p", { class: "texto-2", text: ayuda }) : null);

  // Qué cambia en una habilidad, sin los números: "Vida de Tibbers · Daño de aura…" (los números están en el detalle).
  const atributosGrupo = (g) => g.lineas.filter((l) => l.tipo === "li" && !l.nivel).map((l) => {
    const t = l.texto.split("⇒")[0];
    const j = t.indexOf(":");
    return (j > 0 ? t.slice(0, j) : t).trim();
  }).filter(Boolean).join(" · ");

  function fechaRelativa(iso) {
    if (!iso) return "nunca";
    const d = new Date(iso);
    const hoy = new Date();
    const ayer = new Date(Date.now() - 864e5);
    const hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === hoy.toDateString()) return `hoy a las ${hora}`;
    if (d.toDateString() === ayer.toDateString()) return `ayer a las ${hora}`;
    return `el ${d.toLocaleDateString("es-ES", { day: "numeric", month: "long" })} a las ${hora}`;
  }

  function pintarParche(panel) {
    const P = S.parche || {};
    const d = P.datos;
    const n = d && d.notas;
    const t = P.tarea || {};
    let sub = d && d.actualizado ? `Actualizado ${fechaRelativa(d.actualizado)}` : "Sin datos todavía";
    if (t.activa) sub += ` · se actualiza solo cada día a las ${t.hora}`;
    const partes = [h("div", { class: "seccion-cabecera" },
      h("div", null,
        h("h2", { text: n ? `Versión ${n.version}` : "Parche" }),
        h("p", { class: "texto-2", text: sub })),
      h("div", { class: "fila" },
        n ? h("a", { href: "#", class: "boton-texto", "data-enlace": n.url, text: "Notas completas en la web de Riot ↗" }) : null,
        h("button", { class: "boton", onclick: actualizarParche, disabled: P.actualizando,
          text: P.actualizando ? "Actualizando…" : "Actualizar" })))];
    if (t.pedida && t.error) partes.push(cajaError(`No pude crear la tarea programada diaria: ${t.error}`));
    const errores = (d && d.errores) || {};
    if (errores.notas) {
      partes.push(cajaError(`No pude actualizar las notas del parche: ${errores.notas}${n ? " Abajo están las de la última vez." : ""}`));
    }
    if (!n && !(d && d.meta)) {
      partes.push(P.actualizando
        ? cargando("Bajando la información del parche…")
        : h("p", { class: "vacio-simple", text: "Todavía no hay información del parche. Pulsa Actualizar (hace falta internet)." }));
      panel.replaceChildren(...partes);
      return;
    }
    const secciones = (n && n.secciones) || [];
    const seccion = (id) => secciones.find((s) => s.id === id);
    const campeones = seccion("patch-champions");
    if (P.opgg) partes.push(pintarMetaParche(d, errores.meta, campeones));
    if (campeones) partes.push(pintarCambios(campeones, "Cambios a campeones", "champion", d.meta));
    const objetos = seccion("patch-items");
    if (objetos) partes.push(pintarCambios(objetos, "Cambios a objetos", "item", null));
    const breve = seccion("patch-patch-highlights");
    const resumen = n && (breve || n.imagen) ? pintarResumenParche(breve, n.imagen) : null;
    const otras = secciones.filter((s) => !SECCIONES_PROPIAS.has(s.id));
    if (resumen || otras.length) {
      const mapa = mapaCampeones(d);
      partes.push(h("section", { class: "parche-bloque-seccion" },
        tituloSeccionParche("Más novedades de la versión", otras.length + (resumen ? 1 : 0),
          "El resumen de Riot, otros modos (Arena, ARAM…) y el resto. Pulsa una para desplegarla."),
        h("div", { class: "parche-otras" }, resumen, otras.map((s) => pintarSeccionOtra(s, mapa)))));
    }
    partes.push(h("p", { class: "legal", text: "Cambios del parche: notas oficiales de Riot Games." + (P.opgg ? " Campeones por línea: OP.GG." : "") + " " + LEGAL_RIOT }));
    panel.replaceChildren(...partes);
    if ($("#dlg-parche").open) pintarDetalleParche();  // si cambian los datos con el detalle abierto
  }

  // Sin cambio de puesto basta con «igual»; si no, «1 puesto» o «N puestos».
  function sufijoPuestos(dif) {
    if (dif === 0) return null;
    return Math.abs(dif) === 1 ? "puesto" : "puestos";
  }

  function pintarMetaParche(d, error, campeones) {
    const meta = d.meta;
    const linea = S.lineaParche || lineaPreferida();
    const cambiados = new Set(((campeones && campeones.bloques) || []).map((b) => b.icono && b.icono.id).filter(Boolean));
    const selector = h("div", { class: "segmentado", role: "group", "aria-label": "Línea" },
      LINEAS_PARCHE.map(([k, t]) => h("button", { type: "button", "aria-pressed": String(k === linea),
        onclick: () => { S.lineaParche = k; S.verTodaLinea = false; renderParche(); }, text: t })));
    const tarjeta = h("div", { class: "tarjeta parche-meta" },
      h("div", { class: "meta-cab" }, selector,
        meta ? h("span", { class: "texto-2 chico", text: "Pulsa un campeón para ver su detalle" }) : null));
    const seccion = h("section", { class: "parche-bloque-seccion", "aria-label": "Campeones fuertes en cada línea" },
      tituloSeccionParche("Campeones fuertes en cada línea", null, null), tarjeta);
    if (error) tarjeta.append(cajaError(`No pude actualizar los datos de OP.GG: ${error}${meta ? " Abajo están los de la última vez." : ""}`));
    if (!meta) {
      if (!error) tarjeta.append(h("p", { class: "vacio-simple", text: "Todavía no hay datos de OP.GG. Pulsa Actualizar." }));
      return seccion;
    }
    // Del mejor tier al peor y, dentro de cada uno, por puesto: así cada tier es un grupo con su cabecera.
    const lista = [...((meta.lineas || {})[linea] || [])]
      .sort((a, b) => (a.tier || 9) - (b.tier || 9) || (a.puesto || 999) - (b.puesto || 999));
    const visibles = S.verTodaLinea ? lista : lista.slice(0, VISIBLES_POR_LINEA);
    // Las barras de elección y baneo se comparan con el campeón más elegido o baneado de la línea (no solo de los visibles).
    const maxEleccion = Math.max(0, ...lista.map((c) => c.eleccion || 0));
    const maxBaneo = Math.max(0, ...lista.map((c) => c.baneo || 0));
    const grupos = [];
    for (const c of visibles) {
      const g = grupos[grupos.length - 1];
      if (g && g.tier === c.tier) g.lista.push(c);
      else grupos.push({ tier: c.tier, lista: [c], total: lista.filter((x) => x.tier === c.tier).length });
    }
    const fila = (c) => h("tr", { class: "fila-abrible",
      onclick: () => abrirDetalleParche({ tipo: "champion", id: c.icono, nombre: c.nombre }) },
      h("td", { class: "num meta-puesto", title: `Puesto ${c.puesto} de ${lista.length} en esta línea`, text: c.puesto }),
      // Toda la fila se puede pulsar; el botón del nombre es para el teclado (su clic sube hasta la fila).
      h("td", null, h("button", { type: "button", class: "campeon-meta", "aria-haspopup": "dialog" },
        avatar(c.icono, c.nombre, 32), h("span", { class: "campeon-meta-nombre", text: c.nombre }),
        cambiados.has(c.icono) ? h("span", { class: "etiqueta-cambio", title: "Riot le hizo cambios en esta versión", text: "cambió" }) : null)),
      h("td", null, barraVictorias(c)),
      h("td", null, medidor(c.eleccion, maxEleccion, `Se elige en el ${pctMeta(c.eleccion)} de las partidas de esta línea`)),
      h("td", null, medidor(c.baneo, maxBaneo, `Se banea en el ${pctMeta(c.baneo)} de las partidas`)),
      h("td", { class: "num" }, cambioDePuesto(c)),
      h("td", { class: "fila-chevron", "aria-hidden": "true", text: "›" }));
    tarjeta.append(h("table", { class: "tabla tabla-meta" },
      h("colgroup", null, ["c-puesto", "c-campeon", "c-victorias", "c-eleccion", "c-baneo", "c-cambio", "c-chevron"]
        .map((k) => h("col", { class: k }))),
      h("thead", null, h("tr", null,
        h("th", { class: "num", text: "#" }), h("th", { text: "Campeón" }),
        h("th", { title: "La barra sale del centro (50 %): hacia la derecha y en azul si gana más de la mitad "
          + "de sus partidas, hacia la izquierda y en rojo si gana menos.", text: "Victorias" }),
        h("th", { title: "Qué parte de las partidas de esta línea lo eligen", text: "Elección" }),
        h("th", { title: "Qué parte de las partidas lo banean", text: "Baneo" }),
        h("th", { class: "num", title: "Su puesto en esta línea comparado con el del parche anterior", text: "Vs. anterior" }),
        h("th", null, h("span", { class: "solo-lector", text: "Detalle" })))),
      grupos.map((g) => h("tbody", { class: `grupo-tier tier-color-${g.tier}` },
        h("tr", { class: "fila-tier" }, h("th", { colspan: "7", scope: "rowgroup" },
          h("span", { class: "tier-cab" },
            h("span", { class: "tier-muestra", "aria-hidden": "true" }),
            h("span", { class: "tier-nombre", text: TIERS[g.tier] || "Sin tier" }),
            h("span", { class: "texto-2", text: g.tier ? `Tier ${g.tier}` : "" }),
            h("span", { class: "contador", title: g.lista.length < g.total ? `Se ven ${g.lista.length} de ${g.total}` : null,
              text: g.lista.length < g.total ? `${g.lista.length} de ${g.total}` : g.total })))),
        g.lista.map(fila)))));
    if (lista.length > VISIBLES_POR_LINEA) {
      tarjeta.append(h("button", { type: "button", class: "boton-texto ver-todos",
        onclick: () => { S.verTodaLinea = !S.verTodaLinea; renderParche(); },
        text: S.verTodaLinea ? `Ver solo los ${VISIBLES_POR_LINEA} primeros` : `Ver los ${lista.length} campeones de esta línea` }));
    }
    tarjeta.append(h("p", { class: "nota-meta texto-2" },
      `Datos de `, h("a", { href: "#", "data-enlace": "https://op.gg/lol/champions", text: "OP.GG" }),
      ` (no son de Riot), ${fechaRelativa(meta.actualizado)}. `
      + "Victorias: la barra sale del 50 %, en azul hacia la derecha si gana más de la mitad y en rojo hacia la izquierda si gana menos. "
      + "Elección y baneo: la barra llena es el campeón más elegido o más baneado de la línea. "
      + "«Vs. anterior»: cuántos puestos subió (▲) o bajó (▼) en esta línea desde el parche anterior."));
    return seccion;
  }

  // Barra divergente centrada en el 50 %: azul hacia la derecha (gana más de la mitad), rojo hacia la izquierda.
  function barraVictorias(c) {
    const v = c.victorias;
    if (v == null) return h("span", { class: "texto-2", text: "—" });
    const dif = v - 0.5;
    const ancho = Math.min(Math.abs(dif) / ESCALA_VICTORIAS, 1) * 50;
    const partidas = c.partidas ? ` en ${num(c.partidas)} partidas` : "";
    return h("span", { class: "medida", title: `Gana el ${pct(v)} de sus partidas${partidas}` },
      h("span", { class: "medida-num", text: pct(v) }),
      h("span", { class: "barra-div", "aria-hidden": "true" },
        h("span", { class: "barra-div-relleno " + (dif >= 0 ? "arriba" : "abajo"), style: `width:${ancho}%` })));
  }

  function medidor(v, max, titulo) {
    if (v == null) return h("span", { class: "texto-2", text: "—" });
    const ancho = max ? Math.max((v / max) * 100, v > 0 ? 3 : 0) : 0;
    return h("span", { class: "medida", title: titulo },
      h("span", { class: "medida-num", text: pctMeta(v) }),
      h("span", { class: "medidor", "aria-hidden": "true" }, h("span", { class: "medidor-relleno", style: `width:${ancho}%` })));
  }

  // ▲ +3 si subió, ▼ −2 si bajó, «—» si quedó igual y «nuevo» si el parche anterior no estaba en esta línea.
  function cambioDePuesto(c) {
    if (!c.puesto_anterior) return h("span", { class: "etiqueta-nuevo", title: "No estaba en esta línea el parche anterior", text: "nuevo" });
    const dif = c.puesto_anterior - c.puesto;
    if (!dif) return h("span", { class: "texto-2", title: `Mismo puesto que en el parche anterior (${c.puesto}.º)`, text: "—" });
    return h("span", { class: "delta", title: `${dif > 0 ? "Subió" : "Bajó"} ${Math.abs(dif)} ${sufijoPuestos(dif)}: `
      + `antes era el ${c.puesto_anterior}.º y ahora el ${c.puesto}.º` },
      h("span", { class: "flecha " + (dif > 0 ? "bueno" : "malo"), "aria-hidden": "true", text: dif > 0 ? "▲" : "▼" }),
      h("span", { text: `${dif > 0 ? "+" : "−"}${Math.abs(dif)}` }),
      h("span", { class: "solo-lector", text: ` ${sufijoPuestos(dif)}` }));
  }

  // "Atributo: antes ⇒ después" con el valor nuevo resaltado.
  function textoCambio(texto) {
    const i = texto.indexOf("⇒");
    if (i < 0) return texto;
    const antes = texto.slice(0, i).trim();
    const j = antes.indexOf(": ");
    return [
      j > 0 ? h("span", { class: "cambio-atributo", text: antes.slice(0, j + 1) + " " }) : null,
      h("span", { class: "cambio-antes", text: j > 0 ? antes.slice(j + 2) : antes }),
      h("span", { class: "cambio-flecha", "aria-label": "pasa a", text: " ⇒ " }),
      h("span", { class: "cambio-despues", text: texto.slice(i + 1).trim() }),
    ];
  }

  // Un subtítulo de Arena, ARAM…: si es un campeón, va con su cara y abre su detalle.
  function subtituloParche(texto, mapa) {
    const id = mapa && mapa.get(norm(sinAclaracion(texto)));
    if (!id) return h("p", { class: "cambio-sub", text: texto });
    return h("button", { type: "button", class: "cambio-sub sub-campeon", "aria-haspopup": "dialog", title: `Ver el detalle de ${texto}`,
      onclick: () => abrirDetalleParche({ tipo: "champion", id, nombre: texto }) }, avatar(id, texto, 26), h("span", { text: texto }));
  }

  function pintarGrupoParche(g, mapa, anidado) {
    const lineas = [];
    let lista = null;
    for (const l of g.lineas) {
      if (l.tipo === "li") {
        if (!lista) { lista = h("ul", { class: "cambio-lista" }); lineas.push(lista); }
        lista.append(h("li", { class: l.nivel ? "anidada" : null }, textoCambio(l.texto)));
        continue;
      }
      lista = null;
      lineas.push(l.tipo === "sub" ? subtituloParche(l.texto, mapa)
        : h("p", { class: l.tipo === "cita" ? "cambio-contexto" : "cambio-p" }, textoCambio(l.texto)));
    }
    return h("div", { class: "cambio-grupo" + (anidado ? " anidado" : "") },
      g.titulo ? h("h4", { class: "cambio-grupo-titulo" }, iconoParche(g.icono, g.titulo, 22), h("span", { text: g.titulo })) : null,
      lineas);
  }

  // Una sección de "Más novedades" (Arena, ARAM, errores…). Las habilidades que siguen al nombre
  // de un campeón van sangradas debajo de él; los títulos sin texto ("Campeones", "Objetos") son rótulos.
  function pintarSeccionOtra(s, mapa) {
    const hijos = [];
    for (const b of s.bloques) {
      if (b.titulo) hijos.push(h("h4", { class: "parche-bloque-titulo", text: b.titulo }));
      if (b.contexto) hijos.push(h("p", { class: "cambio-contexto", text: b.contexto }));
      let enEntidad = false;
      for (const g of b.grupos) {
        const esEntidad = g.lineas.length > 0 && g.lineas[0].tipo === "sub";
        if (esEntidad) enEntidad = true;
        else if (!g.icono) enEntidad = false;
        if (g.titulo && !g.lineas.length) { hijos.push(h("h4", { class: "parche-categoria", text: g.titulo })); continue; }
        hijos.push(pintarGrupoParche(g, mapa, enEntidad && !esEntidad));
      }
    }
    return h("details", { class: "tarjeta parche-seccion" }, h("summary", { text: s.titulo }), h("div", { class: "parche-seccion-cuerpo" }, hijos));
  }

  // Tarjeta de un campeón u objeto con cambios: todas iguales de alto. Muestra qué cambia; los valores, en el detalle.
  function tarjetaCambio(b, meta, tipo) {
    const id = b.icono && b.icono.id;
    const chips = tipo === "champion" ? lineasDe(meta, id).filter((c) => c.rol == null || c.rol >= 0.15).map(chipTier) : [];
    const grupos = b.grupos.filter((g) => g.titulo || g.lineas.length);
    const MAX = 3;
    // Toda la tarjeta se puede pulsar; el botón del nombre es para el teclado (su clic sube hasta la tarjeta).
    return h("article", { class: "tarjeta cambio", onclick: () => abrirDetalleParche({ tipo, id, nombre: b.titulo }) },
      h("div", { class: "cambio-cab" },
        iconoParche(b.icono, b.titulo, 48),
        h("div", { class: "cambio-cab-texto" },
          h("h4", null, h("button", { type: "button", class: "cambio-abrir", "aria-haspopup": "dialog", text: b.titulo || "" })),
          chips.length ? h("div", { class: "cambio-tiers" }, chips) : null),
        h("span", { class: "cambio-chevron", "aria-hidden": "true", text: "›" })),
      h("p", { class: "cambio-resumen", text: b.contexto || "" }),
      h("ul", { class: "cambio-habilidades" },
        grupos.slice(0, MAX).map((g) => {
          const atributos = atributosGrupo(g);
          return h("li", null, iconoParche(g.icono, g.titulo, 24),
            h("div", { class: "cambio-hab-texto" },
              h("span", { class: "cambio-hab-nombre", text: g.titulo || "Cambios" }),
              atributos ? h("span", { class: "cambio-hab-atributos", title: atributos, text: atributos }) : null));
        }),
        grupos.length > MAX ? h("li", { class: "cambio-mas texto-2", text: `y ${grupos.length - MAX} más` }) : null));
  }

  function pintarCambios(seccion, titulo, tipo, meta) {
    return h("section", { class: "parche-bloque-seccion" },
      tituloSeccionParche(titulo, seccion.bloques.length, "Pulsa una tarjeta para ver todos los valores"),
      h("div", { class: "cambios-rejilla" }, seccion.bloques.map((b) => tarjetaCambio(b, meta, (b.icono && b.icono.tipo) || tipo))));
  }

  function pintarResumenParche(breve, imagen) {
    const textos = breve ? breve.bloques.flatMap((b) => b.grupos.flatMap((g) => g.lineas.map((l) => l.texto))) : [];
    return h("details", { class: "tarjeta parche-seccion" },
      h("summary", { text: "Resumen en imagen de Riot" }),
      h("div", { class: "parche-seccion-cuerpo" },
        imagen ? h("a", { href: "#", "data-enlace": imagen, title: "Abrir la imagen en grande en el navegador" },
          h("img", { class: "parche-imagen", src: imagen, alt: "Resumen del parche de Riot: campeones y objetos con mejoras y nerfs", loading: "lazy" })) : null,
        textos.map((t) => h("p", { class: "cambio-p", text: t }))));
  }

  // ---- detalle de un campeón u objeto (ventana)
  function abrirDetalleParche(sel) {
    S.detalleParche = sel;
    pintarDetalleParche();
    const dlg = $("#dlg-parche");
    if (!dlg.open) dlg.showModal();
    $("#dlg-parche .dialogo-cuerpo").scrollTop = 0;
  }

  // Lo que se dice de un campeón u objeto en las otras secciones (Arena, ARAM…), buscándolo por su nombre.
  function cambiosEnModos(nombres) {
    const r = [];
    for (const s of seccionesParche()) {
      if (SECCIONES_PROPIAS.has(s.id)) continue;
      const grupos = [];
      for (const b of s.bloques) {
        let dentro = false;
        for (const g of b.grupos) {
          const primera = g.lineas[0];
          if (primera && primera.tipo === "sub") {
            dentro = nombres.has(norm(sinAclaracion(primera.texto)));
            if (dentro && g.lineas.length > 1) grupos.push({ ...g, lineas: g.lineas.slice(1) });
            continue;
          }
          if (!g.icono) dentro = false;  // un rótulo o un grupo sin habilidad cierra lo del campeón
          if (dentro) grupos.push(g);
        }
      }
      if (grupos.length) r.push({ titulo: s.titulo, grupos });
    }
    return r;
  }

  // Un cambio "Atributo: antes ⇒ después" en dos filas, Antes y Ahora, para leerlo de un vistazo.
  function grupoDetalle(g) {
    const filas = [];
    for (const l of g.lineas) {
      if (l.tipo === "cita") { filas.push(h("p", { class: "detalle-nota", text: l.texto })); continue; }
      if (l.tipo === "sub") { filas.push(h("p", { class: "cambio-sub", text: l.texto })); continue; }
      const i = l.texto.indexOf("⇒");
      if (i < 0) { filas.push(h("p", { class: "detalle-linea" + (l.nivel ? " anidada" : ""), text: l.texto })); continue; }
      const antes = l.texto.slice(0, i).trim();
      const j = antes.indexOf(": ");
      filas.push(h("div", { class: "detalle-cambio" + (l.nivel ? " anidada" : "") },
        j > 0 ? h("div", { class: "detalle-atributo", text: antes.slice(0, j).replace(/:+$/, "") }) : null,
        h("div", { class: "detalle-valores" },
          h("span", { class: "detalle-rotulo", text: "Antes" }), h("span", { class: "cambio-antes", text: j > 0 ? antes.slice(j + 2) : antes }),
          h("span", { class: "detalle-rotulo", text: "Ahora" }), h("span", { class: "cambio-despues", text: l.texto.slice(i + 1).trim() }))));
    }
    return h("div", { class: "detalle-grupo" + (g.titulo ? "" : " sin-titulo") },
      g.titulo ? h("h4", { class: "detalle-grupo-titulo" }, iconoParche(g.icono, g.titulo, 30), h("span", { text: g.titulo })) : null,
      filas);
  }

  function pintarDetalleParche() {
    const sel = S.detalleParche;
    if (!sel) return;
    const P = S.parche || {};
    const d = P.datos || {};
    const n = d.notas;
    const version = n ? n.version : "";
    const esCampeon = sel.tipo === "champion";
    const seccion = seccionParche(esCampeon ? "patch-champions" : "patch-items");
    const bloque = seccion ? seccion.bloques.find((b) => (sel.id && b.icono && b.icono.id === sel.id)
      || norm(sinAclaracion(b.titulo)) === norm(sinAclaracion(sel.nombre))) : null;
    const lineas = esCampeon ? lineasDe(d.meta, sel.id) : [];
    const nombre = (lineas[0] && lineas[0].nombre) || (bloque && bloque.titulo) || sel.nombre;
    const nombres = new Set([sel.nombre, nombre, bloque && bloque.titulo].filter(Boolean).map((x) => norm(sinAclaracion(x))));
    const modos = cambiosEnModos(nombres);
    const icono = sel.id ? { tipo: sel.tipo, id: sel.id } : bloque && bloque.icono;

    const sub = [];
    if (!esCampeon) sub.push("Objeto");
    if (lineas.length) {
      const p = lineas[0];
      sub.push(`Se juega sobre todo en ${p.nombreLinea}` + (p.rol != null ? ` (${pct(p.rol)} de sus partidas)` : ""));
    }
    if (bloque) sub.push(`Tiene cambios en la versión ${version}`);
    else if (modos.length) sub.push(`Sin cambios de balance en la versión ${version}; sí en ${modos.map((m) => m.titulo).join(" y ")}`);
    else sub.push(`Sin cambios en la versión ${version}`);

    const partes = [h("header", { class: "detalle-p-cab" },
      iconoParche(icono, nombre, 64),
      h("div", { class: "detalle-p-nombre" },
        h("h2", { id: "parche-detalle-titulo", text: nombre }),
        h("p", { class: "texto-2", text: sub.join(" · ") })),
      h("button", { type: "button", class: "boton-icono", "aria-label": "Cerrar", title: "Cerrar (Esc)",
        onclick: () => $("#dlg-parche").close(), text: "✕" }))];

    if (esCampeon && P.opgg && d.meta) {
      partes.push(h("section", { class: "detalle-p-seccion" },
        h("h3", { text: "En cada línea, según OP.GG" }),
        lineas.length ? h("div", { class: "tabla-desplazable" }, h("table", { class: "tabla" },
          h("thead", null, h("tr", null,
            h("th", { text: "Línea" }), h("th", { text: "Tier" }), h("th", { class: "num", text: "Puesto" }),
            h("th", { class: "num", text: "Victorias" }), h("th", { class: "num", text: "Elección" }), h("th", { class: "num", text: "Baneo" }),
            h("th", { class: "num", title: "Qué parte de sus partidas se juegan en esta línea", text: "Partidas aquí" }),
            h("th", { class: "num", title: "Su puesto en esta línea comparado con el del parche anterior", text: "Vs. anterior" }))),
          h("tbody", null, lineas.map((c) => h("tr", null,
            h("td", { class: "fuerte", text: c.nombreLinea }),
            h("td", null, h("span", { class: `tier tier-${c.tier}`, text: `${c.tier} · ${TIERS[c.tier] || "?"}` })),
            h("td", { class: "num" }, String(c.puesto), h("span", { class: "texto-2", text: ` de ${c.total}` })),
            h("td", { class: "num", text: pct(c.victorias) }),
            h("td", { class: "num", text: pct(c.eleccion) }),
            h("td", { class: "num", text: pct(c.baneo) }),
            h("td", { class: "num", text: pct(c.rol) }),
            h("td", { class: "num" }, vsAnterior(c)))))))
          : h("p", { class: "texto-2", text: "OP.GG no lo tiene entre los campeones de ninguna línea en esta versión." })));
    }

    partes.push(h("section", { class: "detalle-p-seccion" },
      h("h3", { text: version ? `Cambios en la versión ${version}` : "Cambios" }),
      bloque
        ? [bloque.contexto ? h("p", { class: "detalle-contexto", text: bloque.contexto }) : null, bloque.grupos.map(grupoDetalle)]
        : h("p", { class: "texto-2", text: modos.length
          ? `No tiene cambios generales en esta versión. Abajo está lo que cambia solo en ${modos.map((m) => m.titulo).join(" y ")}.`
          : esCampeon ? "Riot no le hizo cambios de balance en esta versión." : "Riot no le hizo cambios en esta versión." })));
    for (const m of modos) {
      partes.push(h("section", { class: "detalle-p-seccion" }, h("h3", { text: `En ${m.titulo}` }), m.grupos.map(grupoDetalle)));
    }
    partes.push(h("footer", { class: "detalle-p-pie texto-2" },
      h("span", { text: "Cambios: notas oficiales de Riot Games." + (esCampeon && P.opgg ? " Líneas: OP.GG (no son de Riot)." : "") }),
      n ? h("a", { href: "#", "data-enlace": n.url, text: "Notas completas en la web de Riot ↗" }) : null));
    $("#dlg-parche .dialogo-cuerpo").replaceChildren(...partes);
  }

  async function actualizarParche() {
    const r = await api().actualizar_parche();
    if (!r.ok && r.error && !(S.parche && S.parche.datos)) agregarAviso(r.error, "error");
  }

  // ---------------------------------------------------------------- chat
  const chatCont = () => $("#chat-mensajes");
  const pegadoAlFinal = (c) => c.scrollHeight - c.scrollTop - c.clientHeight < 80;

  function agregarAlChat(nodo) {
    const c = chatCont();
    const pegado = pegadoAlFinal(c);
    c.append(nodo);
    if (pegado) c.scrollTop = c.scrollHeight;
    return nodo;
  }

  // Markdown mínimo y seguro: párrafos, listas con "- " y **negrita**.
  function pintarMd(texto, cont) {
    cont.replaceChildren();
    let lista = null;
    const enLinea = (t) => t.split(/\*\*(.+?)\*\*/g).map((parte, i) => (i % 2 ? h("strong", { text: parte }) : document.createTextNode(parte)));
    for (const linea of texto.split("\n")) {
      const t = linea.trim();
      if (!t || /^(?:-{3,}|\*{3,}|_{3,})$/.test(t)) { lista = null; continue; }  // vacías y separadores
      const titulo = t.match(/^#{1,6}\s+(.*)$/);  // los modelos pequeños a veces ponen encabezados
      if (titulo) {
        lista = null;
        cont.append(h("p", null, h("strong", { text: titulo[1].replace(/\*\*/g, "") })));
        continue;
      }
      // Viñetas con -, • o *, y listas numeradas; también anidadas (se muestran en un solo nivel).
      const m = t.match(/^(?:[-•*+]|\d+[.)])\s+(.*)$/);
      if (m) {
        if (!lista) { lista = h("ul"); cont.append(lista); }
        lista.append(h("li", null, enLinea(m[1])));
      } else {
        lista = null;
        cont.append(h("p", null, enLinea(t)));
      }
    }
  }

  function burbujaCoach() {
    const cuerpo = h("div", { class: "burbuja md" });
    agregarAlChat(h("div", { class: "msg msg-coach" }, cuerpo));
    return cuerpo;
  }

  function agregarAviso(texto, nivel = "info", accion = null) {
    agregarAlChat(h("div", { class: "msg-aviso " + nivel, role: nivel === "error" ? "alert" : null },
      nivel === "error" ? h("span", { class: "icono-error", "aria-hidden": "true", text: "⚠" }) : null,
      h("span", { text: texto }),
      accion ? h("button", { class: "boton-texto", onclick: accion.fn, text: accion.texto }) : null));
  }

  const agregarDivisor = (texto) => agregarAlChat(h("div", { class: "msg-divisor", text: texto }));

  function partirConsejo(texto) {
    const r = { ahora: null, opciones: [], compra: null, ojo: null, otros: [] };
    for (const linea of texto.split("\n")) {
      // Tolera lo que a veces añaden los modelos pequeños: viñetas, negritas y "OPCIONES: A) ..." en una línea.
      const t = linea.trim().replace(/\*\*/g, "").replace(/^[-•*]\s+/, "").replace(/^OPCIONES:?\s*/i, "");
      let m;
      if (!t) continue;
      if ((m = t.match(/^AHORA:\s*(.*)$/i))) r.ahora = m[1];
      else if ((m = t.match(/^\(?([A-D])[).:]\s*(.*)$/))) r.opciones.push([m[1], m[2]]);
      else if ((m = t.match(/^COMPRA:\s*(.*)$/i))) r.compra = m[1];
      else if ((m = t.match(/^OJO:\s*(.*)$/i))) r.ojo = m[1];
      else r.otros.push(t);
    }
    return r;
  }

  function agregarConsejo(c) {
    const p = partirConsejo(c.texto);
    const cab = h("div", { class: "consejo-cab", text: `Consejo automático · ${c.minuto} · ${c.motivo}` });
    let cuerpo;
    if (!p.ahora) {
      cuerpo = h("div", { class: "md" });
      pintarMd(c.texto, cuerpo);
    } else {
      const opcion = (texto) => {
        const i = texto.indexOf(" - ");
        return i > 0 ? [h("strong", { text: texto.slice(0, i) }), ` — ${texto.slice(i + 3)}`] : texto;
      };
      cuerpo = h("div", null,
        h("div", { class: "consejo-ahora", text: p.ahora }),
        p.opciones.length ? h("ul", { class: "consejo-opciones" }, p.opciones.map(([l, t]) =>
          h("li", null, h("span", { class: "consejo-letra", text: l }), h("span", null, opcion(t))))) : null,
        p.compra ? h("div", { class: "consejo-linea" }, h("span", { class: "rotulo", text: "Compra: " }), p.compra) : null,
        p.ojo ? h("div", { class: "consejo-linea" }, h("span", { class: "rotulo", text: "Ojo: " }), p.ojo) : null,
        p.otros.map((t) => h("div", { class: "consejo-linea", text: t })));
    }
    agregarAlChat(h("div", { class: "consejo" }, cab, cuerpo));
  }

  function bienvenida() {
    pintarMd("¡Hola! Soy tu coach. Mientras juegas te muestro tus estadísticas y, con el **coach automático** encendido, te doy opciones al empezar, cada minuto, cuando mueres y cuando cae un objetivo.\n\nPregúntame lo que quieras: qué comprar, cómo jugar tu línea o qué mejorar después de la partida.", burbujaCoach());
    avisoMotor();
  }

  // Avisa en el chat si la IA elegida todavía no está lista (falta la key, Ollama o el modelo).
  async function avisoMotor() {
    if (!esLocal()) {
      if (!S.apiKey.origen) {
        agregarAviso("Para chatear y recibir consejos con Claude necesito tu API key de Anthropic, o puedes usar la IA local gratuita. Las estadísticas funcionan sin ninguna.", "error",
          { texto: "Configurarlo", fn: () => abrirAjustes("ia") });
      }
      return;
    }
    S.local = await api().estado_local();
    const m = S.ajustes.modelo_local;
    if (!S.local.ok) agregarAviso(S.local.error + " Las estadísticas funcionan sin él.", "error", { texto: "Configurarlo", fn: () => abrirAjustes("ia") });
    else if (!modeloInstalado(m)) agregarAviso(`Ollama está abierto, pero falta descargar el modelo ${m} (una sola vez).`, "error", { texto: "Descargarlo", fn: () => abrirAjustes("ia") });
  }

  const esLocal = () => S.ajustes && S.ajustes.proveedor === "local";
  const accionAjustes = (texto) => (/API key|Ollama|ollama pull|modelo local|descargar el modelo/i.test(texto)
    ? { texto: "Abrir Ajustes", fn: () => abrirAjustes("ia") } : null);

  function renderIA() {
    const b = $("#ia-actual");
    if (esLocal()) b.textContent = `IA local · ${S.ajustes.modelo_local}`;
    else b.textContent = `Claude · ${(S.modelos.find((m) => m.id === S.ajustes.modelo) || { nombre: S.ajustes.modelo }).nombre.replace(/ \(.*\)$/, "").replace(/^Claude /, "")}`;
  }

  function setOcupado(ocupado) {
    S.chatOcupado = ocupado;
    $("#chat-enviar").disabled = ocupado;
    for (const b of document.querySelectorAll(".chip")) b.disabled = ocupado;
  }

  async function enviarChat(texto) {
    texto = (texto || "").trim();
    if (!texto || S.chatOcupado) return;
    agregarAlChat(h("div", { class: "msg msg-yo" }, h("div", { class: "burbuja", text: texto })));
    chatCont().scrollTop = chatCont().scrollHeight;
    $("#chat-input").value = "";
    setOcupado(true);
    try {
      const r = await api().enviar_chat(texto);
      if (!r.ok && !r.mostrado) agregarAviso(r.error, "error", accionAjustes(r.error));
    } catch (e) {
      agregarAviso(`No pude enviar el mensaje: ${e}`, "error");
    } finally {
      setOcupado(false);
      $("#chat-input").focus();
    }
  }

  // ---------------------------------------------------------------- acciones
  async function cargarEjemplo() {
    const r = await api().cargar_ejemplo();
    if (!r.ok) agregarAviso(r.error, "error");
  }
  async function cargarArchivo() {
    const r = await api().cargar_archivo();
    if (!r.ok && !r.cancelado) agregarAviso(r.error, "error");
  }
  const salirDemo = () => api().salir_demo();

  async function generarWin() {
    // En la selección de campeones, Python las pide para la selección (y avisa con el evento "seleccion").
    const sel = enSeleccion();
    if (sel) S.seleccion = { ...S.seleccion, win_cargando: true, win_error: null };
    else { S.winError = null; S.winCargando = true; }
    renderWin();
    if (sel) renderPartida();
    const r = await api().generar_win_conditions();
    if (!r.ok) {
      if (sel) S.seleccion = { ...S.seleccion, win_cargando: false, win_error: r.error };
      else { S.winCargando = false; S.winError = r.error; }
      renderWin();
      if (sel) renderPartida();
    }
  }

  async function reanudarCoach() {
    S.ajustes = await api().guardar_ajustes({});
    S.coachPausado = null;
    renderPartida();
  }

  async function cambiarAjuste(cambios) {
    S.ajustes = await api().guardar_ajustes(cambios);
    S.coachPausado = null;
    sincronizarInterruptores();
    renderIA();
    renderPartida();
  }

  function sincronizarInterruptores() {
    $("#sw-coach").checked = !!S.ajustes.coach_auto;
    $("#sw-voz").checked = !!S.ajustes.voz;
  }

  function cambiarTab(id) {
    S.tab = id;
    for (const b of document.querySelectorAll('.pestanas [role="tab"]')) {
      const sel = b.dataset.tab === id;
      b.setAttribute("aria-selected", String(sel));
      b.tabIndex = sel ? 0 : -1;
    }
    for (const p of document.querySelectorAll('.paneles > [role="tabpanel"]')) p.hidden = p.id !== `tab-${id}`;
    ocultarTooltip();
    if (id === "partida") renderPartida();
  }

  // ---------------------------------------------------------------- ajustes
  function textoEstadoKey() {
    const o = S.apiKey.origen;
    const el = $("#key-estado");
    if (o === "entorno") el.textContent = "✓ Usando la variable de entorno ANTHROPIC_API_KEY de Windows (tiene prioridad sobre una guardada aquí).";
    else if (o === "guardada") el.textContent = "✓ API key guardada en el Administrador de credenciales de Windows.";
    else el.textContent = "Sin API key: las estadísticas funcionan, pero el chat, los consejos y las win conditions no.";
    $("#key-borrar").hidden = o !== "guardada";
  }

  const modeloInstalado = (m) => !!S.local && S.local.ok
    && (S.local.instalados.includes(m) || (!m.includes(":") && S.local.instalados.includes(`${m}:latest`)));
  const proveedorElegido = () => (document.querySelector('input[name="proveedor"]:checked') || { value: "local" }).value;

  function mostrarGruposIA() {
    const local = proveedorElegido() === "local";
    $("#grupo-local").hidden = !local;
    $("#grupo-claude").hidden = local;
    if (local) {
      textoEstadoLocal();  // lo último que se sabe, mientras se vuelve a comprobar
      comprobarLocal();
    }
  }

  function llenarModelosLocales(actual) {
    const sel = $("#aj-modelo-local");
    const ids = S.modelosLocales.map((m) => m.id);
    // Los recomendados primero; después cualquier otro modelo que ya tengas en Ollama.
    const otros = ((S.local && S.local.instalados) || []).filter((m) => !ids.includes(m) && !ids.includes(m.replace(/:latest$/, "")));
    sel.replaceChildren(
      ...S.modelosLocales.map((m) => h("option", { value: m.id, text: m.nombre })),
      ...otros.map((m) => h("option", { value: m, text: `${m} (ya descargado)` })));
    if (actual && ![...sel.options].some((o) => o.value === actual)) sel.append(h("option", { value: actual, text: actual }));
    if (actual) sel.value = actual;
  }

  async function comprobarLocal() {
    const elegido = $("#aj-modelo-local").value;
    S.local = await api().estado_local();
    llenarModelosLocales(elegido || S.ajustes.modelo_local);
    textoEstadoLocal();
    resumirAjustes();
  }

  function textoEstadoLocal() {
    const el = $("#local-estado");
    const m = $("#aj-modelo-local").value;
    const descargar = $("#local-descargar");
    if (!S.local) {
      el.className = "key-estado";
      el.textContent = "Buscando Ollama…";
      descargar.hidden = true;
    } else if (!S.local.ok) {
      el.className = "key-estado error";
      el.textContent = "✗ " + S.local.error;
      descargar.hidden = true;
    } else if (modeloInstalado(m)) {
      el.className = "key-estado ok";
      el.textContent = `✓ Ollama está abierto y ${m} está descargado: listo para usar.`;
      descargar.hidden = true;
    } else {
      el.className = "key-estado";
      el.textContent = `Ollama está abierto. Falta descargar ${m} (una sola vez).`;
      descargar.hidden = false;
    }
    descargar.disabled = S.descargando;
  }

  async function descargarModelo() {
    const m = $("#aj-modelo-local").value;
    S.descargando = true;
    textoEstadoLocal();
    $("#local-progreso").hidden = false;
    $("#local-barra").removeAttribute("value");
    $("#local-progreso-texto").textContent = `Empezando la descarga de ${m}…`;
    try {
      const r = await api().descargar_modelo(m);
      if (r.ok) {
        S.local = { ok: r.ok, instalados: r.instalados, error: r.error };
        $("#local-progreso-texto").textContent = `${m} descargado.`;
        $("#local-barra").value = 1;
        agregarAviso(`✓ ${m} descargado. Guarda los ajustes con ese modelo y el coach ya puede responder.`);
      } else {
        $("#local-progreso-texto").textContent = "✗ " + r.error;
      }
    } finally {
      S.descargando = false;
      llenarModelosLocales(m);
      textoEstadoLocal();
    }
  }

  const gb = (b) => `${nf1.format(b / 1e9)} GB`;
  const mb = (b) => `${nf.format(Math.round(b / 1e6))} MB`;

  // ---------------------------------------------------------------- voz
  function llenarVoces(elegida) {
    const sel = $("#aj-voz-id");
    const actual = elegida ?? sel.value;
    sel.replaceChildren(...S.voces.map((v) => h("option", {
      value: v.id,
      text: v.instalada ? v.nombre : `${v.nombre} (${v.mb} MB)`,
    })));
    if (S.voces.some((v) => v.id === actual)) sel.value = actual;
  }

  function mensajeVoz(texto, tipo = "") {
    const msg = $("#voz-mensaje");
    msg.className = tipo ? `mensaje ${tipo}` : "mensaje";
    msg.textContent = texto;
  }

  async function probarVoz() {
    if (S.probandoVoz) return;
    const vozId = $("#aj-voz-id").value;
    const voz = S.voces.find((v) => v.id === vozId);
    const boton = $("#voz-probar");
    S.probandoVoz = true;
    boton.disabled = true;
    if (voz && !voz.instalada) {
      mensajeVoz("");
      manejadores.voz_descarga({ voz: vozId, completado: 0, total: 0 });
    } else {
      mensajeVoz("Generando la frase de prueba…");
    }
    try {
      const r = await api().probar_voz(vozId, Number($("#aj-voz-velocidad").value), $("#aj-voz-largo").value);
      if (r.voces) { S.voces = r.voces; llenarVoces(vozId); }
      if (!r.ok) mensajeVoz(r.error, "error");
      else if (r.duracion == null) mensajeVoz("Leyendo con la voz de Windows.", "ok");
      else mensajeVoz(`Dura ${nf.format(Math.round(r.duracion))} s y se generó en ${nf1.format(r.generacion)} s. Si te gusta, pulsa Guardar.`, "ok");
    } catch (e) {
      mensajeVoz(String(e), "error");
    } finally {
      S.probandoVoz = false;
      boton.disabled = false;
    }
  }

  // ---------------------------------------------------------------- ventana de Ajustes
  // Pestañas de la ventana. Un aviso la abre donde hace falta (FOCO_AJUSTES o el id de una pestaña); el engranaje,
  // en la última que miraste.
  const TABS_AJUSTES = ["ia", "coach", "voz", "historial", "parche"];
  const FOCO_AJUSTES = { perfil: ["historial", "#aj-perfil"], reporte: ["historial", "#aj-reporte-correo"] };

  function cambiarTabAjustes(id) {
    if (!TABS_AJUSTES.includes(id)) id = "ia";
    S.tabAjustes = id;
    for (const b of document.querySelectorAll("#dlg-ajustes .aj-tab")) {
      const sel = b.dataset.aj === id;
      b.setAttribute("aria-selected", String(sel));
      b.tabIndex = sel ? 0 : -1;
    }
    for (const p of document.querySelectorAll("#dlg-ajustes .aj-panel")) p.hidden = p.id !== `aj-panel-${id}`;
    $("#aj-panel-titulo").textContent = $(`#aj-tab-${id} .aj-tab-nombre`).textContent;
    $("#aj-panel-desc").textContent = $(`#aj-panel-${id}`).dataset.desc || "";
    $("#dlg-ajustes .aj-paneles").scrollTop = 0;
  }

  // Lo que se guarda al pulsar Guardar; también dice si hay cambios sin guardar.
  function valoresAjustes() {
    return {
      reporte: $("#aj-reporte").checked,
      reporte_correo: $("#aj-reporte-correo").checked,
      proveedor: proveedorElegido(),
      modelo_local: $("#aj-modelo-local").value || S.ajustes.modelo_local,
      modelo: $("#aj-modelo").value,
      esfuerzo_chat: $("#aj-esfuerzo").value,
      nota: $("#aj-nota").value,
      coach_auto: $("#aj-coach").checked,
      intervalo: Number($("#aj-intervalo").value),
      voz: $("#aj-voz").checked,
      voz_build: $("#aj-voz-build").checked,
      voz_id: $("#aj-voz-id").value || S.ajustes.voz_id,
      voz_velocidad: Number($("#aj-voz-velocidad").value) || 1,
      voz_largo: $("#aj-voz-largo").value,
      win_auto: $("#aj-win").checked,
      meta_cs: Number($("#aj-meta").value) || 7,
      perfil_cliente: $("#aj-perfil").checked,
      seleccion: $("#aj-seleccion").checked,
      parche_opgg: $("#aj-parche-opgg").checked,
      parche_tarea: $("#aj-parche-tarea").checked,
    };
  }

  const textoOpcion = (sel) => (sel.selectedOptions[0] ? sel.selectedOptions[0].textContent : "");

  // El resumen bajo cada pestaña y el aviso de cambios sin guardar, según lo que muestra la ventana ahora.
  function resumirAjustes() {
    if (!S.ajustes) return;
    $("#aj-resumen-ia").textContent = proveedorElegido() === "local"
      ? `Local · ${$("#aj-modelo-local").value || S.ajustes.modelo_local}`
      : `Claude · ${textoOpcion($("#aj-modelo")).replace(/ \(.*\)$/, "").replace(/^Claude /, "")}`;

    const coach = $("#aj-coach").checked;
    const seg = Number($("#aj-intervalo").value);
    $("#aj-resumen-coach").textContent = coach
      ? `Automático · cada ${seg >= 120 && seg % 60 === 0 ? `${seg / 60} min` : `${seg} s`}`
      : "Solo cuando le preguntas";
    $("#fila-intervalo").classList.toggle("apagada", !coach);
    // La ayuda en la selección lee el cliente de LoL: sin la lectura del perfil no funciona.
    $("#fila-seleccion").classList.toggle("apagada", !$("#aj-perfil").checked);
    $("#seleccion-aviso").hidden = $("#aj-perfil").checked;

    const voz = textoOpcion($("#aj-voz-id")).replace(/ \(.*\)$/, "") || "Voz";
    const velocidad = $("#aj-voz-velocidad").value === "1" ? "" : ` · ${textoOpcion($("#aj-voz-velocidad"))}`;
    $("#aj-resumen-voz").textContent = $("#aj-voz").checked ? voz + velocidad : "Apagada";

    const historial = [];
    if ($("#aj-perfil").checked) historial.push("Perfil");
    if ($("#aj-reporte").checked) historial.push($("#aj-reporte-correo").checked ? "Reporte por correo" : "Reporte");
    $("#aj-resumen-historial").textContent = historial.join(" · ") || "Apagado";

    const parche = [];
    if ($("#aj-parche-opgg").checked) parche.push("OP.GG");
    if ($("#aj-parche-tarea").checked) parche.push("Cada día");
    $("#aj-resumen-parche").textContent = parche.join(" · ") || "Solo las notas de Riot";

    const cambiado = S.firmaAjustes != null && JSON.stringify(valoresAjustes()) !== S.firmaAjustes;
    const pie = $("#aj-pie-estado");
    pie.classList.toggle("cambiado", cambiado);
    pie.textContent = cambiado ? "Hay cambios sin guardar" : "Los cambios se aplican al pulsar Guardar.";
  }

  function abrirAjustes(foco) {
    const a = S.ajustes;
    $("#aj-perfil").checked = a.perfil_cliente;
    for (const r of document.querySelectorAll('input[name="proveedor"]')) r.checked = r.value === a.proveedor;
    llenarModelosLocales(a.modelo_local);
    if (!S.descargando) $("#local-progreso").hidden = true;
    mostrarGruposIA();
    const sel = $("#aj-modelo");
    sel.replaceChildren(...S.modelos.map((m) => h("option", { value: m.id, text: m.nombre })));
    if (!S.modelos.some((m) => m.id === a.modelo)) sel.append(h("option", { value: a.modelo, text: a.modelo }));
    sel.value = a.modelo;
    $("#aj-esfuerzo").value = ["low", "medium", "high"].includes(a.esfuerzo_chat) ? a.esfuerzo_chat : "medium";
    $("#aj-nota").value = a.nota || "";
    $("#aj-coach").checked = a.coach_auto;
    const intervalo = $("#aj-intervalo");
    if (![...intervalo.options].some((o) => Number(o.value) === a.intervalo)) intervalo.append(h("option", { value: a.intervalo, text: `Cada ${a.intervalo} segundos` }));
    intervalo.value = String(a.intervalo);
    $("#aj-voz").checked = a.voz;
    $("#aj-voz-build").checked = a.voz_build !== false;
    llenarVoces(a.voz_id);
    $("#aj-voz-velocidad").value = String(a.voz_velocidad);
    $("#aj-voz-largo").value = a.voz_largo || "media";
    if (!S.probandoVoz) mensajeVoz("");
    $("#aj-win").checked = a.win_auto;
    $("#aj-seleccion").checked = a.seleccion;
    $("#aj-meta").value = a.meta_cs;
    $("#key-input").value = "";
    $("#key-mensaje").textContent = "";
    $("#key-mensaje").className = "mensaje";
    textoEstadoKey();
    $("#aj-reporte").checked = a.reporte;
    $("#aj-reporte-correo").checked = a.reporte_correo;
    $("#correo-input").value = (S.correo && S.correo.correo) || a.correo || "";
    $("#correo-clave").value = "";
    mensajeCorreo("");
    textoEstadoCorreo();
    $("#aj-parche-opgg").checked = a.parche_opgg;
    $("#aj-parche-tarea").checked = a.parche_tarea;
    textoEstadoTarea();
    // Con el engranaje (que pasa el evento del clic) se abre en la última pestaña que miraste.
    const [tab, campo] = FOCO_AJUSTES[foco] || [typeof foco === "string" ? foco : S.tabAjustes, null];
    cambiarTabAjustes(tab);
    S.firmaAjustes = JSON.stringify(valoresAjustes());
    resumirAjustes();
    $("#dlg-ajustes").showModal();
    $(campo || `#aj-tab-${S.tabAjustes}`).focus();
  }

  async function guardarAjustesDialogo() {
    const correoActivo = $("#aj-reporte").checked && $("#aj-reporte-correo").checked;
    // Si escribiste el correo o la contraseña sin pulsar «Guardar correo», se guarda ahora; si falla, la ventana
    // sigue abierta en esa pestaña, con el motivo.
    const correoEscrito = $("#correo-input").value.trim();
    if (correoActivo && ($("#correo-clave").value.trim() || (correoEscrito && correoEscrito !== ((S.correo && S.correo.correo) || "")))) {
      await guardarCorreo();
      if (!$("#correo-mensaje").classList.contains("ok")) {
        cambiarTabAjustes("historial");
        $("#correo-mensaje").scrollIntoView({ block: "center" });
        return;
      }
    }
    const antes = `${S.ajustes.proveedor}|${S.ajustes.modelo_local}|${S.ajustes.modelo}`;
    await cambiarAjuste(valoresAjustes());
    S.firmaAjustes = null;
    $("#dlg-ajustes").close();
    S.firmas.historial = null;
    renderHistorial();
    if (antes !== `${S.ajustes.proveedor}|${S.ajustes.modelo_local}|${S.ajustes.modelo}`) {
      agregarDivisor(`Ahora responde: ${$("#ia-actual").textContent}`);
      avisoMotor();
    }
    if (correoActivo && !correoListo()) {
      agregarAviso("Activaste el envío del reporte por correo, pero falta guardar tu correo y la contraseña de aplicación.", "error", accionCorreo());
    }
  }

  // Si la tarea programada diaria del parche está creada (la crea la app en segundo plano).
  function textoEstadoTarea() {
    const t = (S.parche && S.parche.tarea) || {};
    const el = $("#parche-tarea-estado");
    if (!t.pedida) el.textContent = t.activa ? "Quitando la tarea programada…" : "";
    else if (t.error) el.textContent = `⚠ No pude crear la tarea: ${t.error}`;
    else if (t.activa) el.textContent = `✓ Tarea programada creada: todos los días a las ${t.hora}.`;
    else el.textContent = t.activa === null ? "Revisando la tarea programada…" : "Creando la tarea programada…";
  }

  async function guardarKey() {
    const msg = $("#key-mensaje");
    const boton = $("#key-guardar");
    boton.disabled = true;
    msg.className = "mensaje";
    msg.textContent = "Comprobando la API key…";
    try {
      const r = await api().guardar_api_key($("#key-input").value);
      if (r.ok) {
        S.apiKey = r.api_key;
        S.coachPausado = null;
        $("#key-input").value = "";
        msg.className = "mensaje ok";
        msg.textContent = r.aviso || "API key guardada y comprobada.";
        textoEstadoKey();
      } else {
        msg.className = "mensaje error";
        msg.textContent = r.error;
      }
    } finally {
      boton.disabled = false;
    }
  }

  async function borrarKey() {
    S.apiKey = await api().borrar_api_key();
    $("#key-mensaje").className = "mensaje";
    $("#key-mensaje").textContent = "API key quitada del Administrador de credenciales.";
    textoEstadoKey();
  }

  // ---------------------------------------------------------------- reporte y correo
  const correoListo = () => !!(S.correo && S.correo.correo && S.correo.clave);

  function mensajeCorreo(texto, tipo = "") {
    const msg = $("#correo-mensaje");
    msg.className = tipo ? `mensaje ${tipo}` : "mensaje";
    msg.textContent = texto;
  }

  function textoEstadoCorreo() {
    const c = S.correo || {};
    const el = $("#correo-estado");
    if (!c.puede_guardar) {
      el.className = "key-estado error";
      el.textContent = "✗ No encuentro el Administrador de credenciales de Windows (falta keyring), así que no puedo guardar la contraseña.";
    } else if (correoListo()) {
      el.className = "key-estado ok";
      el.textContent = `✓ Los reportes se envían a ${c.correo}. La contraseña de aplicación está en el Administrador de credenciales de Windows.`;
    } else if (c.correo) {
      el.className = "key-estado";
      el.textContent = `Falta la contraseña de aplicación de ${c.correo}.`;
    } else {
      el.className = "key-estado";
      el.textContent = "";
    }
    $("#correo-borrar").hidden = !c.clave;
    $("#correo-probar").hidden = !correoListo();
    $("#correo-guardar").disabled = !c.puede_guardar;
    $("#correo-clave").placeholder = c.clave ? "Ya está guardada" : "16 letras";
    mostrarBloqueReporte();
  }

  function mostrarBloqueReporte() {
    const reporte = $("#aj-reporte").checked;
    const correoActivo = reporte && $("#aj-reporte-correo").checked;
    $("#reporte-bloque").hidden = !reporte;
    $("#correo-bloque").hidden = !correoActivo;
    if (!correoActivo) mensajeCorreo("");
  }

  async function guardarCorreo() {
    const boton = $("#correo-guardar");
    boton.disabled = true;
    mensajeCorreo("Comprobando con tu servidor de correo…");
    try {
      const r = await api().guardar_correo($("#correo-input").value, $("#correo-clave").value);
      if (r.ok) {
        S.correo = r.estado;
        $("#correo-clave").value = "";
        mensajeCorreo("Correo guardado y comprobado. Pulsa «Enviar correo de prueba» para ver cómo llega.", "ok");
      } else {
        mensajeCorreo(r.error, "error");
      }
    } catch (e) {
      mensajeCorreo(String(e), "error");
    } finally {
      boton.disabled = false;
      textoEstadoCorreo();
    }
  }

  async function borrarCorreo() {
    S.correo = await api().borrar_correo();
    mensajeCorreo("Contraseña quitada del Administrador de credenciales. Ya no se enviarán reportes por correo.");
    textoEstadoCorreo();
  }

  async function probarCorreo() {
    const boton = $("#correo-probar");
    boton.disabled = true;
    mensajeCorreo("Enviando…");
    try {
      const r = await api().probar_correo();
      if (!r.ok) mensajeCorreo(r.error, "error");
      else if (r.ultimo) mensajeCorreo(`Te envié el reporte de tu última partida a ${r.correo}. Si no lo ves, mira en Spam.`, "ok");
      else mensajeCorreo(`Te envié un correo de prueba a ${r.correo}. Si no lo ves, mira en Spam.`, "ok");
    } catch (e) {
      mensajeCorreo(String(e), "error");
    } finally {
      boton.disabled = false;
    }
  }

  async function abrirReporte(id) {
    const r = await api().abrir_reporte(id);
    if (!r.ok) agregarAviso(r.error, "error");
  }

  async function enviarReporte(id, boton) {
    if (boton) boton.disabled = true;
    try {
      const r = await api().enviar_reporte(id);
      if (r.ok) agregarAviso(`✓ Reporte enviado a ${r.correo}.`);
      else agregarAviso(`No pude enviar el reporte: ${r.error}`, "error", accionCorreo());
    } finally {
      if (boton) boton.disabled = false;
    }
  }

  async function reintentarReporte(id) {
    agregarAviso("Rehaciendo el análisis del reporte…");
    const r = await api().reintentar_reporte(id);
    if (r.ok) agregarAviso("✓ Reporte listo." + textoEnvio(r.envio), "info", { texto: "Ver reporte", fn: () => abrirReporte(id) });
    else agregarAviso(`El reporte sigue sin análisis: ${r.error}`, "error", { texto: "Ver reporte", fn: () => abrirReporte(id) });
  }

  const accionCorreo = () => ({ texto: "Abrir ajustes", fn: () => abrirAjustes("reporte") });
  const textoEnvio = (envio) => (!envio ? "" : envio.ok ? ` Lo envié a ${envio.correo}.` : ` No pude enviarlo por correo: ${envio.error}`);

  // ---------------------------------------------------------------- eventos de Python
  const manejadores = {
    partida(d) {
      S.partida = d;
      S.estado = d.estado;
      renderEstado();
      renderPartida();
      renderWin();
    },
    estado(d) {
      S.estado = d.estado;
      renderEstado();
      renderPartida();
      renderWin();
    },
    seleccion(d) {
      const antes = enSeleccion();
      S.seleccion = d;
      S.seleccionFin = d.activa && d.restante != null ? Date.now() + d.restante * 1000 : null;
      const ahora = enSeleccion();
      if (ahora && !antes) {
        // Empezó una selección: se muestra sola (salvo que estés en Ajustes) y el chat habla de la partida que viene.
        agregarDivisor(`Selección de campeones · ${d.cola}`);
        if (!$("#dlg-ajustes").open && S.tab !== "win") cambiarTab("partida");
      }
      renderEstado();
      renderPartida();
      renderWin();
    },
    partida_nueva(d) {
      S.consejos = [];
      S.win = null;
      S.winError = null;
      S.coachPausado = null;
      agregarDivisor(d.demo ? "Partida de prueba cargada" : `Nueva partida · ${d.minuto}`);
      renderWin();
    },
    fin_partida(d) {
      agregarAviso(`La partida terminó${d.resultado ? ` (${d.resultado})` : ""} y quedó guardada en el historial.`);
    },
    reporte(d) {
      const ver = { texto: "Ver reporte", fn: () => abrirReporte(d.id) };
      if (d.estado === "preparando") {
        agregarAviso("Preparando el reporte de la partida. Puede tardar unos minutos: espero a que el cliente de LoL sume la partida y después la analiza la IA.");
      } else if (d.estado === "error") {
        agregarAviso(d.error, "error");
      } else if (!d.analisis) {
        agregarAviso(`El reporte quedó guardado, pero sin el análisis de la IA: ${d.error_ia}${textoEnvio(d.envio)}`, "error",
          { texto: "Reintentar", fn: () => reintentarReporte(d.id) });
      } else if (d.envio && !d.envio.ok) {
        agregarAviso(`Reporte listo, pero no pude enviarlo por correo: ${d.envio.error}`, "error", ver);
      } else {
        agregarAviso("✓ Reporte de la partida listo." + textoEnvio(d.envio), "info", ver);
      }
    },
    consejo(c) {
      S.consejos.push(c);
      agregarConsejo(c);
    },
    aviso(a) {
      if (a.texto.startsWith("Coach automático en pausa")) {
        S.coachPausado = a.texto;
        S.firmas.banner = null;
        renderPartida();
      }
      agregarAviso(a.texto, a.nivel, accionAjustes(a.texto));
    },
    descarga(d) {
      const barra = $("#local-barra");
      if (d.total > 0) {
        barra.value = d.completado / d.total;
        $("#local-progreso-texto").textContent = `Descargando ${d.modelo}: ${gb(d.completado)} de ${gb(d.total)}`;
      } else {
        barra.removeAttribute("value");
        $("#local-progreso-texto").textContent = `${d.modelo}: ${d.estado}`;
      }
    },
    voz_descarga(d) {
      const caja = $("#voz-progreso");
      const voz = S.voces.find((v) => v.id === d.voz);
      const nombre = voz ? voz.nombre : d.voz;
      if (d.terminada) {
        caja.hidden = true;
        return;
      }
      caja.hidden = false;
      const barra = $("#voz-barra");
      if (d.total > 0) {
        barra.value = d.completado / d.total;
        $("#voz-progreso-texto").textContent = `Descargando la voz ${nombre}: ${mb(d.completado)} de ${mb(d.total)}`;
      } else {
        barra.removeAttribute("value");
        $("#voz-progreso-texto").textContent = `Descargando la voz ${nombre}…`;
      }
    },
    voces(lista) {
      S.voces = lista;
      if ($("#dlg-ajustes").open) { llenarVoces(); resumirAjustes(); }
    },
    win_cargando() {
      S.winCargando = true;
      S.winError = null;
      renderWin();
    },
    win(d) {
      S.win = d;
      S.winCargando = false;
      S.winError = null;
      renderWin();
    },
    win_error(d) {
      S.winCargando = false;
      S.winError = d.texto;
      renderWin();
    },
    historial(lista) {
      S.historial = lista;
      renderHistorial();
    },
    perfil(d) {
      S.perfil = d;
      renderHistorial();
      renderParche();  // la línea que se muestra primero sale de tus partidas
    },
    parche(d) {
      S.parche = d;
      renderParche();
      if ($("#dlg-ajustes").open) textoEstadoTarea();
    },
    ajustes(a) {
      S.ajustes = a;
    },
    ddragon(d) {
      S.ddv = d.version;
      renderPartida();
      renderWin();
      renderHistorial();
      renderParche();
    },
    chat_inicio(d) {
      const cuerpo = burbujaCoach();
      cuerpo.append(h("span", { class: "pensando", role: "status", "aria-label": "El coach está escribiendo" }, h("i"), h("i"), h("i")));
      streams.set(d.id, { cuerpo, texto: "" });
    },
    chat_delta(d) {
      const s = streams.get(d.id);
      if (!s) return;
      s.texto += d.texto;
      const c = chatCont();
      const pegado = pegadoAlFinal(c);
      pintarMd(s.texto, s.cuerpo);
      if (pegado) c.scrollTop = c.scrollHeight;
    },
    chat_fin(d) {
      const s = streams.get(d.id);
      if (!s) return;
      streams.delete(d.id);
      const c = chatCont();
      const pegado = pegadoAlFinal(c);
      if (d.error) {
        if (s.texto) pintarMd(s.texto, s.cuerpo); else s.cuerpo.replaceChildren();
        s.cuerpo.append(h("p", { class: "msg-error" }, h("span", { class: "icono-error", "aria-hidden": "true", text: "⚠ " }), d.error));
      } else {
        pintarMd(d.texto, s.cuerpo);
      }
      if (pegado) c.scrollTop = c.scrollHeight;
    },
  };

  window.lolcoach = {
    recibir(m) {
      const f = manejadores[m.tipo];
      if (!f) return;
      try { f(m.datos); } catch (e) {
        console.error("Error manejando", m.tipo, e);
        reportarError(`al mostrar el evento ${m.tipo}: ${e && e.stack ? e.stack : e}`);
      }
    },
  };

  // Los errores de la ventana también quedan en el log de la app (datos/lolcoach.log).
  function reportarError(texto) {
    try {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.registrar_error_interfaz) {
        window.pywebview.api.registrar_error_interfaz(String(texto).slice(0, 2000));
      }
    } catch (e) { /* sin log no se puede hacer nada más */ }
  }
  window.addEventListener("error", (ev) => reportarError(`${ev.message} (${ev.filename || "?"}:${ev.lineno || "?"})${ev.error && ev.error.stack ? "\n" + ev.error.stack : ""}`));
  window.addEventListener("unhandledrejection", (ev) => reportarError(`promesa sin manejar: ${ev.reason && ev.reason.stack ? ev.reason.stack : ev.reason}`));

  // ---------------------------------------------------------------- arranque
  function conectarControles() {
    for (const b of document.querySelectorAll('.pestanas [role="tab"]')) b.addEventListener("click", () => cambiarTab(b.dataset.tab));
    $(".pestanas").addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
      const tabs = [...document.querySelectorAll('.pestanas [role="tab"]')];
      const i = tabs.findIndex((t) => t.dataset.tab === S.tab);
      const sig = tabs[(i + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      cambiarTab(sig.dataset.tab);
      sig.focus();
    });
    $("#chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); enviarChat($("#chat-input").value); });
    $("#chat-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); enviarChat($("#chat-input").value); }
    });
    for (const b of document.querySelectorAll(".chip")) b.addEventListener("click", () => enviarChat(b.textContent));
    $("#btn-limpiar-chat").addEventListener("click", async () => {
      if (S.chatOcupado) return;
      await api().limpiar_chat();
      chatCont().replaceChildren();
      bienvenida();
    });
    $("#sw-coach").addEventListener("change", (ev) => cambiarAjuste({ coach_auto: ev.target.checked }));
    $("#sw-voz").addEventListener("change", (ev) => cambiarAjuste({ voz: ev.target.checked }));
    $("#btn-ajustes").addEventListener("click", abrirAjustes);
    $("#aj-cancelar").addEventListener("click", () => $("#dlg-ajustes").close());
    $("#aj-cerrar").addEventListener("click", () => $("#dlg-ajustes").close());
    for (const b of document.querySelectorAll("#dlg-ajustes .aj-tab")) b.addEventListener("click", () => cambiarTabAjustes(b.dataset.aj));
    $("#dlg-ajustes .aj-tabs").addEventListener("keydown", (ev) => {
      const tabs = [...document.querySelectorAll("#dlg-ajustes .aj-tab")];
      const i = tabs.findIndex((b) => b.dataset.aj === S.tabAjustes);
      const destino = { ArrowDown: i + 1, ArrowRight: i + 1, ArrowUp: i - 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[ev.key];
      if (destino === undefined) return;
      ev.preventDefault();
      const sig = tabs[(destino + tabs.length) % tabs.length];
      cambiarTabAjustes(sig.dataset.aj);
      sig.focus();
    });
    for (const tipo of ["input", "change"]) $("#dlg-ajustes").addEventListener(tipo, resumirAjustes);
    // Detalle de la pestaña Parche: se cierra con Esc, con la ✕ o pulsando fuera de la ventana.
    $("#dlg-parche").addEventListener("click", (ev) => { if (ev.target === ev.currentTarget) ev.currentTarget.close(); });
    $("#dlg-parche").addEventListener("close", () => { S.detalleParche = null; });
    $("#aj-guardar").addEventListener("click", guardarAjustesDialogo);
    $("#key-guardar").addEventListener("click", guardarKey);
    $("#key-input").addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); guardarKey(); } });
    $("#key-borrar").addEventListener("click", borrarKey);
    for (const r of document.querySelectorAll('input[name="proveedor"]')) r.addEventListener("change", mostrarGruposIA);
    $("#aj-modelo-local").addEventListener("change", textoEstadoLocal);
    $("#local-comprobar").addEventListener("click", comprobarLocal);
    $("#local-descargar").addEventListener("click", descargarModelo);
    $("#voz-probar").addEventListener("click", probarVoz);
    $("#aj-reporte").addEventListener("change", mostrarBloqueReporte);
    $("#aj-reporte-correo").addEventListener("change", mostrarBloqueReporte);
    $("#correo-guardar").addEventListener("click", guardarCorreo);
    $("#correo-clave").addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); guardarCorreo(); } });
    $("#correo-probar").addEventListener("click", probarCorreo);
    $("#correo-borrar").addEventListener("click", borrarCorreo);
    $("#ia-actual").addEventListener("click", () => abrirAjustes("ia"));

    // Los enlaces se abren en el navegador; la ventana de la app nunca navega fuera.
    document.addEventListener("click", (ev) => {
      const a = ev.target.closest("a");
      if (!a) return;
      ev.preventDefault();
      if (a.dataset.enlace) api().abrir_enlace(a.dataset.enlace);
    });
    for (const tipo of ["dragover", "drop"]) document.addEventListener(tipo, (ev) => ev.preventDefault());
    document.addEventListener("pointermove", (ev) => { S.puntero = [ev.clientX, ev.clientY]; }, { passive: true });
  }

  async function iniciar() {
    if (S.iniciado) return;
    S.iniciado = true;
    conectarControles();
    const ini = await api().estado_inicial();
    Object.assign(S, {
      ajustes: ini.ajustes, modelos: ini.modelos, modelosLocales: ini.modelos_locales, apiKey: ini.api_key, ddv: ini.ddragon,
      historial: ini.historial, hayEjemplo: ini.hay_ejemplo, perfil: ini.perfil, voces: ini.voces || [], correo: ini.correo,
      parche: ini.parche,
      estado: ini.motor.estado, partida: ini.motor.partida, consejos: ini.motor.consejos,
      win: ini.motor.win, coachPausado: ini.motor.coach_pausado, winCargando: ini.motor.generando_win,
      seleccion: ini.seleccion || { activa: false },
    });
    if (S.seleccion.activa && S.seleccion.restante != null) S.seleccionFin = Date.now() + S.seleccion.restante * 1000;
    sincronizarInterruptores();
    renderIA();
    bienvenida();
    S.consejos.forEach(agregarConsejo);
    renderEstado();
    renderPartida();
    renderWin();
    renderHistorial();
    renderParche();
  }

  setInterval(actualizarReloj, 500);  // el reloj del turno en la selección de campeones
  window.addEventListener("pywebviewready", iniciar);
  if (window.pywebview && window.pywebview.api && window.pywebview.api.estado_inicial) iniciar();
})();
