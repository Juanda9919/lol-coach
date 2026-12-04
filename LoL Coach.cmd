@echo off
rem Abre la app de escritorio LoL Coach sin ventana de consola.
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Falta el entorno .venv del proyecto. Sigue la seccion Instalacion del README.md.
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py" %*
