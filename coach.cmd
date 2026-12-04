@echo off
rem Ejecuta lol_coach.py con el Python del entorno .venv del proyecto.
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Falta el entorno .venv del proyecto. Sigue la seccion Instalacion del README.md.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0lol_coach.py" %*
