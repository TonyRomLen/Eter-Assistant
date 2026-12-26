"""
Hacia dónde miras, sin modelo extra: YuNet da dónde están los ojos y la pupila sale de los
gradientes de la imagen. El borde del iris es un círculo, así que sus gradientes apuntan
todos hacia afuera desde el mismo punto: ese punto es la pupila.

La mirada junta dos cosas: cuánto se corrió la pupila dentro del ojo y cuánto giró la cabeza
(posición de la nariz entre los ojos). Los primeros cuadros, viendo a la cámara, fijan el centro.
"""

import math

import cv2
import numpy as np

from . import luz
from .figuras import Holograma, flecha, rot
from .gestos import UnEuro

ANCHO, ALTO = 60, 34        # recorte normalizado de cada ojo


def recorte(gris, centro, ang, ancho_real, ancho, alto):
    """Zona enderezada (sin la inclinación de la cabeza) y a tamaño fijo."""
    k = ancho / ancho_real
    c, s = math.cos(-ang) * k, math.sin(-ang) * k
    M = np.array([[c, -s, ancho / 2 - c * centro[0] + s * centro[1]],
                  [s, c, alto / 2 - s * centro[0] - c * centro[1]]], np.float32)
    return cv2.warpAffine(gris, M, (ancho, alto), flags=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)


def recorte_ojo(gris, centro, ang, d):
    """Un ojo: 0.62·d de ancho, con d = distancia entre ojos."""
    return recorte(gris, centro, ang, 0.62 * d, ANCHO, ALTO)


