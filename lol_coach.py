#!/usr/bin/env python3
"""
LoL Coach en modo consola (la app de escritorio es app.py; ambos usan el paquete lolcoach).

Lee la Live Client Data API de League of Legends y le pide a la IA (Claude, o un modelo local
gratuito con Ollama) opciones de juego cada minuto, y también cuando mueres o cae un objetivo.

Uso (desde la carpeta del proyecto; coach.cmd usa el Python del entorno .venv)
  .\\coach --local                           en vivo con el modelo local de Ollama (gratis)
  .\\coach                                   en vivo con Claude (necesita ANTHROPIC_API_KEY)
  .\\coach --archivo allgamedata.json        una sola consulta con un JSON guardado
  .\\coach --archivo allgamedata.json --solo-resumen
                                            muestra el resumen sin consultar a la IA
  .\\coach --voz                             además lee en voz alta una frase corta (Windows)
  .\\coach --nota "Soy jungla, quiero mejorar mis rutas"
  .\\coach --modelo claude-sonnet-5-5        otro modelo (con --local, un modelo de Ollama)
  .\\coach --esfuerzo medium                 con Claude: consejos más pensados, pero tarda más
  .\\coach --ver-resumen                     muestra también lo que se le envía a la IA

Cada consulta queda guardada en la carpeta "partidas" (un .jsonl por partida), con los tokens que gastó.
"""

import argparse
import sys
import time

from lolcoach.analisis import resumir
from lolcoach.claude import ESFUERZOS, MODELO_POR_DEFECTO, crear_cliente
from lolcoach.ddragon import DataDragon
from lolcoach.ia import ia_claude, ia_local
from lolcoach.juego import leer_json, leer_partida_en_vivo
from lolcoach.local import MODELO_LOCAL_POR_DEFECTO, ClienteOllama
from lolcoach.prompts import ErrorIA, separar_voz
from lolcoach.registro import RegistroPartida
from lolcoach.voz import esperar_lecturas, hablar

ESFUERZO_POR_DEFECTO = "low"  # en vivo importa la rapidez; sube a medium si quieres más análisis
SONDEO_SEG = 3                # cada cuánto se lee la API local del juego
MIN_ENTRE_CONSULTAS = 20      # pausa mínima entre consultas a la IA


def mostrar(consejo, minuto, motivo, voz):
    texto, frase = separar_voz(consejo)
    print("\n" + "=" * 64)
    print(f"[{minuto}] {motivo}")
    print("-" * 64)
    print(texto)
    if voz:
        hablar(frase)


def argumentos():
    ap = argparse.ArgumentParser(description="Coach en vivo para League of Legends (modo consola).")
    ap.add_argument("--archivo", help="usar un allgamedata.json guardado en vez de la partida en vivo")
    ap.add_argument("--solo-resumen", action="store_true",
                    help="con --archivo: mostrar el resumen y no consultar a la IA")
    ap.add_argument("--local", action="store_true",
                    help=f"usar un modelo local gratuito con Ollama en vez de Claude ({MODELO_LOCAL_POR_DEFECTO})")
    ap.add_argument("--intervalo", type=int, default=60, help="segundos entre consultas periódicas (60)")
    ap.add_argument("--modelo", help=f"modelo de Claude ({MODELO_POR_DEFECTO}) o, con --local, de Ollama")
    ap.add_argument("--esfuerzo", default=ESFUERZO_POR_DEFECTO, choices=ESFUERZOS,
                    help=f"cuánto razona Claude antes de responder ({ESFUERZO_POR_DEFECTO}); más es más lento y caro")
    ap.add_argument("--nota", help="qué quieres trabajar, p. ej. 'soy jungla, mejorar mis rutas'")
    ap.add_argument("--voz", action="store_true", help="leer en voz alta una frase corta (Windows)")
    ap.add_argument("--ver-resumen", action="store_true", help="mostrar el resumen que se envía a la IA")
    args = ap.parse_args()
    if args.solo_resumen and not args.archivo:
        ap.error("--solo-resumen necesita --archivo")
    args.modelo = args.modelo or (MODELO_LOCAL_POR_DEFECTO if args.local else MODELO_POR_DEFECTO)
    return args


def crear_ia(args):
    if args.local:
        return ia_local(ClienteOllama(), args.modelo)
    return ia_claude(crear_cliente(), args.modelo)


