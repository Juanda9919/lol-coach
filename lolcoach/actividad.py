"""El log de la app, datos/lolcoach.log: qué pasa en todo momento, para poder revisarlo después.

Se anota cuándo se abre y se cierra la app, cada cambio de estado de la partida, cada consulta a la IA (qué
se pidió, a qué modelo, cuánto tardó, cuántos tokens usó y la respuesta completa), el chat, el reporte y el
correo, la voz, tu perfil del cliente de LoL, los ajustes que cambias, los avisos que ves en el chat y
cualquier error, también los de la interfaz.

Nunca se anotan contraseñas, API keys ni nombres de otros jugadores (solo campeones). Los textos que se le
mandan a la IA no van aquí: están en partidas/ (consejos y chat) y en partidas/reportes/ (el reporte).

El archivo rota al llegar a 5 MB y se guardan los 5 anteriores (lolcoach.log.1 a lolcoach.log.5).
"""

import json
import logging
import logging.handlers
import sys
import threading
import time

TAMANO_MAXIMO = 5 * 1024 * 1024
COPIAS = 5
MAX_TEXTO = 8000  # caracteres de una respuesta larga que entran en una sola línea del log
# Bibliotecas que anotan cada petición HTTP o detalles internos: solo sus avisos y errores.
RUIDOSAS = ("httpx", "httpx2", "httpcore", "anthropic", "urllib3", "pywebview", "PIL", "onnxruntime")


class _Rotativo(logging.handlers.RotatingFileHandler):
    """Si un visor (Ver log.cmd, el Bloc de notas...) está leyendo el log justo cuando toca renombrarlo,
    Windows puede negar el cambio un instante: se reintenta en vez de perder la línea."""

    def rotate(self, origen, destino):
        for intento in range(10):
            try:
                return super().rotate(origen, destino)
            except PermissionError:
                if intento == 9:
                    raise
                time.sleep(0.05)


class _Formato(logging.Formatter):
    """Fecha, nivel y área (app, motor, ia, chat, voz...) en columnas, y las líneas siguientes de un texto
    largo con sangría, para que se vea dónde empieza cada entrada."""

    def format(self, record):
        record.area = "app" if record.name == "lolcoach" else record.name.removeprefix("lolcoach.")
        return super().format(record).replace("\n", "\n        ")


def configurar(carpeta, rotar=True):
    """Manda todo el log de la app a carpeta/lolcoach.log. Se puede llamar más de una vez.

    rotar=False: solo agrega líneas, sin renombrar el archivo (para la tarea programada del parche, que puede
    correr con la app abierta: la que rota es la app)."""
    carpeta.mkdir(parents=True, exist_ok=True)
    if rotar:
        manejador = _Rotativo(carpeta / "lolcoach.log", maxBytes=TAMANO_MAXIMO, backupCount=COPIAS, encoding="utf-8")
    else:
        manejador = logging.FileHandler(carpeta / "lolcoach.log", encoding="utf-8")
    manejador.setFormatter(_Formato("%(asctime)s %(levelname)-7s %(area)-9s %(message)s", "%Y-%m-%d %H:%M:%S"))
    raiz = logging.getLogger()
    for anterior in list(raiz.handlers):
        raiz.removeHandler(anterior)
        anterior.close()
    raiz.addHandler(manejador)
    raiz.setLevel(logging.INFO)
    for nombre in RUIDOSAS:
        logging.getLogger(nombre).setLevel(logging.WARNING)
    logging.captureWarnings(True)

    log = logging.getLogger("lolcoach")

    def error_en_hilo(args):
        if args.exc_type is SystemExit:
            return
        nombre = args.thread.name if args.thread else "?"
        log.error("Error no controlado en el hilo %s", nombre,
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    def error_general(tipo, valor, traza):
        log.error("Error no controlado", exc_info=(tipo, valor, traza))

    threading.excepthook = error_en_hilo
    sys.excepthook = error_general
    return manejador


def texto(valor, maximo=MAX_TEXTO):
    """Una respuesta de la IA (texto o datos) lista para el log, recortada si es muy larga."""
    if not isinstance(valor, str):
        valor = json.dumps(valor, ensure_ascii=False, indent=1)
    valor = (valor or "").strip()
    if len(valor) > maximo:
        valor = valor[:maximo] + f"… (+{len(valor) - maximo} caracteres)"
    return valor


def cambios(antes, despues, ocultos=("correo",)):
    """'clave: antes → después' de los ajustes que cambiaron (los de ocultos, sin su valor)."""
    partes = []
    for clave in sorted(set(antes) | set(despues)):
        a, d = antes.get(clave), despues.get(clave)
        if a != d:
            partes.append(f"{clave} cambiado" if clave in ocultos else f"{clave}: {a!r} → {d!r}")
    return "; ".join(partes)
