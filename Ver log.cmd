@echo off
rem Muestra el log de LoL Coach en vivo: las ultimas lineas y cada linea nueva en cuanto se escribe.
rem Cierra esta ventana (o pulsa Ctrl+C) para dejar de verlo; la app sigue funcionando igual.
title LoL Coach - log en vivo
chcp 65001 >nul
if not exist "%~dp0datos\lolcoach.log" (
  echo Todavia no hay log. Abre LoL Coach y vuelve a abrir este archivo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Content -LiteralPath '%~dp0datos\lolcoach.log' -Encoding UTF8 -Tail 60 -Wait"
