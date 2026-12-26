"""
Lo que Windows sabe de la pantalla (UI Automation, local).

- Los botones de la barra de tareas con su nombre real ("Roblox Studio", "WhatsApp"…):
  así no hay que adivinar un ícono por su dibujo.
- Qué ventana hay bajo un punto, para no picarle por error a una ventana de Éter
  (la captura no las incluye, pero siguen encima de la pantalla).
"""

import ctypes
import os
import re
from ctypes import wintypes

from utils.logger import logger
from .pantalla import Objetivo

_uia = None


def _automation():
    global _uia
    if _uia is None:
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _uia = (comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation), U)
    return _uia


def limpiar_nombre(nombre):
    """'Roblox Studio - 1 ventana de ejecución anclado' -> 'Roblox Studio'."""
    nombre = nombre.split("\n")[0].strip()
    nombre = re.sub(r"\s+-\s+\d+\s+ventanas?\b.*$", "", nombre)
    nombre = re.sub(r"\s+anclad[oa]$", "", nombre)
    return nombre.strip()


def barra_de_tareas(desplazamiento=(0, 0)):
    """[Objetivo] con los botones de la barra de tareas, en coordenadas de la captura."""
    try:
        uia, U = _automation()
        hwnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
        if not hwnd:
            return []
        cond = uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId)
        elementos = uia.ElementFromHandle(hwnd).FindAll(U.TreeScope_Descendants, cond)
        salida = []
        for i in range(elementos.Length):
            e = elementos.GetElement(i)
            r = e.CurrentBoundingRectangle
            nombre = limpiar_nombre(e.CurrentName or "")
            if nombre and r.right > r.left and r.bottom > r.top:
                salida.append(Objetivo((r.left - desplazamiento[0], r.top - desplazamiento[1],
                                        r.right - r.left, r.bottom - r.top), nombre, "texto"))
        return salida
    except Exception as e:
        logger.debug(f"Accesibles: no pude leer la barra de tareas ({e})")
        return []


def nombre_en(x, y, lista):
    """Nombre del botón accesible que contiene el punto, o None."""
    for o in lista:
        bx, by, bw, bh = o.caja
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return o.texto
    return None


# ---------------- Ventanas de Éter bajo el punto ----------------
_user32 = ctypes.windll.user32
_user32.WindowFromPoint.argtypes = [wintypes.POINT]
_user32.WindowFromPoint.restype = wintypes.HWND


def ventana_de_eter_en(x, y):
    """HWND raíz de una ventana de Éter bajo el punto (coordenadas de pantalla), o None."""
    hwnd = _user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return None
    raiz = _user32.GetAncestor(hwnd, 2)          # GA_ROOT
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(raiz, ctypes.byref(pid))
    return raiz if pid.value == os.getpid() else None


def apartar_eter(x, y):
    """
    Esconde un momento las ventanas de Éter que tapan el punto (chat o widget JARVIS).
    Devuelve los HWND escondidos, para volver a mostrarlos sin quitarte el foco.
    (Antes el chat se minimizaba, pero una ventana sin barra de tareas no siempre se deja
    minimizar y el clic caía en ella.)
    """
    escondidas = []
    for _ in range(4):
        hwnd = ventana_de_eter_en(x, y)
        if not hwnd or hwnd in escondidas:
            break
        titulo = ctypes.create_unicode_buffer(256)
        _user32.GetWindowTextW(hwnd, titulo, 256)
        _user32.ShowWindow(hwnd, 0)                      # SW_HIDE
        escondidas.append(hwnd)
        logger.info(f"Interacción: aparté «{titulo.value}», tapaba el clic")
    return escondidas


def volver_a_mostrar(escondidas):
    for hwnd in escondidas:
        _user32.ShowWindow(hwnd, 4)                      # SW_SHOWNOACTIVATE
