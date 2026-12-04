"""Envío del reporte de la partida a tu propio correo, con tu cuenta (SMTP).

Gmail, Yahoo e iCloud no aceptan la contraseña normal de la cuenta para esto: piden una "contraseña de
aplicación" (en Gmail, con la verificación en 2 pasos activada, en myaccount.google.com/apppasswords).
La contraseña se guarda en el Administrador de credenciales de Windows (keyring), nunca en un archivo.
El correo sale de tu cuenta hacia tu misma dirección: la app no usa ningún servidor intermedio.
"""

import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

# dominio -> (servidor, puerto, "ssl" o "starttls")
SERVIDORES = {
    "gmail.com": ("smtp.gmail.com", 465, "ssl"),
    "googlemail.com": ("smtp.gmail.com", 465, "ssl"),
    "yahoo.com": ("smtp.mail.yahoo.com", 465, "ssl"),
    "yahoo.es": ("smtp.mail.yahoo.com", 465, "ssl"),
    "yahoo.com.mx": ("smtp.mail.yahoo.com", 465, "ssl"),
    "yahoo.com.ar": ("smtp.mail.yahoo.com", 465, "ssl"),
    "icloud.com": ("smtp.mail.me.com", 587, "starttls"),
    "me.com": ("smtp.mail.me.com", 587, "starttls"),
}
ENLACE_GMAIL = "https://myaccount.google.com/apppasswords"
ENLACE_2PASOS = "https://myaccount.google.com/signinoptions/twosv"  # sin esto, Google no ofrece contraseñas de aplicación
TIEMPO_MAXIMO = 30  # segundos
CORREO_VALIDO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ErrorCorreo(Exception):
    pass


def normalizar(correo):
    """La dirección limpia, o lanza ErrorCorreo si no es válida o su servidor no se conoce."""
    correo = (correo or "").strip()
    if not CORREO_VALIDO.match(correo) or len(correo) > 200:
        raise ErrorCorreo("Esa dirección de correo no es válida.")
    usuario, dominio = correo.rsplit("@", 1)
    dominio = dominio.lower()
    if dominio not in SERVIDORES:
        raise ErrorCorreo("Por ahora el envío funciona con Gmail, Yahoo e iCloud. Usa una dirección de uno de ellos.")
    return f"{usuario}@{dominio}"


def limpiar_clave(clave):
    # Google muestra la contraseña de aplicación en grupos ("abcd efgh ijkl mnop"): los espacios sobran.
    return re.sub(r"\s+", "", clave or "")


def _conectar(correo, clave):
    servidor, puerto, modo = SERVIDORES[correo.rsplit("@", 1)[1]]
    contexto = ssl.create_default_context()
    try:
        if modo == "ssl":
            smtp = smtplib.SMTP_SSL(servidor, puerto, timeout=TIEMPO_MAXIMO, context=contexto)
        else:
            smtp = smtplib.SMTP(servidor, puerto, timeout=TIEMPO_MAXIMO)
            smtp.starttls(context=contexto)
        smtp.login(correo, limpiar_clave(clave))
        return smtp
    except smtplib.SMTPAuthenticationError as e:
        raise ErrorCorreo(
            "El servidor de correo no aceptó la contraseña. Tiene que ser una contraseña de aplicación "
            "(16 letras), no la contraseña normal de tu cuenta; en Gmail, además, la verificación en 2 pasos "
            "debe estar activada.") from e
    except (smtplib.SMTPException, OSError, socket.timeout) as e:
        raise ErrorCorreo(f"No pude conectar con el servidor de correo ({e}). Revisa tu conexión a internet.") from e


def comprobar(correo, clave):
    """Inicia sesión y la cierra, sin enviar nada. Lanza ErrorCorreo si algo falla."""
    smtp = _conectar(normalizar(correo), clave)
    try:
        smtp.quit()
    except (smtplib.SMTPException, OSError):
        pass


def enviar(correo, clave, asunto, texto, html=None):
    """Envía un correo a tu propia dirección (texto plano y, si se da, HTML). Lanza ErrorCorreo."""
    correo = normalizar(correo)
    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje["From"] = f"LoL Coach <{correo}>"
    mensaje["To"] = correo
    mensaje["Date"] = formatdate(localtime=True)
    mensaje["Message-ID"] = make_msgid(domain="lolcoach.local")
    mensaje.set_content(texto)
    if html:
        mensaje.add_alternative(html, subtype="html")
    smtp = _conectar(correo, clave)
    try:
        smtp.send_message(mensaje)
    except (smtplib.SMTPException, OSError) as e:
        raise ErrorCorreo(f"El servidor de correo no aceptó el mensaje ({e}).") from e
    finally:
        try:
            smtp.quit()
        except (smtplib.SMTPException, OSError):
            pass