ANTIFAZ = (128, 72)         # zona de ojos, cejas y nariz: 2.1·d de ancho
MARGEN = 9                  # cuánto se busca hacia cada lado
_MASCARA = np.ones((ANTIFAZ[1] - 2 * MARGEN, ANTIFAZ[0] - 2 * MARGEN), np.float32)
for _lado in (-1, 1):       # los ojos no cuentan: si la pupila entrara aquí, cancelaría la mirada
    cv2.ellipse(_MASCARA, (round(_MASCARA.shape[1] / 2 + _lado * ANTIFAZ[0] / 4.2), _MASCARA.shape[0] // 2),
                (17, 10), 0, 0, 360, 0.0, -1)


def corrimiento(referencia, antifaz):
    """(dx, dy, parecido): cuánto se movió la cara dentro del recorte, con subpíxel."""
    r = cv2.matchTemplate(antifaz, referencia[MARGEN:-MARGEN, MARGEN:-MARGEN], cv2.TM_CCOEFF_NORMED, mask=_MASCARA)
    r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, mejor, _, (x, y) = cv2.minMaxLoc(r)

    def fino(menos, centro, mas):
        curva = menos - 2 * centro + mas
        return 0.5 * (menos - mas) / curva if curva < -1e-6 else 0.0
    dx = fino(r[y, x - 1], r[y, x], r[y, x + 1]) if 0 < x < r.shape[1] - 1 else 0.0
    dy = fino(r[y - 1, x], r[y, x], r[y + 1, x]) if 0 < y < r.shape[0] - 1 else 0.0
    return x + dx - MARGEN, y + dy - MARGEN, mejor


_XX, _YY = np.meshgrid(np.arange(ANCHO, dtype=np.float32), np.arange(ALTO, dtype=np.float32))
_CX, _CY = [a[5:-5:2, 8:-8:2].ravel() for a in (_XX, _YY)]      # candidatos a centro de pupila


def pupila(ojo):
    """(x, y, confianza) en el recorte. Promedia (dirección · gradiente)² con preferencia por lo oscuro."""
    g = cv2.GaussianBlur(ojo, (0, 0), 1.4).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    m = mag > max(8.0, mag.mean() + 0.45 * mag.std())
    if m.sum() < 25:
        return ANCHO / 2, ALTO / 2, 0.0
    px, py, ux, uy = _XX[m], _YY[m], gx[m] / mag[m], gy[m] / mag[m]
    dx, dy = px[None] - _CX[:, None], py[None] - _CY[:, None]
    r = np.hypot(dx, dy) + 1e-3
    punto = np.maximum((dx * ux + dy * uy) / r, 0) ** 2
    punto *= np.exp(-((r - 9.5) / 4.5) ** 2)                    # radio típico del iris en el recorte
    oscuro = cv2.GaussianBlur(g, (0, 0), 3.0)[5:-5:2, 8:-8:2].ravel()
    lo, hi = float(oscuro.min()), float(oscuro.max())
    peso = 1.15 - (oscuro - lo) / (hi - lo + 1e-3)
    centro = np.exp(-((_CX - ANCHO / 2) / 17) ** 2 - ((_CY - ALTO / 2) / 8) ** 2)   # las cejas no cuentan
    puntaje = punto.sum(axis=1) * peso ** 1.5 * centro
    mejor = float(puntaje.max())
    if mejor <= 0:
        return ANCHO / 2, ALTO / 2, 0.0
    w = np.clip(puntaje - 0.86 * mejor, 0, None)                # promedio de la cima: precisión de subpíxel
    return float((w * _CX).sum() / w.sum()), float((w * _CY).sum() / w.sum()), min(1.0, (hi - lo) / 55)


class Mirada:
    CALIBRAR = 25           # cuadros viendo a la cámara

    def __init__(self):
        self.filtro = UnEuro(1.1, 0.6)
        self.valor = np.zeros(2, np.float32)        # x, y en -1..1 aprox (derecha y abajo de la imagen)
        self.recalibrar()
        self.visto = -9.0
        self.centro = None

    def recalibrar(self):
        self.muestras, self.cero, self.referencia = [], None, None
        self.ultimo = np.zeros(2)

    @property
    def lista(self):
        return self.cero is not None

    def actualizar(self, frame, puntos, t, espejo=True):
        """puntos: los 5 de YuNet (dos ojos, nariz, boca) en píxeles de `frame`. None = sin cara."""
        if puntos is None:
            return
        # La pupila se mide contra los puntos de ESTE cuadro (los suavizados van atrasados y sesgan);
        # lo suave es solo el lugar donde se dibujan las flechas y el valor final.
        p = np.asarray(puntos, np.float32)
        a, b = sorted((p[0], p[1]), key=lambda q: q[0])         # a: el de la izquierda de la imagen
        d = float(np.linalg.norm(b - a))
        if d < 18:
            return
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        self.visto, self.d, self.ang = t, d, ang
        self.centro = a if espejo else b                        # tu ojo izquierdo
        x0, y0 = np.maximum(np.minimum(a, b) - d * 0.75, 0).astype(int)
        x1, y1 = (np.maximum(a, b) + d * 0.75).astype(int)
        gris = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        if gris.size == 0:
            return
        lecturas = [pupila(recorte_ojo(gris, q - [x0, y0], ang, d)) for q in (a, b)]
        conf = min(l[2] for l in lecturas)
        ojo = np.mean([[l[0] - ANCHO / 2, l[1] - ALTO / 2] for l in lecturas], axis=0) / (ANCHO / 2)
        medio, eje = (a + b) / 2, np.array([math.cos(ang), math.sin(ang)])
        # YuNet se equivoca 1-2 px por cuadro y eso parecería mirada: se mide contra la cara misma,
        # viendo cuánto se corrió el antifaz (cejas, nariz, pómulos) respecto al primero.
        antifaz = recorte(gris, medio - [x0, y0], ang, 2.1 * d, *ANTIFAZ).astype(np.float32)
        if self.referencia is None:
            self.referencia = antifaz
        sx, sy, parecido = corrimiento(self.referencia, antifaz)
        if parecido > 0.55:
            ojo = ojo - np.array([sx, sy]) * (2.1 / ANTIFAZ[0]) * (2 / 0.62)
        nariz = p[2] - medio
        cabeza = np.array([nariz @ eje, nariz @ np.array([-eje[1], eje[0]])]) / d
        lectura = np.concatenate([ojo, cabeza])
        if self.cero is None:
            if conf > 0.35:
                self.muestras.append(lectura)
            if len(self.muestras) >= self.CALIBRAR:
                self.cero = np.median(self.muestras, axis=0)
            return
        dif = lectura - self.cero
        if conf < 0.35 or abs(dif[1]) > 0.45:                   # parpadeo: se queda la última
            dif[:2] = self.ultimo
        self.ultimo = dif[:2].copy()
        crudo = np.array([dif[0] * 3.4 + dif[2] * 2.3, dif[1] * 6.0 + dif[3] * 2.6])
        self.valor = np.clip(self.filtro(crudo, t), -1, 1)

    def nombre(self):
        """'arriba izquierda', 'centro'… (izquierda = tu izquierda, viéndote en espejo)."""
        x, y = self.valor
        partes = (["arriba"] if y < -0.25 else ["abajo"] if y > 0.25 else []) + \
                 (["izquierda"] if x < -0.25 else ["derecha"] if x > 0.25 else [])
        return " ".join(partes) or "centro"


class FlechasMirada:
    """Cuatro flechas que orbitan tu ojo izquierdo; el anillo se inclina hacia donde miras."""

    def __init__(self):
        v, c = flecha()
        self.flechas = [Holograma("flecha", v, c, (0, 0), 20, "azul", base=False) for _ in range(4)]
        self.angulo, self.visible = 0.0, 0.0
        self.filtro = UnEuro(3.0, 0.03)

    def pintar(self, img, mirada, t, dt):
        hay = mirada.centro is not None and t - mirada.visto < 0.4
        self.visible += (float(hay) - self.visible) * (1 - math.exp(-dt * 8))
        if self.visible < 0.03 or mirada.centro is None:
            return
        gx, gy = mirada.valor if mirada.lista else (0.0, 0.0)
        fuerza = min(1.0, math.hypot(gx, gy))
        self.angulo += dt * (1.5 + 1.2 * fuerza)
        d = mirada.d
        ojo = self.filtro(mirada.centro, t)
        centro = ojo + np.array([gx, gy], np.float32) * 0.10 * d
        radio = 0.46 * d * (1.6 - 0.6 * self.visible)               # al aparecer se cierra sobre el ojo
        incl = rot("y", -0.75 * gx) @ rot("x", 0.75 * gy)           # el anillo encara hacia la mirada
        hacia = math.atan2(gy, gx)
        s = int(radio * 1.9) + 8                                    # todo cabe en un recorte chico alrededor del ojo
        x0, y0 = int(centro[0]) - s, int(centro[1]) - s
        c = np.array([s, s], np.float32) + (centro - np.floor(centro))
        capas = {"azul": np.zeros((2 * s, 2 * s), np.uint8), "dorado": None}
        arcos = []
        for r, cortes, vel in ((0.70, 3, -0.8), (1.36, 6, 0.5)):    # anillos finos de referencia
            for k in range(cortes):
                a = np.linspace(0, 2 * math.pi / cortes * 0.7, 14) + t * vel + 2 * math.pi * k / cortes
                p = np.stack([r * np.cos(a), r * np.sin(a), 0 * a], axis=1).astype(np.float32) @ incl.T
                arcos.append(np.round((c + p[:, :2] * radio) * 8).astype(np.int32))
        cv2.polylines(capas["azul"], arcos, False, 165, 1, cv2.LINE_AA, 3)
        for k, f in enumerate(self.flechas):
            a = self.angulo + k * math.pi / 2
            p = incl @ np.array([math.cos(a), math.sin(a), 0], np.float32)
            alineada = max(0.0, math.cos(a - hacia)) ** 3 * min(1.0, fuerza * 2.2) if fuerza > 0.12 else 0.0
            f.escala = min(39.0, max(6.0, radio * (0.24 + 0.12 * alineada) * (1 - 0.35 * float(p[2]))))
            f.R = (incl @ rot("z", a) @ rot("x", 0.5 * math.sin(t * 2 + k))).astype(np.float32)
            color = "dorado" if alineada > 0.5 else "azul"          # la que apunta a donde miras se enciende
            if capas[color] is None:
                capas[color] = np.zeros((2 * s, 2 * s), np.uint8)
            f.dibujar_energia(capas[color], *(c + p[:2] * radio * (1 + 0.16 * alineada)))
        filas = luz.onda(2 * s, luz.fase_de(t)) * self.visible
        for color, E in capas.items():
            if E is not None:
                luz.sumar(img, luz.capa(luz.por_filas(E, filas), color), x0, y0)
