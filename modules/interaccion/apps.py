"""
Abrir una app por su nombre, sin tocar la pantalla si se puede:
1. Si está en la barra de tareas (nombre de Windows), clic en su botón.
2. Si no, su acceso directo del menú Inicio o del escritorio.
"mi navegador" = el Opera que usas (GX si está).
"""

import difflib
import glob
import os
import re
import unicodedata

from utils.logger import logger

NAVEGADOR = re.compile(r"\b(?:mi )?(?:navegador|browser|internet)\b|\bopera\b", re.IGNORECASE)


def _norm(texto):
    texto = unicodedata.normalize("NFKD", texto.lower())
    return re.sub(r"\s+", " ", "".join(c for c in texto if not unicodedata.combining(c))).strip()


def accesos_directos():
    """{nombre normalizado: ruta .lnk} del menú Inicio y el escritorio."""
    carpetas = [
        os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
        os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.path.expanduser("~"), "Desktop"),
        os.path.join(os.path.expanduser("~"), "OneDrive", "Escritorio"),
        os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
        os.path.expandvars(r"%PUBLIC%\Desktop"),
    ]
    encontrados = {}
    for carpeta in carpetas:
        for ruta in glob.glob(os.path.join(carpeta, "**", "*.lnk"), recursive=True):
            nombre = _norm(os.path.splitext(os.path.basename(ruta))[0])
            if not re.search(r"\b(?:uninstall|desinstalar|readme|help|ayuda|website)\b", nombre):
                encontrados.setdefault(nombre, ruta)
    return encontrados


def elegir(nombre, opciones):
    """El nombre de la lista que mejor coincide con lo pedido, o None."""
    buscado = _norm(nombre)
    if not buscado or not opciones:
        return None
    normales = {_norm(o): o for o in opciones}
    if buscado in normales:
        return normales[buscado]
    contiene = [n for n in normales if re.search(rf"\b{re.escape(buscado)}\b", n)]
    if contiene:
        return normales[min(contiene, key=len)]
    cerca = difflib.get_close_matches(buscado, list(normales), n=1, cutoff=0.75)
    return normales[cerca[0]] if cerca else None


def abrir(nombre, barra=(), picar=None, lanzar=os.startfile):
    """
    barra: [Objetivo] botones de la barra de tareas (texto = nombre de Windows).
    picar(objetivo): hace clic en un botón. lanzar(ruta): abre un ejecutable o acceso directo.
    Devuelve lo que hizo, o None si no encontró la app.
    """
    if NAVEGADOR.search(nombre):
        en_barra = next((o for o in barra if re.search(r"\bopera\b", o.texto, re.IGNORECASE)), None)
        if en_barra and picar:
            picar(en_barra)
            return f"abrí {en_barra.texto} desde la barra de tareas"
        from .musica import ruta_opera
        ruta = ruta_opera()
        if ruta:
            lanzar(ruta)
            return f"abrí {os.path.basename(os.path.dirname(ruta)) or 'Opera'}"
    boton = elegir(nombre, [o.texto for o in barra])
    if boton and picar:
        picar(next(o for o in barra if o.texto == boton))
        return f"abrí {boton} desde la barra de tareas"
    accesos = accesos_directos()
    elegido = elegir(nombre, list(accesos))
    if elegido:
        lanzar(accesos[elegido])
        return f"abrí {os.path.splitext(os.path.basename(accesos[elegido]))[0]}"
    logger.info(f"Interacción: no encontré la app «{nombre}»")
    return None
