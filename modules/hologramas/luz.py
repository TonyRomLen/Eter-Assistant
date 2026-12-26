"""
Modelo de luz de los hologramas. Todo se dibuja como energía (un canal, 0..1) y al final se
vuelve color, así que cuesta un tercio que dibujar en BGR:

    E      = L + α·|∇L|                         las orillas emiten más
    E_mod  = E · M(y, t) · Ω(x, y)              M = 1 − A·sen²(πy/λ + ωt)
    H      = H0 + ΔH·E_mod
    V      = E_mod^γ       S = ε / (ε + E_mod^p)    más brillo → más blanco
    salida = C + β·(C * G_σ)                    resplandor

H, S y V dependen solo de E_mod: con 256 niveles basta una tabla por color.
"""

import math

import cv2
import numpy as np

ALFA = 0.55
AMPLITUD, LAMBDA = 0.42, 5.0        # líneas de barrido: profundidad y separación en píxeles
GAMMA, EPSILON, P = 0.82, 0.42, 2.8
BETA, SIGMA = 1.05, 9.0
FASES, POR_SEGUNDO = 12, 12         # el movimiento en reposo es un ciclo de 12 estados
FONDO = 0.78                        # cuánto se deja de la cámara

#           H0°, ΔH°, saturación máxima
TONOS = {"azul": (190, 8, 1.0), "dorado": (33, 10, 1.0), "rojo": (352, 6, 1.0), "verde": (138, -8, 0.95),
         "morado": (282, 8, 0.9), "blanco": (205, 0, 0.22)}


def _tabla(h0, dh, smax):
    e = np.linspace(0, 1, 256, dtype=np.float32)
    hsv = np.stack([(h0 + dh * e) % 360, smax * EPSILON / (EPSILON + e ** P), e ** GAMMA], axis=1)
    bgr = cv2.cvtColor(hsv[:, None].astype(np.float32), cv2.COLOR_HSV2BGR)
    return np.round(np.clip(bgr, 0, 1) * 255).astype(np.uint8)


TABLAS = {n: _tabla(*v) for n, v in TONOS.items()}
PALETAS = {n: tuple(int(x) for x in t[225, 0]) for n, t in TABLAS.items()}      # (B, G, R) para líneas sueltas
# Detrás de la luz la cámara se oscurece: sobre piel o paredes claras, sumar sin esto da blanco.
_SOMBRA = np.round(255 * (1 - 0.62 * np.minimum(np.arange(256) / 150, 1) ** 0.7)).astype(np.uint8)


def energia(L):
    """E = L + α·|∇L| (uint8)."""
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3, scale=0.25)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3, scale=0.25)
    return cv2.addWeighted(L, 1.0, cv2.convertScaleAbs(cv2.magnitude(gx, gy)), ALFA, 0)


def onda(alto, fase, y0=0):
    """M(y, t). Con ωt = π·fase/FASES el ciclo cierra exacto."""
    y = np.arange(alto, dtype=np.float32) + y0
    return 1 - AMPLITUD * np.sin(math.pi * y / LAMBDA + math.pi * fase / FASES) ** 2


def por_filas(E, filas):
    """Multiplica cada fila por su ganancia (0..2)."""
    k = np.clip(filas * 128, 0, 255).astype(np.uint16)[:, None]
    return np.minimum((E * k) >> 7, 255).astype(np.uint8)


def capa(E, paleta):
    """Energía ya modulada → (luz con resplandor, sombra para el fondo)."""
    color = cv2.applyColorMap(E, TABLAS[paleta])
    h, w = E.shape
    chico = (max(1, w // 4), max(1, h // 4))
    halo = cv2.GaussianBlur(cv2.resize(color, chico, interpolation=cv2.INTER_AREA), (0, 0), SIGMA / 4)
    color = cv2.scaleAdd(cv2.resize(halo, (w, h), interpolation=cv2.INTER_LINEAR), BETA, color)
    sombra = cv2.GaussianBlur(cv2.LUT(cv2.resize(E, chico, interpolation=cv2.INTER_AREA), _SOMBRA), (0, 0), 1.0)
    return color, cv2.merge([cv2.resize(sombra, (w, h), interpolation=cv2.INTER_LINEAR)] * 3)


def sumar(img, luz, x0, y0):
    """Pega una capa ya hecha en (x0, y0). Es lo único que se paga por cuadro con todo quieto."""
    color, sombra = luz
    H, W = img.shape[:2]
    h, w = color.shape[:2]
    a, b, c, d = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if c <= a or d <= b:
        return
    corte = (slice(b - y0, d - y0), slice(a - x0, c - x0))
    zona = img[b:d, a:c]
    cv2.multiply(zona, sombra[corte], zona, scale=1 / 255)
    cv2.add(zona, color[corte], zona)


def fase_de(t):
    return int(t * POR_SEGUNDO) % FASES
