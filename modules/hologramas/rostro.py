"""
La firma de una cara, con pura matemática: ni redes ni motores de reconocimiento.

Tu VnAct sigue detectando y siguiendo caras; esto solo contesta «¿es la misma persona?». Se endereza la cara con
los 5 puntos de YuNet, se anota en cada pedacito qué vecinos son más claros que el centro (la textura de la piel,
las cejas, la barba; la luz pareja no la cambia) y esos conteos se giran y pesan para que resalte lo que distingue
a dos personas y no lo que cambia en una misma. Ese giro (rostro.npz) se aprendió con caras inventadas.
"""

import os

import cv2
import numpy as np

LADO, CELDA = 112, 12
META = np.float32([[38.3, 51.7], [73.5, 51.5], [56, 71.7], [41.5, 92.4], [70.7, 92.2]])      # dónde caen los 5 puntos
MIN_OJOS = 20                   # píxeles entre los ojos: más chica no tiene textura que leer
MAX_GIRO = 0.28                 # la nariz corrida del centro, en distancias entre ojos: de lado no se parece ni a sí misma


def _clases():
    """Los 58 patrones que cambian de claro a oscuro a lo más una vez; los demás son ruido y van juntos."""
    tabla, k = np.full(256, 58, np.uint8), 0
    for i in range(256):
        b = [(i >> j) & 1 for j in range(8)]
        if sum(b[j] != b[(j + 1) % 8] for j in range(8)) <= 2:
            tabla[i], k = k, k + 1
    return tabla


_UNIFORMES = _clases()
_giro = None


def _aprendido():
    global _giro
    if _giro is None:
        with np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rostro.npz")) as z:
            _giro = z["media"].astype(np.float32), z["giro"].astype(np.float32)
    return _giro


def de_frente(p):
    """¿Los 5 puntos son de una cara que se puede leer?"""
    p = np.asarray(p, np.float32)
    ojos = p[1] - p[0]
    d = float(np.linalg.norm(ojos))
    return d >= MIN_OJOS and abs(float((p[2] - (p[0] + p[1]) / 2) @ ojos)) / d ** 2 < MAX_GIRO


def enderezar(img, p):
    p = np.asarray(p, np.float32)
    a, b = p - p.mean(axis=0), META - META.mean(axis=0)
    u, s, vt = np.linalg.svd(b.T @ a)
    signo = np.array([1, np.sign(np.linalg.det(u @ vt))])
    kR = float((s * signo).sum() / (a ** 2).sum()) * (u * signo) @ vt
    A = np.hstack([kR, (META.mean(axis=0) - kR @ p.mean(axis=0))[:, None]])
    return cv2.warpAffine(img, A, (LADO, LADO), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def textura(img, p):
    """Conteos por celda, a tres distancias: 1, 2 y 3 píxeles."""
    g = cv2.GaussianBlur(cv2.cvtColor(enderezar(img, p), cv2.COLOR_BGR2GRAY), (0, 0), 0.8).astype(np.float32)
    salida = []
    for r in (1, 2, 3):
        c = np.zeros(g.shape, np.uint8)
        for j in range(8):
            a = 2 * np.pi * j / 8
            vecino = cv2.warpAffine(g, np.float32([[1, 0, -r * np.cos(a)], [0, 1, -r * np.sin(a)]]), (LADO, LADO), borderMode=cv2.BORDER_REPLICATE)
            c |= (vecino >= g - 0.5).astype(np.uint8) << j
        L = _UNIFORMES[c][8:104, 14:98]
        filas, cols = L.shape[0] // CELDA, L.shape[1] // CELDA
        celda = (np.arange(L.shape[0]) // CELDA)[:, None] * cols + np.arange(L.shape[1])[None] // CELDA
        cuenta = np.bincount((celda * 59 + L).ravel(), minlength=filas * cols * 59).astype(np.float32)
        salida.append(np.sqrt(cuenta / CELDA ** 2))
    return np.concatenate(salida)


def firma(img, p):
    """Cara → vector de largo 1, o None si está de lado o muy lejos. Dos firmas se comparan multiplicándolas."""
    if not de_frente(p):
        return None
    media, giro = _aprendido()
    v = (textura(img, p) - media) @ giro
    return (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)


def parecido(firmas, conocidas):
    """De −1 a 1: cada firma contra las 3 que más se le parecen de esa persona, y el promedio."""
    s = np.sort(np.atleast_2d(firmas) @ np.asarray(conocidas).T, axis=1)[:, -3:]
    return float(s.mean())