def modo_archivo(args):
    try:
        data = leer_json(args.archivo)
    except (OSError, ValueError) as e:
        sys.exit(f"No pude leer {args.archivo}: {e}")
    dd = DataDragon()
    dd.cargar()  # clases de campeón y tienda, para las claves del resumen
    resumen, estado = resumir(data, dd)
    if args.ver_resumen or args.solo_resumen:
        print(resumen)
    if args.solo_resumen:
        return
    try:
        consejo, uso = crear_ia(args).coach(args.esfuerzo, resumen, "consulta de prueba con un archivo guardado",
                                            args.nota, None)
    except ErrorIA as e:
        sys.exit(f"Error: {e}")
    mostrar(consejo, estado["minuto"], "consulta con archivo", args.voz)
    RegistroPartida(prefijo="prueba_archivo").escribir("consejo", minuto=estado["minuto"], motivo="archivo",
                                                       resumen=resumen, consejo=consejo, **uso)
    print(f"\n({uso['modelo']}: {uso['tokens_entrada']} tokens de entrada, {uso['tokens_salida']} de salida)")
    if args.voz:
        esperar_lecturas()  # sin esto el programa se cierra antes de terminar de leer


def modo_en_vivo(args):
    try:
        ia = crear_ia(args)
        ia.comprobar()
    except ErrorIA as e:
        if e.fatal:
            sys.exit(str(e))
        print(f"Aviso: no pude comprobar la IA ({e}). Lo intentaré en la partida.")

    dd = DataDragon()
    dd.cargar_en_segundo_plano()
    detalle = "local, con Ollama" if args.local else f"esfuerzo {args.esfuerzo}"
    print(f"LoL Coach con {args.modelo} ({detalle}). Esperando a que empiece una partida... (Ctrl+C para salir)")
    en_partida = False
    registro = None
    consejo_anterior = None
    ultima_consulta = 0.0
    estaba_muerto = False
    ultimo_objetivo = -1
    terminada = False

    while True:
        data = leer_partida_en_vivo()

        if data is None:
            if en_partida:
                print(f"\nLa partida terminó. Consejos guardados en {registro.ruta}")
                print("Esperando la siguiente partida...")
                en_partida = False
            time.sleep(5)
            continue

        resumen, estado = resumir(data, dd)

        if not en_partida:
            en_partida, terminada = True, False
            registro = RegistroPartida()
            consejo_anterior = None
            ultima_consulta = float("-inf")  # primera consulta inmediata: plan de inicio
            estaba_muerto = False
            ultimo_objetivo = estado["ultimo_objetivo"]
            print(f"\nPartida detectada (minuto {estado['minuto']}).")

        if estado["terminada"]:
            if not terminada:
                print(f"\nFin de la partida: {estado['terminada']}. Consejos guardados en {registro.ruta}")
                terminada = True
            time.sleep(SONDEO_SEG)
            continue

        ahora = time.monotonic()
        recien_muerto = estado["muerto"] and not estaba_muerto
        nuevo_objetivo = estado["ultimo_objetivo"] > ultimo_objetivo
        pausa_cumplida = ahora - ultima_consulta >= MIN_ENTRE_CONSULTAS

        # Morir o un objetivo tienen prioridad sobre la revisión periódica, para que el
        # motivo que recibe la IA diga qué cambió (al morir, el prompt se centra en la compra).
        motivo = None
        if pausa_cumplida and recien_muerto:
            motivo = "acabas de morir"
        elif pausa_cumplida and nuevo_objetivo:
            motivo = "cayó un objetivo o estructura"
        elif ahora - ultima_consulta >= args.intervalo:
            motivo = "inicio de partida" if consejo_anterior is None else "revisión de cada minuto"

        if not estado["muerto"]:
            estaba_muerto = False

        if motivo:
            if args.ver_resumen:
                print("\n" + resumen)
            try:
                consejo, uso = ia.coach(args.esfuerzo, resumen, motivo, args.nota, consejo_anterior)
            except ErrorIA as e:
                print(f"\n[{estado['minuto']}] Error consultando a la IA: {e}")
                if e.fatal:
                    sys.exit(1)
                consejo = None
            ultima_consulta = ahora
            estaba_muerto = estado["muerto"]
            ultimo_objetivo = estado["ultimo_objetivo"]
            if consejo:
                mostrar(consejo, estado["minuto"], motivo, args.voz)
                registro.escribir("consejo", minuto=estado["minuto"], motivo=motivo, resumen=resumen,
                                  consejo=consejo, **uso)
                consejo_anterior = consejo

        time.sleep(SONDEO_SEG)


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    args = argumentos()
    if args.archivo:
        modo_archivo(args)
    else:
        modo_en_vivo(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nHasta luego.")
