"""Actualiza la información del parche de LoL Coach (datos/parche.json): las notas oficiales de Riot y, si está
activado en Ajustes, los campeones fuertes por línea de OP.GG.

La corre cada día la tarea programada de Windows «LoL Coach - actualizar parche» (la crea la app; en la versión
instalada corre LoLCoach.exe --actualizar-parche, que llama a esto). También se puede correr a mano:
.venv\\Scripts\\python actualizar_parche.py
Lo que hace queda en datos/lolcoach.log.
"""

import logging
import sys

from lolcoach import CARPETA_DATOS, actividad, parche
from lolcoach.config import Ajustes


def main():
    # Sin rotar el log: la app puede estar abierta escribiendo en el mismo archivo y es ella la que lo rota.
    actividad.configurar(CARPETA_DATOS, rotar=False)
    log = logging.getLogger("lolcoach.parche")
    log.info("Actualización diaria del parche (tarea programada)")
    ajustes = Ajustes()
    datos = parche.actualizar(con_opgg=ajustes["parche_opgg"])
    if datos["errores"]:
        log.warning("Actualización del parche terminada con errores: %s", "; ".join(datos["errores"].values()))
        return 1
    log.info("Actualización del parche terminada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
