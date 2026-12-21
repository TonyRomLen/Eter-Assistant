"""
Mouse y teclado: lo único que toca de verdad tu equipo.

Las coordenadas son píxeles de la captura del monitor principal (las mismas que
miden tus algoritmos de visión). Mover el mouse a una esquina detiene todo
(seguro de PyAutoGUI).
"""

import ctypes
import time
from ctypes import wintypes

import pyautogui

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

try:
    import mss
    with mss.mss() as _s:
        _MONITOR = _s.monitors[1]
    DESPLAZAMIENTO = (_MONITOR["left"], _MONITOR["top"])
except Exception:
    DESPLAZAMIENTO = (0, 0)


def a_pantalla(x, y):
    return int(x + DESPLAZAMIENTO[0]), int(y + DESPLAZAMIENTO[1])


def clic(x, y, boton="left", veces=1):
    x, y = a_pantalla(x, y)
    pyautogui.moveTo(x, y, duration=0.15)
    pyautogui.click(x, y, clicks=veces, interval=0.08, button=boton)


def desplazar(x, y, direccion):
    x, y = a_pantalla(x, y)
    pyautogui.moveTo(x, y, duration=0.1)
    pyautogui.scroll(-600 if direccion == "abajo" else 600)


_TECLAS = {
    "enter": "enter", "intro": "enter", "entrar": "enter", "tab": "tab", "tabulador": "tab",
    "escape": "esc", "esc": "esc", "espacio": "space", "borrar": "backspace", "retroceso": "backspace",
    "suprimir": "delete", "arriba": "up", "abajo": "down", "izquierda": "left", "derecha": "right",
    "control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift", "mayus": "shift", "windows": "win",
    "inicio": "home", "fin": "end", "f5": "f5",
}


def tecla(combinacion):
    """'enter', 'ctrl+s', 'alt+f4'..."""
    partes = [_TECLAS.get(p.strip().lower(), p.strip().lower()) for p in combinacion.replace(" ", "+").split("+") if p.strip()]
    if partes:
        pyautogui.hotkey(*partes)


# ---------------- Escribir con acentos y ñ (sin tocar el portapapeles) ----------------
class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("relleno", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def escribir(texto):
    """Teclea el texto letra por letra como Unicode."""
    for letra in texto:
        if letra == "\n":
            pyautogui.press("enter")
            continue
        datos = letra.encode("utf-16-le")          # emojis: dos unidades UTF-16
        for codigo in (int.from_bytes(datos[i:i + 2], "little") for i in range(0, len(datos), 2)):
            for flags in (0x0004, 0x0004 | 0x0002):     # KEYEVENTF_UNICODE (+ KEYUP)
                entrada = _INPUT(type=1)
                entrada.ki = _KEYBDINPUT(0, codigo, flags, 0, 0)
                ctypes.windll.user32.SendInput(1, ctypes.byref(entrada), ctypes.sizeof(_INPUT))
        time.sleep(0.01)
