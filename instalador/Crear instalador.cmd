@echo off
rem Arma el instalador de LoL Coach (dist\LoLCoach-Setup-<version>.exe). Ver instalador\construir.py.
chcp 65001 >nul
if not exist "%~dp0..\.venv\Scripts\python.exe" (
  echo Falta el entorno .venv del proyecto. Sigue la seccion Instalacion del README.md.
  pause
  exit /b 1
)
"%~dp0..\.venv\Scripts\python.exe" "%~dp0construir.py"
pause
