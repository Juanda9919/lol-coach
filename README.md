# LoL Coach

App de escritorio para Windows que acompaña tus partidas de League of Legends. Lee el estado
de la partida desde la **Live Client Data API** oficial del juego (`https://127.0.0.1:2999`) y te
muestra en una ventana:

- **Selección de campeones**: mientras eliges, la pestaña Partida muestra tus números con tu
  campeón, tu rival de línea probable (solo el campeón) y, con la IA, consejos para ese
  enfrentamiento y las win conditions, para leerlos con calma antes de que cargue la partida.
- **Partida**: tu campeón, KDA, CS por minuto contra tu meta, oro, valor de objetos y visión;
  la comparación con tu rival de línea; objetivos y marcador de cada equipo; un gráfico de tu CS
  contra la meta; los dos equipos con objetos y valor; y los últimos eventos.
  **Tu build**: el orden de compra más jugado en OP.GG para tu campeón en tu línea, ajustado al
  equipo enemigo. Marca lo que ya tienes, cuál es el siguiente objeto y qué te alcanza con tu oro, y
  la voz te dice qué sigue de comprar (ver [Tu build](#tu-build)).
  **En ARAM** (también ARAM: Caos) la pestaña cambia: sin CS, visión ni rival de línea; en su lugar,
  **La pelea**: cuántos están vivos en cada equipo, quién está muerto y cuánto le falta, y el enemigo
  mejor equipado. El marcador solo trae kills, torres e inhibidores, y el coach da consejos de pelea
  en equipo (nada de farmear, dragones ni volver a base).
- **Win conditions**: la IA analiza las dos composiciones: cómo gana cada equipo, tu plan,
  las amenazas para tu campeón y quién va mejor en juego temprano, medio y tardío.
  Se generan solas en la selección de campeones (o al empezar la partida) y puedes actualizarlas
  cuando quieras.
- **Historial**: **tu perfil**, leído solo del cliente de LoL (rango, campeones más jugados,
  maestría y tus últimas partidas), y las partidas en vivo que terminaste con la app. Pulsa una de
  tus últimas partidas para ver el detalle: los 10 campeones con su KDA, daño, oro, CS, visión y
  objetos, y una **nota de S+ a D** para cada uno.
- **Parche**: los campeones fuertes en cada línea y todos los cambios de la versión actual
  (campeones, objetos, Arena, ARAM…), actualizados solos cada día.
- **Chat con el coach** (a la derecha): pregúntale lo que quieras. La IA ve siempre el estado
  actual de la partida, tus win conditions, los últimos consejos y tu perfil. Ahí aparecen también
  los **consejos automáticos**: al empezar, cada minuto, al morir y cuando cae un objetivo.

### Qué tienen en cuenta los consejos

- **Tu zona según tu rol.** Hasta el minuto 14 (la fase de líneas), el coach habla de tu línea y de
  quién puede llegar a ella: si juegas abajo, de los dos contra dos (tú y tu tirador o tu soporte
  contra los dos rivales) y del jungla enemigo; en Top o Mid, de tu rival y del jungla enemigo. No
  te da jugadas sobre otras líneas salvo para un objetivo, como el dragón o las larvas. Al soporte
  no le habla de CS: se le compara en visión.
- **El porqué de cada amenaza.** La app calcula quién es la amenaza principal y por qué, con lo que
  ves con Tab: nivel, KDA, oro en objetos frente al tuyo y sus objetos terminados.
- **Qué hace cada habilidad.** La IA recibe de Data Dragon (los datos oficiales de Riot, en
  español) qué hacen tus habilidades y las de los rivales que más te importan, con el consejo de
  Riot para jugar contra ellos. Así dice, por ejemplo, «tu E, Espada del Cénit» o «Neeko puede
  tomar la apariencia de un aliado con su pasiva», en lugar de inventar combos. Nunca recibe ni
  sigue tiempos de recarga. Si aun así se equivoca de letra (por ejemplo, «su W, Espiral
  Enredadiza», que es la E de Neeko), la app la corrige con los datos de Riot antes de mostrar el
  consejo y leerlo en voz alta. También cambia «juega a Neeko» por «juega contra Neeko».
- **Compras de tu build.** Con la build de OP.GG encendida, lo que el coach te dice que compres es
  el siguiente objeto de esa build o, si no te alcanza, una parte de él, y te dice para qué objeto
  es. Así no te sugiere objetos que no son para tu campeón ni para tu rol. Sin la build, a un tanque
  (por ejemplo, Leona) solo le sugiere vida, armadura y resistencia mágica, nunca objetos de daño.
- **Neeko disfrazada.** La API del juego informa a Neeko con el campeón del que se disfraza. La
  app recuerda el campeón de cada jugador desde el principio y lo corrige, así que no verás dos
  Twitch.

La IA puede ser **local y gratis** (un modelo abierto que corre en tu PC con Ollama) o **Claude**
(la API de Anthropic, de pago y más precisa). Se elige en Ajustes; por defecto es la local.

## Instalar (para cualquiera)

1. Descarga **`LoLCoach-Setup-<versión>.exe`** de la página
   [Releases](https://github.com/Juanda9919/lol-coach/releases) del repositorio.
2. Dale doble clic. Si Windows muestra **«Windows protegió tu PC»**, pulsa **Más información →
   Ejecutar de todas formas**: sale con cualquier programa que no tenga firma digital de pago, como este.
3. Pulsa **Instalar**. No pide permisos de administrador ni hace falta tener Python.
4. Al terminar, deja marcado **Abrir LoL Coach**. Si en tu PC falta Ollama (la IA gratis), aparece
   además una casilla para descargarlo; la app te guía después para bajar el modelo (ver
   [IA local gratis](#ia-local-gratis-ollama)).

Queda en el menú Inicio (y en el escritorio, si dejaste marcada esa casilla). El programa se instala
en `%LOCALAPPDATA%\Programs\LoL Coach` y **tus datos van aparte, en `%LOCALAPPDATA%\LoL Coach`**:
donde este README dice `datos\` o `partidas\`, en la versión instalada son esas carpetas de ahí.

- **Actualizar**: instala la versión nueva encima. Tus ajustes, historial y voces se quedan.
- **Desinstalar**: Configuración de Windows → Aplicaciones → LoL Coach → Desinstalar. Te pregunta si
  borrar también tus datos (ajustes, historial, reportes, voces y la API key y la contraseña del correo
  guardadas en Windows); si piensas volver a instalarla, contesta No.

## Abrir la app

Instalada: **LoL Coach** en el menú Inicio o en el escritorio. Desde esta carpeta del código: doble
clic en **`LoL Coach.cmd`**.
No hace falta tener el juego abierto: la app espera y se conecta sola cuando entras a una partida.
Si la abres otra vez mientras ya está abierta, no se abre una segunda copia: aparece la que ya
tenías.

Para probarla sin jugar, en la pestaña Partida pulsa **Ver la partida de ejemplo**, o **Cargar un
allgamedata.json…** si guardaste uno de una partida tuya (ver más abajo).

Las estadísticas funcionan siempre. El chat, los consejos y las win conditions necesitan una IA.

## IA local gratis (Ollama)

1. Instala **Ollama** desde [ollama.com/download](https://ollama.com/download). Es gratis y de código
   abierto, y queda corriendo en segundo plano (icono de la llama junto al reloj).
2. Abre la app, entra a **Ajustes** (el engranaje), deja **Local con Ollama** y pulsa **Descargar**.
   Baja el modelo **Qwen 3.5 4B** (unos 3,5 GB) una sola vez.
3. Pulsa **Guardar**. Arriba a la derecha verás *IA local · qwen3.5:4b*.

Si prefieres la terminal, el paso 2 es `ollama pull qwen3.5:4b`.

Qué esperar:

- **Calidad**: un modelo de 4B sabe bastante menos de LoL que Claude. Para compensarlo, la app le
  pasa los datos clave ya calculados: tu campeón y tu rival directo, quién va por delante (niveles,
  CS y oro en objetos), el marcador, qué tipo de daño hace el equipo enemigo y qué objetos puedes
  pagar con tu oro, con su precio y estadísticas reales de la tienda. En eso acierta; aun así puede
  inventar detalles (por ejemplo, cuál será el próximo dragón). Tómalo como una segunda opinión.
- **Rendimiento**: usa tu tarjeta de video mientras responde, así que en partida pueden bajar un poco
  los FPS durante unos segundos. Con una RX 5700 XT de 8 GB el modelo de 4B cabe junto al juego.
  Ollama usa la tarjeta mediante Vulkan; si va lento (todo en el procesador), prueba el modelo 2B
  o sube el intervalo de los consejos a 2 minutos.
- **Qwen 3.5 9B** razona mejor pero ocupa unos 7 GB: úsalo para revisar partidas, no mientras juegas.
- **Tiempo**: con el modelo 4B y una RX 5700 XT, cada consejo tarda unos 8 a 9 segundos. Después de
  cada consejo, la app le deja preparado a Ollama lo que no cambia de uno a otro (las instrucciones,
  tu nota, tu perfil y las habilidades), así el siguiente solo lee lo nuevo. Por eso el primer
  consejo de cada partida tarda unos 3 segundos más.
- La primera respuesta tarda más porque Ollama carga el modelo en memoria; después lo mantiene
  cargado 20 minutos.

## Claude (opcional, de pago)

La API de Anthropic se paga aparte de la suscripción de claude.ai (Pro o Max no la incluyen).

1. Crea una API key y carga saldo en [platform.claude.com](https://platform.claude.com/settings/keys).
2. En **Ajustes**, elige **Claude** y pega la key. La app la comprueba y la guarda en el
   **Administrador de credenciales de Windows**, nunca en un archivo del proyecto.

Si existe la variable de entorno `ANTHROPIC_API_KEY`, la app usa esa y tiene prioridad.

Costo aproximado de los consejos automáticos en una partida de 30 minutos (35 a 45 consejos de
1.500 a 2.000 tokens): Opus 5.5 de 0,50 a 0,80 USD, Sonnet 5.5 de 0,25 a 0,40 USD, Haiku 5.5 de
1 a 3 centavos. Cada mensaje del chat y cada análisis de win conditions es una consulta más.
El registro de cada partida (`partidas/`) guarda los tokens reales.

## Tu perfil (automático, desde el cliente de LoL)

El coach sabe quién eres sin que configures nada: con el **cliente de LoL abierto**, la app lee
sola tu Riot ID, tu nivel, tu rango (solo/dúo y flexible), tus 5 campeones con más maestría y tus
últimas 20 partidas. Con eso conoce los roles y campeones que juegas, tu CS y visión por minuto de
siempre y cómo te va con el campeón de esta partida, y ajusta los consejos a tu nivel.

Lo ves en la pestaña **Historial**. Se vuelve a leer cada 3 minutos mientras el cliente está abierto
(así entra la partida que acabas de terminar), al empezar cada partida y con el botón **Actualizar**.
Con el cliente cerrado, la app muestra y usa el perfil de la última vez. Se puede apagar en
**Ajustes → Perfil y reportes**.

Cómo funciona: mientras el cliente está abierto, deja un archivo `lockfile` en su carpeta
(`C:\Riot Games\League of Legends`) con el puerto y una contraseña temporal de su API local. La app
lo lee y solo hace consultas de lectura a `127.0.0.1`; nunca cambia nada del cliente ni envía tus
datos a ningún sitio.

- Solo se leen **tus** datos. De cada partida se guarda **solo tu línea** (campeón, resultado, KDA,
  CS, visión y duración), nunca la de otros jugadores. Va a `datos/riot/perfil.json`.
- Sin MMR ni estimaciones: lo mismo que muestra tu perfil en el cliente.
- **Detalle de una partida**: al pulsar una de tus últimas partidas, la app la lee entera del
  cliente (por eso necesita el cliente abierto) solo para mostrarla. De los demás jugadores muestra
  su campeón y lo que hizo en esa partida, nunca su nombre ni su rango, y no guarda nada en disco.
- **La nota (S+, S, A, B, C, D)** la calcula LoL Coach, no es la oficial de Riot (esa no se puede
  leer): compara a cada campeón con los otros 9 de la partida en KDA, participación en kills, daño o
  aguante (lo mejor de los dos, para que los tanques no salgan mal), oro, CS y visión (solo en la
  Grieta), objetivos y control de masas, y suma 5 puntos por ganar. Los soportes pesan más la visión
  y el control que el CS. Para tu campeón muestra los puntos (de 0 a 100), cuántos le faltan para
  la letra siguiente y qué subió y qué bajó la nota, con tu puesto entre los 10. Tu equipo aparece
  primero.
- Riot no da soporte oficial a esta API local para aplicaciones de terceros (un parche puede
  cambiarla), aunque su política acepta que veas tus propias estadísticas e historial. La usan
  también apps como Porofessor o Blitz. Si un parche la rompe, la app sigue funcionando sin perfil.
LoL Coach no está respaldado por Riot Games y no refleja las opiniones de Riot Games ni de nadie
involucrado oficialmente en la producción o administración de las propiedades de Riot Games. Riot
Games y todas las propiedades asociadas son marcas comerciales o marcas registradas de Riot Games, Inc.

*LoL Coach is not endorsed by Riot Games and does not reflect the views or opinions of Riot Games or
anyone officially involved in producing or managing Riot Games properties. Riot Games and all
associated properties are trademarks or registered trademarks of Riot Games, Inc.*

## Selección de campeones

Con el cliente de LoL abierto, la app se da cuenta de que entraste a la selección de campeones y la
pestaña **Partida** cambia (arriba dice «Selección de campeones» y la cola). Así lees todo con calma
antes de que cargue la partida, y no mientras juegas:

- **Tu campeón**: el que tienes elegido (o el que estás mirando, si todavía no lo fijaste), tu
  línea y tus hechizos. Debajo, **tus números** con él: cuántas de tus últimas partidas lo jugaste y
  cuántas ganaste, tu KDA, tu maestría y, si está encendida la lista de OP.GG, su tier en tu línea
  este parche.
- **Tu rival de línea probable**: el cliente no dice qué línea juega cada rival, así que la app la
  estima con las partidas por línea de la lista de OP.GG (o, sin ella, con la clase del campeón) y
  te muestra qué tan segura está. Compara el alcance de los dos y dice quién es su jungla probable.
  En las colas a ciegas, donde no se ve al rival, muestra los campeones más jugados en tu línea
  (con la lista de OP.GG).
- **Cómo jugar tu línea** (IA): la idea clave del enfrentamiento, cómo jugar los niveles 1 a 3,
  cómo ganarle y con qué tener cuidado, con las habilidades reales de los dos campeones (de Data
  Dragon). En la línea de abajo lo plantea como un dos contra dos. Si eres el jungla, habla de tu
  ruta, de a qué línea ganquear y de cómo cruzarte con el jungla rival.
- **Win conditions** (IA): cuando ya se ven los 10 campeones; para las amenazas usa la definitiva
  de cada enemigo. Si al empezar la partida son los mismos 10, pasan solas a la pestaña Win
  conditions, sin volver a pedírselas a la IA.
- **Tu build**: con qué empezar y el orden de los objetos de tu campeón (ver [Tu build](#tu-build)),
  ajustada a los enemigos que ya se ven.
- Los dos equipos, con la línea de cada uno, quién falta por elegir y los baneos.

Con la IA local, los consejos tardan unos 5 segundos y las win conditions unos 10. Los consejos se
piden solos en cuanto fijas tu campeón y la app está bastante segura de quién es tu rival (o en los
últimos segundos de la selección); las win conditions, cuando los 10 campeones están fijados, si
está encendido «Win conditions automáticas». Si no, pulsa **Generar**. En ARAM no hay rival de línea: ves tus números, los dos equipos y las win conditions.
El chat también sabe en qué selección estás, así que puedes preguntarle por el enfrentamiento.

Se puede apagar en **Ajustes → Coach → Ayuda en la selección de campeones**, y necesita «Leer mi
perfil del cliente de LoL» encendido. Lee la selección con la misma API local del cliente que tu
perfil y, como ella, solo hace consultas de lectura: no elige, no banea ni importa runas o
objetos. De los demás jugadores solo usa el campeón, la línea y los baneos: sus nombres se
descartan al leerlos y no se guarda nada de la selección.

## Tu build

La tarjeta **Tu build** aparece en la selección de campeones y en la pestaña Partida (en la
Grieta del Invocador y en ARAM). Muestra la build **más jugada en OP.GG** para tu campeón en tu
línea (en ARAM, la de ARAM), en el orden en que se compra:

- **Para empezar**: los objetos iniciales (al soporte se le añade el Mapamundi).
- **1, 2, 3…**: el primer objeto completo, las botas, el segundo y el tercero, y después las
  opciones más jugadas para el cuarto, el quinto y el sexto. Debajo de una opción, **o también**
  muestra otras que se juegan en ese lugar. El jungla y el soporte tienen un espacio menos (la
  mascota o el objeto de soporte).

**Ajustada a la pelea.** Si el equipo enemigo tiene al menos dos campeones más de un tipo de daño
que del otro (sin contar a los tanques), la build cambia las botas por Punteras de Acero
Revestidas (contra daño físico) o Botas de Mercurio (contra daño mágico) y, entre las opciones del
cuarto al sexto objeto, elige la que da armadura o resistencia mágica. Los cambios aparecen en
**Ajustada a este equipo**.

**Tu rol.** Si casi nadie juega tu campeón en tu línea (menos del 5 % de sus partidas), la app usa
la build de su línea principal y te lo dice. Si OP.GG tiene pocas partidas de esa build (menos de
300), también lo avisa.

**En la partida**, la tarjeta marca con ✓ lo que ya tienes (o una de sus alternativas), resalta el
**siguiente** objeto y muestra cuánto oro te falta para él, contando las partes que ya llevas. Si
no te alcanza para el objeto entero, te dice qué partes puedes comprar ya, de la más cara a la más
barata. Al empezar la partida, muestra qué comprar para empezar.

**La voz** (con **Ajustes → Voz → Decir qué comprar según tu build** y la voz encendida) da
avisos cortos:

- Al empezar: «Tu build: empieza con Mapamundi y 2 Pociones de Vida. Tu primer objeto es Relicario
  de los Solari de Hierro.»
- Cuando completas un objeto: «Lo siguiente de tu build: Punteras de Acero Revestidas, y ya te
  alcanza.»
- Cuando juntas el oro para el siguiente: «Ya te alcanza para Promesa del Caballero.» (una vez por
  objeto; en ARAM, solo cuando estás muerto, que es cuando puedes comprar).
- Al morir: «Compra Gemaluz, para Relicario de los Solari de Hierro.»

Estos avisos no cortan un consejo que se esté leyendo: esperan a que termine. Si el aviso ya dijo
qué comprar en el último minuto, el consejo del coach no lo repite en voz alta.

**De dónde sale.** De OP.GG, con el mismo servicio público de la pestaña Parche: solo se le manda
el campeón, la línea y el modo, nada tuyo. La build se guarda en `datos\builds\` y vale 3 días; sin
internet se usa la última copia. Solo se muestra: la app no importa la build ni ningún objeto al
cliente de LoL. Se apaga junto con la lista de campeones en **Ajustes → Parche → Datos de OP.GG**.

## Reporte de la partida (y por correo)

Al terminar cada partida en vivo de **5 minutos o más**, la app arma un reporte detallado con la IA
que tengas elegida:

- un titular y un resumen de cómo fue la partida;
- de 3 a 5 momentos clave (muertes, kills y objetivos), cada uno con su lección;
- lo que hiciste bien y lo que hiciste mal, siempre con el dato que lo respalda;
- sugerencias para las próximas partidas y un objetivo concreto para la siguiente;
- las tablas con los datos: tu evolución cada 5 minutos contra tu rival, tus muertes (quién te mató
  y con quién), tus kills, los objetivos y estructuras de los dos equipos, los objetos que terminaste
  y cuándo, y lo que te marcó la app durante la partida.

Con **Tu perfil** activado y el cliente de LoL abierto, el reporte suma lo que da el historial del
cliente: el daño, el oro, los guardianes y el CS por tramo. Por eso espera hasta 4 minutos a que el
cliente registre la partida. Después la IA tarda unos 30 segundos con el modelo local.

Los reportes se guardan en `partidas/reportes/`, uno en `.html` y otro en `.json` por partida. Se
abren desde la columna **Reporte** de la pestaña **Historial**. Si la IA falla (por ejemplo, con
Ollama cerrado), el reporte se guarda igual, con todos los datos y sin el análisis. El aviso del chat
tiene entonces un botón **Reintentar**.

Los demás jugadores aparecen solo por su campeón, nunca por su nombre. Del reporte solo se guardan
tus datos, las diferencias con tu rival y los totales de cada equipo.

**Para recibirlo por correo** (Gmail, Yahoo o iCloud):

1. En Gmail, activa la **verificación en 2 pasos** de tu cuenta de Google en
   [myaccount.google.com/signinoptions/twosv](https://myaccount.google.com/signinoptions/twosv), si no
   la tienes. Usa el teléfono (SMS o el aviso de Google) como segundo paso, no solo llaves de
   seguridad. Sin esto, la página del paso 2 dice "La opción de configuración que buscas no está
   disponible para tu cuenta".
2. Crea una **contraseña de aplicación** en
   [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords). El nombre da igual
   (por ejemplo, "LoL Coach"). Google te muestra 16 letras.
3. En **Ajustes → Perfil y reportes**, activa **Enviármelo por correo**, escribe tu correo, pega
   esas 16 letras y pulsa **Guardar correo**. La app inicia sesión para comprobarlas.
4. Pulsa **Enviar correo de prueba**: te llega el reporte de tu última partida o, si todavía no hay
   ninguno, un correo corto. Si no lo ves, mira en Spam.

El correo sale de tu cuenta y llega a tu misma dirección, sin pasar por ningún otro servidor. La
contraseña de aplicación se guarda en el Administrador de credenciales de Windows, nunca en un
archivo. La puedes borrar con **Quitar contraseña** o revocarla cuando quieras en esa misma página de
Google. Desde el Historial también puedes reenviar cualquier reporte con **Enviar**.

## Pestaña Parche

Muestra la versión actual del juego en tres partes:

- **Campeones fuertes en cada línea** (Top, Jungla, Mid, ADC y Soporte): puesto, tier (1 = OP,
  2 = fuerte, 3 = bueno, 4 = normal, 5 = débil), porcentaje de victorias, de elección y de baneo, y
  cuántos puestos subió o bajó desde el parche anterior. Se abre en tu línea: la de la partida en
  curso o, si no hay, la que más juegas según tu perfil. Muestra los 15 primeros; **Ver los N
  campeones** muestra la lista entera. Los campeones que cambiaron en este parche llevan la etiqueta
  **cambió**.
- **Cambios a campeones y objetos**: una tarjeta del mismo tamaño por campeón u objeto, con su tier
  en las líneas donde se juega, el comienzo de la explicación de Riot y las habilidades que cambian.
- **Más novedades**: el resumen en imagen de Riot y las demás secciones (Arena, ARAM, corrección de
  errores, aspectos…), desplegables. En Arena y ARAM cada campeón aparece con su cara.

**Pulsa un campeón** (en la tabla, en una tarjeta o en Arena/ARAM) para abrir su detalle: su tier,
puesto y porcentajes en cada línea, la explicación completa de Riot y cada cambio en dos filas,
**Antes** y **Ahora**, con lo que le cambia en otros modos. Se cierra con Esc, con la ✕ o pulsando
fuera.

**De dónde salen los datos.** Los cambios salen de las **notas oficiales del parche** de Riot
(leagueoflegends.com, en español). Riot no publica qué campeones están fuertes, así que esa lista
viene de **OP.GG** (su servicio público, sin cuenta ni clave). A OP.GG no se le manda nada tuyo: ni tu
nombre, ni tu cuenta, ni tus partidas, solo la pregunta "campeones por línea". Si prefieres no usarlo,
apaga **Datos de OP.GG** en **Ajustes → Parche**: la pestaña muestra solo las notas de Riot y no
aparece [tu build](#tu-build).

**Cuándo se actualiza.**

- Con una **tarea programada de Windows** llamada **LoL Coach - actualizar parche**, todos los días a
  las 10:00. Si a esa hora la PC estaba apagada, corre en cuanto la prendas. La crea la app sola la
  primera vez que la abres (no hace falta ser administrador) y la puedes ver en el **Programador de
  tareas** de Windows. Si apagas **Actualizar cada día** en **Ajustes → Parche**, la app la
  borra.
- Con la app abierta, si los datos tienen más de 20 horas, se actualizan solos. Cuando la tarea
  trae datos nuevos, la pestaña los muestra en menos de un minuto.
- Con el botón **Actualizar** de la pestaña, cuando quieras.

También puedes actualizarlos a mano desde una consola en la carpeta de la app:

```
.venv\Scripts\python actualizar_parche.py
```

Los datos se guardan en `datos\parche.json`, y cada actualización queda en el log. Si una de las dos
fuentes falla (por ejemplo, sin internet), la pestaña sigue mostrando lo último que se leyó y
explica qué falló.

## Ajustes

Se abren con el engranaje de arriba a la derecha. La ventana tiene cinco pestañas a la izquierda y,
debajo de cada una, un resumen de cómo está (por ejemplo «Local · qwen3.5:4b» o «Apagada»). Nada
cambia hasta que pulsas **Guardar**; si cambiaste algo, abajo dice «Hay cambios sin guardar». La API
key y el correo tienen su propio botón, que los comprueba y guarda en el momento.

| Pestaña | Ajuste | Qué hace |
|---|---|---|
| **Inteligencia artificial** | Motor | Local con Ollama (gratis, por defecto) o Claude (de pago) |
| | Modelo local | Qwen 3.5 4B recomendado; 2B para PCs justas, 9B fuera de partida. También aparece cualquier otro modelo que tengas en Ollama |
| | Modelo de Claude | Opus 5.5 por defecto; Sonnet 5.5 y Haiku 5.5 son más baratos |
| | Respuestas del chat y win conditions | Rápidas, Equilibradas (por defecto) o Profundas (más lentas; con la IA local, el chat activa su modo de razonamiento). También vale para el reporte; los consejos en partida siempre van rápido |
| **Coach** | Qué quieres mejorar | Por ejemplo "soy top, quiero mejorar mi farmeo": la IA lo tiene en cuenta en todo |
| | Consejos automáticos | También en el interruptor de arriba. Siempre deja al menos 20 segundos entre consultas |
| | Revisión periódica | Cada cuánto llega un consejo aunque no pase nada (60 segundos) |
| | Ayuda en la selección de campeones | Tus números, tu rival de línea probable y los consejos de la IA mientras eliges (activado). Necesita leer tu perfil del cliente; ver [Selección de campeones](#selección-de-campeones) |
| | Win conditions automáticas | Si se generan solas en la selección de campeones (con los 10 a la vista) o al empezar cada partida |
| | Meta de CS por minuto | La línea punteada del gráfico y la comparación de la tarjeta de CS (7) |
| **Voz** | Leer los consejos en voz alta | Lee los consejos en voz alta. **Qué lee** puede ser una frase (unos 4 s), un resumen con la prioridad, la compra y el riesgo (unos 15 s, por defecto) o el consejo completo con las dos opciones (unos 35 s). Si llega un consejo nuevo mientras lee, termina la oración y pasa al nuevo. Puedes elegir una voz de Piper (gratis y más natural; se genera en el procesador, sin tarjeta de video, y empieza a hablar en menos de medio segundo) o la de Windows. Los nombres de los campeones se dicen como en inglés («Tuísted Féit», «Yin», «Shin Yáu»), aunque la voz sea en español. Con Piper hay una pausa corta entre oraciones y otra más larga entre la prioridad, las opciones, la compra y el riesgo, para que no se oigan pegadas. La velocidad puede ser Normal, Rápida o Muy rápida, y el botón **Probar** te deja oírla antes de guardar. Cada voz de Piper se descarga una sola vez (60 a 115 MB) a `datos/voces/`. Si falla, se usa la de Windows |
| | Decir qué comprar según tu build | Con la voz encendida, avisos cortos de tu build: qué comprar al empezar, el siguiente objeto, cuándo ya te alcanza y qué comprar al morir (activado). Ver [Tu build](#tu-build) |
| **Perfil y reportes** | Leer mi perfil del cliente de LoL | Para que el coach te conozca (activado) |
| | Crear un reporte al terminar cada partida | El reporte detallado de la partida (activado) |
| | Enviármelo por correo | Enviar cada reporte a tu correo (desactivado). Necesita tu dirección y una contraseña de aplicación; ver [Reporte de la partida](#reporte-de-la-partida-y-por-correo) |
| **Parche** | Datos de OP.GG: campeones fuertes y tu build | Mostrar la lista de OP.GG en la pestaña Parche y la build de tu campeón (activado). Apagado, la pestaña muestra solo las notas de Riot y no hay build |
| | Actualizar cada día | La tarea programada de Windows que actualiza la pestaña Parche a las 10:00 (activado). Apagado, la app borra la tarea |

## Registro de actividad (log)

Todo lo que pasa en la app queda en `datos\lolcoach.log` (instalada:
`%LOCALAPPDATA%\LoL Coach\datos\lolcoach.log`), un archivo de texto que puedes abrir con
el Bloc de notas. Para verlo **en vivo**, abre `Ver log.cmd` de esta carpeta (doble clic): muestra las últimas 60
líneas y cada línea nueva en cuanto se escribe. Ciérralo cuando quieras; la app sigue igual. Cada línea lleva la fecha, el nivel (`INFO`, `WARNING`, `ERROR`) y el área
(`app`, `motor`, `ia`, `chat`, `voz`, `analisis`):

- Cuándo se abre y se cierra la app, y un resumen de tus ajustes al empezar.
- Cada partida: cuándo empieza (campeón, posición, modo), los cambios de estado, cómo terminó (resultado,
  KDA, CS, duración) y cuántos consejos se dieron.
- Cuándo empieza y termina cada selección de campeones (la cola, sin nombres).
- Cada consulta a la IA (consejos en partida y en la selección, chat, win conditions y reporte): el motivo, el modelo, cuánto tardó,
  los tokens y **la respuesta completa**, o el error si falló.
- Lo que la app corrigió en un consejo (la letra de una habilidad o «juega a»), con el antes y el
  después, y cuándo dejó preparado lo que no cambia para los próximos consejos.
- Tus preguntas en el chat.
- El reporte del final paso a paso, y si se envió por correo.
- La voz: qué frase leyó y con qué voz.
- Tu build: de dónde salió (campeón, línea y modo, cuántas partidas tiene en OP.GG) y qué cambió
  para el equipo enemigo.
- Tu perfil del cliente de LoL, los ajustes que cambias (antes → después), los avisos que ves en el
  chat y cualquier error, también los de la interfaz.

Nunca se anotan contraseñas, API keys ni nombres de otros jugadores (solo campeones). De tu correo
solo se anota el dominio («tu correo de gmail.com»). Lo que se le manda a la IA (el resumen de la
partida) no va al log: está en `partidas\` (consejos y chat) y en `partidas\reportes\` (el reporte).

Cuando el archivo llega a 5 MB se renombra a `lolcoach.log.1` y se empieza uno nuevo; se guardan los
5 anteriores, así que el log nunca ocupa más de 30 MB.

## Reglas de Riot

Para leer el juego, la app solo usa las API de Riot: la Live Client Data API del juego (oficial) y,
para tu perfil y la selección de campeones, la API local del cliente de LoL (solo lectura; Riot no
le da soporte oficial). La única fuente de datos que no es de Riot es OP.GG: su lista pública de
campeones por línea (pestaña Parche) y la build más jugada de tu campeón. A OP.GG solo se le manda
el campeón, la línea y el modo, nada tuyo, y se puede apagar en Ajustes. La build solo se muestra:
la app no la importa al cliente. No lee
memoria, no inyecta nada y no automatiza acciones. Los prompts le piden a la IA que dé opciones y deje la decisión al jugador, y le
prohíben seguir cooldowns de hechizos o definitivas enemigas y avisar de los picos de poder del
rival, que es lo que Riot prohíbe explícitamente. La app no muestra los nombres de los demás
jugadores ni calcula su nivel o MMR. Para tu perfil solo consulta tus propios datos y no guarda
nada de los demás jugadores (el detalle de una partida se lee al abrirla, sin nombres, y no se
guarda; de la selección de campeones solo se usan campeones, líneas y baneos, y tampoco se guarda).
En la selección la app solo lee: no elige, no banea ni importa runas u objetos. Aun así, un asistente en vivo está en zona gris: úsalo primero en
partidas normales.

## Guardar el JSON de una partida

Con una partida abierta (una de práctica sirve; fuera de partida el puerto 2999 no existe):

```powershell
curl.exe -k https://127.0.0.1:2999/liveclientdata/allgamedata -o allgamedata.json
```

Ese archivo incluye los Riot ID de los jugadores de la partida, así que no lo compartas;
el `.gitignore` ya lo excluye.

## Versión de consola

`coach.cmd` es la versión sin ventana: imprime los consejos en la terminal.

```powershell
.\coach --archivo allgamedata.json --solo-resumen          # qué se le enviaría a la IA
.\coach --local --archivo allgamedata.json                  # una consulta con el modelo local
.\coach --local --voz --nota "soy top, quiero mejorar mi farmeo"   # en vivo; Ctrl+C para salir
```

Sin `--local` usa Claude con la variable de entorno `ANTHROPIC_API_KEY` (no la key guardada en la
app). Otras opciones: `--modelo`, `--esfuerzo` (solo Claude), `--intervalo` (60), `--ver-resumen`.

## Instalación

Ya está hecha en esta carpeta (Python 3.14 y el entorno `.venv`). Si hay que rehacerla:

```powershell
winget install -e --id Python.Python.3.14 --scope user
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

La ventana usa WebView2 (Microsoft Edge), que ya viene con Windows 11. Para la IA local hace falta
además Ollama (ver arriba).

## Crear el instalador

Doble clic en **`instalador\Crear instalador.cmd`** (o `.venv\Scripts\python instalador\construir.py`).
Tarda unos minutos y deja **`dist\LoLCoach-Setup-<versión>.exe`**, el archivo que se comparte. Hace tres
pasos:

1. **PyInstaller** convierte la app en un programa de Windows que no necesita Python
   (`build\programa\LoLCoach\LoLCoach.exe`).
2. **Revisa que no vaya nada tuyo**: ni archivos de `datos\` o `partidas\`, ni tu correo, tu Riot ID,
   tu API key o la contraseña del correo. Si encuentra algo, se detiene sin armar el instalador.
3. **Inno Setup** arma el instalador.

La primera vez hay que instalar las dos herramientas:

```powershell
.venv\Scripts\python -m pip install -r instalador\requisitos.txt
winget install -e --id JRSoftware.InnoSetup --scope user
```

Antes de armar una versión nueva, sube el número en `lolcoach\__init__.py` (`__version__`): así el
instalador nuevo reemplaza al anterior en las PCs donde ya está. `build\` y `dist\` no se suben al
repositorio (pesan); el instalador se publica aparte, en Releases.

## Archivos

| Archivo | Qué es |
|---|---|
| `LoL Coach.cmd` | Abre la app (sin consola) |
| `Ver log.cmd` | Muestra el log de la app en vivo |
| `actualizar_parche.py` | Actualiza los datos de la pestaña Parche; lo corre la tarea programada diaria |
| `instalador/` | Lo que arma el instalador: `Crear instalador.cmd`, `construir.py`, la receta de PyInstaller (`lolcoach.spec`) y la de Inno Setup (`lolcoach.iss`) |
| `app.py` | La app de escritorio (`--demo archivo.json` la abre con una partida cargada; `--debug` abre las herramientas de desarrollo; `--actualizar-parche` solo actualiza el parche, sin ventana) |
| `ui/` | La interfaz: `index.html`, `estilos.css`, `app.js` e ícono |
| `lolcoach/` | La lógica: lectura del juego, análisis, IA (`prompts.py` compartido, `local.py` para Ollama, `claude.py` para Claude), chat, ajustes, historial, tu perfil leído del cliente de LoL (`riot.py`), la ayuda en la selección de campeones (`seleccion.py`), tu build de OP.GG (`build.py`), la voz (`voz.py`: Piper o Windows; `pronunciacion.py`: cómo se dice cada campeón), el reporte del final (`bitacora.py` anota la partida, `reporte.py` lo arma, `correo.py` lo envía), el log (`actividad.py`) y la pestaña Parche (`parche.py` lee las notas de Riot y la lista de OP.GG, `tarea.py` crea o borra la tarea programada) |
| `lol_coach.py`, `coach.cmd` | La versión de consola |
| `ejemplos/partida_ejemplo.json` | Una partida inventada para probar la app |
| `partidas/` | Un `.jsonl` por partida (consejos, chat y tokens), `historial.jsonl` y los reportes (`reportes/`) |
| `datos/` | Ajustes (`config.json`), caché de Data Dragon (íconos, clases de campeón, la tienda y las habilidades de cada campeón, con nombres en español), tu perfil de Riot (`riot/`), las voces de Piper descargadas (`voces/`), el log (`lolcoach.log`) y los datos del parche (`parche.json`) |
| `build/`, `dist/` | Lo que arma `instalador/construir.py`: el programa empaquetado y el instalador. No se suben al repositorio |

Si la app se cierra por un error, el detalle queda en `datos\lolcoach.log` (ver [Registro de actividad](#registro-de-actividad-log)).
