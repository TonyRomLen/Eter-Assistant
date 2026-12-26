"""
Música y videos: busca en YouTube con Opera y le pica a una canción o playlist.

Sin APIs: abre la página de resultados normal de YouTube en tu Opera, espera a
que cargue (comparando capturas) y le pide al módulo de interacción que le
pique al primer resultado que sirva, como lo harías tú con el mouse.
"""

import os
import re
import subprocess
import time
import webbrowser
from urllib.parse import quote_plus

from utils.logger import logger
from . import pantalla

# Filtro de YouTube para ver solo playlists (el mismo que pone su botón "Filtros")
FILTRO_PLAYLIST = "&sp=EgIQAw%3D%3D"


# Junto a un anuncio de YouTube se lee esto (OCR)
ANUNCIO = r"\b(?:patrocinado|anuncio|sponsored|promocionado)\b"


def ruta_opera():
    """opera.exe del Opera que tienes abierto; si no, Opera GX y luego Opera (según el registro de Windows)."""
    try:
        import psutil
        for proc in psutil.process_iter(["name", "exe"]):
            if (proc.info["name"] or "").lower() == "opera.exe" and proc.info["exe"]:
                return proc.info["exe"]
    except Exception:
        pass
    try:
        import winreg
        for nombre in ("Opera GXStable", "OperaStable"):
            for raiz, base in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Clients\StartMenuInternet"),
                               (winreg.HKEY_CURRENT_USER, r"Software\Clients\StartMenuInternet")):
                try:
                    with winreg.OpenKey(raiz, rf"{base}\{nombre}\shell\open\command") as k:
                        ruta = winreg.QueryValue(k, None).strip().strip('"')
                    if os.path.isfile(ruta):
                        return ruta
                except OSError:
                    continue
    except ImportError:
        pass
    return None


def url_busqueda(consulta, playlist=False):
    return f"https://www.youtube.com/results?search_query={quote_plus(consulta)}" + (FILTRO_PLAYLIST if playlist else "")


def abrir(url):
    """Abre la URL en Opera (pestaña nueva si ya está abierto). Devuelve el nombre del navegador."""
    opera = ruta_opera()
    if opera:
        subprocess.Popen([opera, url], close_fds=True)
        return "Opera GX" if "Opera GX" in opera else "Opera"
    webbrowser.open(url)
    return "tu navegador"


def traer_al_frente(titulo="YouTube"):
    """Maximiza y pone delante la ventana del navegador con YouTube (para que el clic no caiga en otra)."""
    try:
        import win32con
        import win32gui
        encontradas = []

        def ver(hwnd, _):
            t = win32gui.GetWindowText(hwnd)
            if win32gui.IsWindowVisible(hwnd) and titulo in t and "Opera" in t:
                encontradas.append(hwnd)
        win32gui.EnumWindows(ver, None)
        if encontradas:
            hwnd = encontradas[0]
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
            return True
    except Exception as e:
        logger.debug(f"Música: no pude traer la ventana al frente ({e})")
    return False


def esperar_carga(capturar, antes, maximo=15.0):
    """Espera a que la pantalla cambie y luego se quede quieta. Devuelve la última captura."""
    inicio, previa, quietas = time.monotonic(), antes, 0
    frame = antes
    while time.monotonic() - inicio < maximo:
        time.sleep(0.8)
        frame = capturar()
        if frame is None:
            continue
        if pantalla.cambio(antes, frame) > 0.05:          # ya cambió algo
            quietas = quietas + 1 if pantalla.cambio(previa, frame) < 0.01 else 0
            if quietas >= 2:
                break
        previa = frame
    return frame


def instruccion_clic(consulta, playlist):
    que = "una playlist" if playlist else "una canción o video"
    return (f"Esta es la página de resultados de YouTube para «{consulta}». Cada resultado tiene a la "
            "izquierda su PORTADA (la imagen o miniatura, tipo portada_video) y a la derecha su título y "
            f"datos. Elige el resultado que mejor sea {que} de «{consulta}» (si hay video oficial o del "
            "artista original, ese; no un remix, en vivo o cover salvo que lo pida) y dale clic al CENTRO "
            "DE SU PORTADA, no al título ni al texto. No le piques a anuncios ni patrocinados, Shorts, "
            "canales, filtros ni a la barra de búsqueda. Si un aviso, inicio de sesión o anuncio tapa los "
            "resultados, no hagas nada y dilo.")


def reproducir(consulta, interaccion, consultar_modelo, estado=lambda e: None):
    """Busca en YouTube (Opera) y le pica a un resultado. Devuelve el mensaje para el chat."""
    playlist = bool(re.search(r"\b(?:playlist|lista(?:s)? de reproduccion|mix)\b",
                                            pantalla.normalizar(consulta)))
    consulta_limpia = re.sub(r"(?i)\b(?:una |la |el )?(?:playlist|lista de reproducci[oó]n)\b(?: de| del)?",
                                           "", consulta).strip() or consulta
    antes = interaccion.capturar()
    navegador = abrir(url_busqueda(consulta_limpia, playlist))
    logger.info(f"Música: busco {consulta_limpia!r} (playlist={playlist}) en {navegador}")
    estado("actuando")
    esperar_carga(interaccion.capturar, antes)
    traer_al_frente()
    time.sleep(1.0)
    resultado = interaccion.ejecutar(instruccion_clic(consulta_limpia, playlist), consultar_modelo, estado,
                                   verificar=False, evitar=ANUNCIO)
    return f"🎵 Busqué «{consulta_limpia}» en YouTube con {navegador}.\n{resultado}"
