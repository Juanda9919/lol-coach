"""La tarea programada de Windows que actualiza la información del parche una vez al día.

Desde el código fuente corre actualizar_parche.py con el pythonw del proyecto; en la versión instalada corre
LoLCoach.exe --actualizar-parche. Las dos, sin ventana, todos los días a HORA. Si la PC estaba apagada a esa hora,
Windows la corre en cuanto pueda. Es una tarea de tu usuario (no necesita permisos de administrador) y se ve en el
Programador de tareas con el nombre NOMBRE.

Si en la PC hay dos copias de la app (el código fuente y la instalada), la tarea es de la que la creó: la otra no
la cambia ni la borra, salvo que apunte a un programa que ya no existe (una copia movida o desinstalada).
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

from . import EMPAQUETADA, RAIZ

NOMBRE = "LoL Coach - actualizar parche"
HORA = "10:00"
if EMPAQUETADA:
    PROGRAMA = Path(sys.executable)
    ARGUMENTOS = "--actualizar-parche"
    CARPETA_TRABAJO = PROGRAMA.parent
else:
    PROGRAMA = RAIZ / ".venv" / "Scripts" / "pythonw.exe"
    ARGUMENTOS = '"' + str(RAIZ / "actualizar_parche.py") + '"'
    CARPETA_TRABAJO = RAIZ
SIN_VENTANA = 0x08000000  # CREATE_NO_WINDOW: que no aparezca una consola al crearla desde la app
log = logging.getLogger(__name__)


class ErrorTarea(Exception):
    pass


def _correr(argumentos, timeout=60):
    """(código de salida, salida). La salida es la normal si todo fue bien y la de error si no."""
    try:
        r = subprocess.run(argumentos, capture_output=True, timeout=timeout, creationflags=SIN_VENTANA)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ErrorTarea(f"No pude usar el Programador de tareas de Windows: {e}") from e
    salida = (r.stdout + r.stderr) if r.returncode else r.stdout
    return r.returncode, salida.decode("utf-8", "replace")


def _powershell(comando, timeout=90):
    # La salida en UTF-8: las rutas pueden tener tildes o eñes (la carpeta de tu usuario de Windows).
    return _correr(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + comando], timeout=timeout)


def existe():
    codigo, _ = _correr(["schtasks", "/Query", "/TN", NOMBRE])
    return codigo == 0


def _ps(texto):
    """Texto entre comillas simples para PowerShell."""
    return "'" + str(texto).replace("'", "''") + "'"


def programa_de_la_tarea():
    """La ruta del programa que corre la tarea; "" si no hay tarea. Lanza ErrorTarea si no se pudo leer."""
    codigo, salida = _powershell(f"$t = Get-ScheduledTask -TaskName {_ps(NOMBRE)} -ErrorAction SilentlyContinue; "
                                 "if ($t) { $t.Actions[0].Execute }", timeout=60)
    if codigo != 0:
        raise ErrorTarea("No pude leer la tarea programada: " + " ".join(salida.split())[:300])
    return salida.strip().strip('"')


def _misma_ruta(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def es_de_esta_copia(programa):
    """La tarea es de esta copia de la app (o de nadie: apunta a un programa que ya no existe)."""
    return _misma_ruta(programa, PROGRAMA) or not Path(programa).exists()


def crear(hora=HORA):
    """Crea (o reemplaza) la tarea diaria. Lanza ErrorTarea si Windows no la deja crear."""
    if not PROGRAMA.exists():
        raise ErrorTarea(f"No encuentro {PROGRAMA}: falta el entorno .venv del proyecto.")
    comando = "; ".join([
        "$ErrorActionPreference = 'Stop'",
        f"$a = New-ScheduledTaskAction -Execute {_ps(PROGRAMA)} -Argument {_ps(ARGUMENTOS)} "
        f"-WorkingDirectory {_ps(CARPETA_TRABAJO)}",
        f"$t = New-ScheduledTaskTrigger -Daily -At {_ps(hora)}",
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew",
        "$p = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) "
        "-LogonType Interactive -RunLevel Limited",
        f"Register-ScheduledTask -TaskName {_ps(NOMBRE)} -Action $a -Trigger $t -Settings $s -Principal $p "
        f"-Description {_ps('Actualiza la información del parche de LoL Coach (notas de Riot y campeones fuertes).')} "
        "-Force | Out-Null",
    ])
    codigo, salida = _powershell(comando)
    if codigo != 0:
        raise ErrorTarea("Windows no dejó crear la tarea programada: " + " ".join(salida.split())[:300])
    log.info("Tarea programada «%s» creada: todos los días a las %s", NOMBRE, hora)


def borrar():
    """Quita la tarea si existe."""
    if not existe():
        return
    codigo, salida = _correr(["schtasks", "/Delete", "/TN", NOMBRE, "/F"])
    if codigo != 0:
        raise ErrorTarea("Windows no dejó quitar la tarea programada: " + " ".join(salida.split())[:300])
    log.info("Tarea programada «%s» quitada", NOMBRE)


def asegurar(activada):
    """Deja la tarea como pide el ajuste: creada si activada, quitada si no. Devuelve (existe, error).

    Una tarea de otra copia de la app no se toca: activada, ya hay tarea; desactivada, es de la otra copia."""
    try:
        programa = programa_de_la_tarea()
        if programa and not es_de_esta_copia(programa):
            log.info("La tarea programada es de otra copia de LoL Coach (%s): no la toco", programa)
        elif activada and not (programa and _misma_ruta(programa, PROGRAMA)):
            crear()
        elif not activada and programa:
            borrar()
        return existe(), None
    except ErrorTarea as e:
        log.warning("%s", e)
        return existe(), str(e)


def quitar_si_es_de_esta_copia():
    """Al desinstalar: quita la tarea solo si es de esta copia (no la de tu código fuente, por ejemplo)."""
    programa = programa_de_la_tarea()
    if programa and es_de_esta_copia(programa):
        borrar()
