"""La tarea programada de Windows que actualiza la información del parche una vez al día.

Corre actualizar_parche.py con el pythonw del proyecto (sin ventana), todos los días a HORA. Si la PC estaba
apagada a esa hora, Windows la corre en cuanto pueda. Es una tarea de tu usuario (no necesita permisos de
administrador) y se ve en el Programador de tareas con el nombre NOMBRE.
"""

import logging
import subprocess

from . import RAIZ

NOMBRE = "LoL Coach - actualizar parche"
HORA = "10:00"
SCRIPT = RAIZ / "actualizar_parche.py"
PYTHONW = RAIZ / ".venv" / "Scripts" / "pythonw.exe"
SIN_VENTANA = 0x08000000  # CREATE_NO_WINDOW: que no aparezca una consola al crearla desde la app
log = logging.getLogger(__name__)


class ErrorTarea(Exception):
    pass


def _correr(argumentos, timeout=60):
    try:
        r = subprocess.run(argumentos, capture_output=True, timeout=timeout, creationflags=SIN_VENTANA)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ErrorTarea(f"No pude usar el Programador de tareas de Windows: {e}") from e
    salida = (r.stdout + r.stderr).decode("utf-8", "replace") if r.returncode else ""
    return r.returncode, salida


def existe():
    codigo, _ = _correr(["schtasks", "/Query", "/TN", NOMBRE])
    return codigo == 0


def _ps(texto):
    """Texto entre comillas simples para PowerShell."""
    return "'" + str(texto).replace("'", "''") + "'"


def crear(hora=HORA):
    """Crea (o reemplaza) la tarea diaria. Lanza ErrorTarea si Windows no la deja crear."""
    if not PYTHONW.exists():
        raise ErrorTarea(f"No encuentro {PYTHONW}: falta el entorno .venv del proyecto.")
    comando = "; ".join([
        "$ErrorActionPreference = 'Stop'",
        f"$a = New-ScheduledTaskAction -Execute {_ps(PYTHONW)} -Argument {_ps(chr(34) + str(SCRIPT) + chr(34))} "
        f"-WorkingDirectory {_ps(RAIZ)}",
        f"$t = New-ScheduledTaskTrigger -Daily -At {_ps(hora)}",
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew",
        "$p = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) "
        "-LogonType Interactive -RunLevel Limited",
        f"Register-ScheduledTask -TaskName {_ps(NOMBRE)} -Action $a -Trigger $t -Settings $s -Principal $p "
        f"-Description {_ps('Actualiza la información del parche de LoL Coach (notas de Riot y campeones fuertes).')} "
        "-Force | Out-Null",
    ])
    codigo, salida = _correr(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-Command", comando], timeout=90)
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
    """Deja la tarea como pide el ajuste: creada si activada, quitada si no. Devuelve (existe, error)."""
    try:
        if activada and not existe():
            crear()
        elif not activada:
            borrar()
        return existe(), None
    except ErrorTarea as e:
        log.warning("%s", e)
        return existe(), str(e)
