"""
Texturas de holograma hechas solo con funciones matemáticas (ningún archivo de imagen).

Cada textura es un mapa de intensidad de 0 a 1: distancias a hexágonos, anillos en
coordenadas polares, pistas de circuito con un hash… El color lo pone luz.py.
"""

import numpy as np

LADO = 256


def _malla(lado=LADO):
    eje = (np.arange(lado, dtype=np.float32) + 0.5) / lado
    return np.meshgrid(eje, eje)            # u, v en 0..1


def _azar(a, b, semilla=0.0):
    """Hash clásico de shader: un número 0..1 estable por celda."""
    s = np.sin(a * 127.1 + b * 311.7 + semilla * 74.7) * 43758.5453
    return s - np.floor(s)


def _linea(distancia, ancho):
    return np.exp(-(distancia / ancho) ** 2)


def hexagonos(u, v, frecuencia=9.0, semilla=0.0):
    """Panal: bordes brillantes y algunas celdas encendidas."""
    x, y = u * frecuencia, v * frecuencia
    rx, ry = 1.0, 1.7320508
    ax, ay = np.mod(x, rx) - rx / 2, np.mod(y, ry) - ry / 2
    bx, by = np.mod(x - rx / 2, rx) - rx / 2, np.mod(y - ry / 2, ry) - ry / 2
    cerca_a = ax * ax + ay * ay < bx * bx + by * by
    gx, gy = np.where(cerca_a, ax, bx), np.where(cerca_a, ay, by)
    borde = 0.5 - np.maximum(np.abs(gx) * 0.5 + np.abs(gy) * 0.8660254, np.abs(gx))
    celda = _azar(np.round((x - gx) * 2), np.round((y - gy) * 2), semilla)
    return 0.55 * _linea(borde, 0.045) + np.where(celda > 0.82, 0.28 * np.clip(borde * 3, 0, 1), 0)


def reticula(u, v, divisiones=16, ancho=0.05):
    du = np.abs(np.mod(u * divisiones + 0.5, 1) - 0.5)
    dv = np.abs(np.mod(v * divisiones + 0.5, 1) - 0.5)
    return np.maximum(_linea(du, ancho), _linea(dv, ancho))


def marco(u, v):
    """Contorno fino y escuadras gruesas en las esquinas."""
    orilla = np.minimum(np.minimum(u, 1 - u), np.minimum(v, 1 - v))
    esquina = np.maximum(np.minimum(u, 1 - u), np.minimum(v, 1 - v)) < 0.2
    return 0.7 * _linea(orilla - 0.035, 0.006) + np.where(esquina, _linea(orilla - 0.07, 0.012), 0)


def anillos(u, v):
    """Reactor: círculos concéntricos, marcas de graduación y arcos cortados."""
    x, y = u - 0.5, v - 0.5
    r, ang = np.hypot(x, y), np.arctan2(y, x) / (2 * np.pi) + 0.5
    total = np.zeros_like(u)
    for radio, ancho, fuerza in ((0.09, 0.012, 1.0), (0.17, 0.005, 0.8), (0.30, 0.005, 0.9), (0.40, 0.004, 0.6)):
        total += fuerza * _linea(r - radio, ancho)
    total += np.where((np.mod(ang * 10, 1) < 0.62) & (np.abs(r - 0.235) < 0.03), 0.42, 0)       # segmentos
    total += np.where((np.mod(ang * 60, 1) < 0.28) & (np.abs(r - 0.35) < 0.018), 0.65, 0)       # graduación
    total += np.where((np.mod(ang * 3 + 0.1, 1) < 0.4), _linea(r - 0.44, 0.008), 0)             # arcos
    return total + 0.5 * np.exp(-(r / 0.05) ** 2)


def circuito(u, v, celdas=10, semilla=3.0):
    """Pistas: cada celda decide con el hash por qué lados pasa corriente; nodos en los cruces."""
    x, y = u * celdas, v * celdas
    i, j = np.floor(x), np.floor(y)
    fx, fy = x - i - 0.5, y - j - 0.5
    h, w = _azar(i, j, semilla) > 0.42, _azar(j, i, semilla + 5) > 0.5
    total = np.where(h, _linea(fy, 0.055), 0) * 0.7
    total = np.maximum(total, np.where(w, _linea(fx, 0.055), 0) * 0.7)
    nodo = np.hypot(fx, fy)
    return np.maximum(total, np.where(h & w, _linea(nodo - 0.17, 0.05) + _linea(nodo, 0.07), 0))


def _crear_bases():
    u, v = _malla()
    fondo = 0.075 + 0.05 * reticula(u, v, 32, 0.09)
    bases = {
        "panal": fondo + hexagonos(u, v) + marco(u, v),
        "reactor": fondo + 0.22 * reticula(u, v, 8, 0.03) + anillos(u, v) + marco(u, v),
        "circuito": fondo + circuito(u, v) + marco(u, v),
    }
    return {n: (np.clip(b, 0, 1) * 255).astype(np.uint8) for n, b in bases.items()}


BASES = _crear_bases()
VARIANTES = tuple(BASES)
