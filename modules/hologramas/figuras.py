"""
Figuras 3D dibujadas como hologramas de luz.

Cada figura se dibuja como energía (ver luz.py): se ven las caras de atrás a través de las de
enfrente y las orillas brillan más. Quieta, no se vuelve a dibujar: guarda los estados de su
ciclo y los repite hasta que la muevas, la gires o le cambies el tamaño o el color.
"""

import math

import cv2
import numpy as np

from . import luz
from .luz import PALETAS
from .texturas import BASES, VARIANTES
from .vn_act import (Figura3D, crear_cilindro, crear_cubo, crear_octaedro, crear_piramide,
                     crear_prisma_triangular)

DISTANCIA = 4.2             # del ojo a la figura, en radios
INCLINACION = 0.32          # la cámara mira un poco desde arriba
MAX_CARAS_TEXTURA = 16      # con más caras (esfera, toro) se pinta luz lisa por cara
PISO = 1.95                 # altura de la base, en radios
CHICAS = {n: cv2.resize(b, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) for n, b in BASES.items()}


def rot(eje, a):
    c, s = math.cos(a), math.sin(a)
    return np.array({"x": [[1, 0, 0], [0, c, -s], [0, s, c]],
                     "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
                     "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[eje], dtype=np.float32)


VISTA = rot("x", INCLINACION)


# ---------------- Mallas nuevas (las 5 originales vienen de vn_act) ----------------
def crear_prisma(lados, alto=1.0):
    ang = [2 * math.pi * i / lados for i in range(lados)]
    v = [[math.cos(a), y, math.sin(a)] for y in (-alto, alto) for a in ang]
    caras = [[i, (i + 1) % lados, lados + (i + 1) % lados, lados + i] for i in range(lados)]
    return np.array(v, np.float32), caras + [list(range(lados)), list(range(lados, 2 * lados))]


def crear_cono(lados=14):
    v = [[math.cos(2 * math.pi * i / lados), 1, math.sin(2 * math.pi * i / lados)] for i in range(lados)] + [[0, -1.2, 0]]
    return np.array(v, np.float32), [[i, (i + 1) % lados, lados] for i in range(lados)] + [list(range(lados))]


def crear_esfera(meridianos=16, paralelos=9):
    v = [[0, -1.15, 0], [0, 1.15, 0]]
    for p in range(1, paralelos):
        f = math.pi * p / paralelos
        v += [[1.15 * math.sin(f) * math.cos(2 * math.pi * m / meridianos), -1.15 * math.cos(f),
               1.15 * math.sin(f) * math.sin(2 * math.pi * m / meridianos)] for m in range(meridianos)]
    i = lambda p, m: 2 + (p - 1) * meridianos + m % meridianos
    caras = []
    for m in range(meridianos):
        caras += [[0, i(1, m), i(1, m + 1)], [1, i(paralelos - 1, m), i(paralelos - 1, m + 1)]]
        caras += [[i(p, m), i(p, m + 1), i(p + 1, m + 1), i(p + 1, m)] for p in range(1, paralelos - 1)]
    return np.array(v, np.float32), caras


def crear_icosaedro():
    f = (1 + 5 ** 0.5) / 2
    v = np.array([[-1, f, 0], [1, f, 0], [-1, -f, 0], [1, -f, 0], [0, -1, f], [0, 1, f], [0, -1, -f], [0, 1, -f],
                  [f, 0, -1], [f, 0, 1], [-f, 0, -1], [-f, 0, 1]], np.float32) / 1.65
    caras = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6],
             [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10],
             [8, 6, 7], [9, 8, 1]]
    return v, caras


def crear_toro(n=20, m=8, r=0.38):
    v = [[(0.95 + r * math.cos(b)) * math.cos(a), r * math.sin(b), (0.95 + r * math.cos(b)) * math.sin(a)]
         for a in (2 * math.pi * i / n for i in range(n)) for b in (2 * math.pi * j / m for j in range(m))]
    caras = [[i * m + j, i * m + (j + 1) % m, (i + 1) % n * m + (j + 1) % m, (i + 1) % n * m + j]
             for i in range(n) for j in range(m)]
    return np.array(v, np.float32), caras


def extruir(puntos, cerrado=True, grosor=0.35):
    """Un dibujo plano → sólido. Abierto: una pared que sigue la línea."""
    p = np.array(puntos, np.float32)
    p = p - (p.min(axis=0) + p.max(axis=0)) / 2
    radio = float(np.abs(p).max()) or 1.0
    p, n = p / radio, len(p)
    v = np.array([[x, y, z] for z in (-grosor, grosor) for x, y in p], np.float32)
    caras = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n if cerrado else n - 1)]
    if cerrado:
        caras += [list(range(n)), list(range(n, 2 * n))]
    return v, caras, radio


def flecha():
    """Punta de flecha en el plano XY, apuntando a +X, con grosor."""
    v, caras, _ = extruir([[1, 0], [-0.7, 0.8], [-0.25, 0], [-0.7, -0.8]], grosor=0.16)
    return v, caras


FIGURAS = {
    "cubo": crear_cubo, "piramide": crear_piramide, "cilindro": lambda: crear_cilindro(n=14),
    "prisma": crear_prisma_triangular, "octaedro": lambda: crear_octaedro(1.35), "esfera": crear_esfera,
    "cono": crear_cono, "hexagono": lambda: crear_prisma(6), "pentagono": lambda: crear_prisma(5),
    "icosaedro": crear_icosaedro, "anillo": crear_toro,
}


class Cara:
    """Cara con su normal hacia afuera y el rectángulo 3D donde se pega la textura."""

    def __init__(self, idx, vertices, variante):
        self.idx, self.variante = list(idx), variante
        p = vertices[self.idx]
        sig = np.roll(p, -1, axis=0)
        n = np.cross(p, sig).sum(axis=0)                    # Newell: sirve con cualquier polígono
        self.normal = n / (np.linalg.norm(n) + 1e-9)
        self.centro = p.mean(axis=0)
        e1 = p[1] - p[0]
        e1 = e1 / (np.linalg.norm(e1) + 1e-9)
        e2 = np.cross(self.normal, e1)
        a, b = (p - p[0]) @ e1, (p - p[0]) @ e2
        self.marco = np.array([p[0] + x * e1 + y * e2 for x, y in (
            (a.min(), b.min()), (a.max(), b.min()), (a.max(), b.max()), (a.min(), b.max()))], np.float32)


def _arreglos(malla):
    """Normales, centros, aristas y las caras de cada arista, en arreglos: se calcula una vez por malla."""
    if getattr(malla, "_arr", None) is None:
        malla._arr = (np.array([c.normal for c in malla.mallas], np.float32).reshape(-1, 3),
                      np.array([c.centro for c in malla.mallas], np.float32).reshape(-1, 3),
                      np.array([a for a, _ in malla.aristas], np.int32).reshape(-1, 2),
                      np.array([(k[0], k[-1]) for _, k in malla.aristas], np.int32).reshape(-1, 2))
    return malla._arr


class Holograma(Figura3D):
    """La Figura3D de VnAct (misma posición, escala y rotación) con aspecto de holograma."""
    sin_piso = False                                        # con física no lleva base
    vel, omega, apoyada, guiada = None, 0.0, False, 0.0     # ver fisica.py
    mm, version = None, 0                                   # ver medidas.py
    ancla, oculta, prof = None, False, None                 # ver cuerpo.py

    def __init__(self, nombre, vertices, caras, centro_px, escala_px=110.0, paleta="azul", base=True):
        super().__init__(nombre, np.asarray(vertices, np.float32), caras, centro_px, escala_px)
        self.paleta, self.base = paleta, base
        self.objetivo = self.centro.copy()
        self.escala_objetivo = self.escala
        self.giro = 0.0                                     # rad/s sobre su eje; quieta no cuesta nada
        if base:
            self.R = rot("y", 0.6)
        self._clave, self._E, self._estados, self._ultima = None, None, {}, None
        self.turno = 0
        self._pisos = (None, {})
        self.nacio, self.muere = None, None
        self.vuelo = None                                   # px/s cuando la lanzaste
        self.mallas = [Cara(c, self.vertices, VARIANTES[i % len(VARIANTES)]) for i, c in enumerate(caras)]
        cuenta = {}
        for k, c in enumerate(self.mallas):
            for a, b in zip(c.idx, c.idx[1:] + c.idx[:1]):
                cuenta.setdefault((min(a, b), max(a, b)), []).append(k)
        self.aristas = list(cuenta.items())
        self._orientar()

    def _orientar(self):
        """Normales hacia afuera: la que mira al centro se voltea (toro: al centro de su tubo)."""
        for c in self.mallas:
            origen = np.zeros(3, np.float32)
            if self.nombre == "anillo":
                plano = c.centro * [1, 0, 1]
                origen = plano / (np.linalg.norm(plano) + 1e-9) * 0.95
            if np.dot(c.normal, c.centro - origen) < 0:
                c.normal = -c.normal

    # --- estado ---
    def aplicar_rotacion(self, R_delta):
        U, _, Vt = np.linalg.svd(np.asarray(R_delta, np.float32) @ self.R)       # el giro es del mundo, no de la figura
        self.R = (U @ Vt).astype(np.float32)

    def actualizar(self, t, dt):
        if self.nacio is None:
            self.nacio = t
        if self.vuelo is not None:
            self.centro = self.objetivo = self.centro + self.vuelo * dt
            return
        k = 1 - math.exp(-dt * 11)                          # se mueve suave hacia donde le digan
        self.centro = self.centro + (self.objetivo - self.centro) * k
        self.escala += (self.escala_objetivo - self.escala) * k
        if abs(self.escala_objetivo - self.escala) < 0.25:  # llegó: se queda exacta y deja de recalcularse
            self.escala = float(self.escala_objetivo)
        if not self.anclada and self.giro:
            self.R = (self.R @ rot("y", self.giro * dt)).astype(np.float32)

    def despedir(self, t):
        self.muere = self.muere or t

    def presencia(self, t):
        """0 → 1 al aparecer (0.9 s), 1 → 0 al irse (0.5 s)."""
        p = min(1.0, (t - self.nacio) / 0.9) if self.nacio is not None else 0.0
        if self.muere is not None:
            p = min(p, max(0.0, 1 - (t - self.muere) / 0.5))
        return p * p * (3 - 2 * p)

    def estado(self):
        """Lo que además de girar o crecer obliga a redibujar (ver modelos.py)."""
        return self.version, self.sin_piso

    # --- dibujo ---
    def _proyectar(self, p, cx, cy):
        k = self.escala * DISTANCIA / np.maximum(p[:, 2] + DISTANCIA, 0.6)
        return np.stack([cx + p[:, 0] * k, cy + p[:, 1] * k], axis=1)

    def pintar(self, img, t, puede_guardar=True):
        """
        Pone el holograma sobre la cámara. Con la figura quieta solo pega un estado guardado.
        puede_guardar: si este cuadro puede calcular un estado nuevo. Devuelve True si lo hizo.
        """
        presencia = self.presencia(t)
        if presencia <= 0.01:
            return False
        clave = (self.R.tobytes(), round(self.escala, 1), self.paleta, self.estado())
        if clave != self._clave and not puede_guardar and not self.anclada and presencia >= 1 and self._ultima:
            medio = self._ultima[0].shape[0] // 2           # girando sola y sin turno: repite la vista anterior
            luz.sumar(img, self._ultima, int(self.centro[0]) - medio, int(self.centro[1]) - medio)
            return False
        if clave != self._clave:
            self._clave, self._estados, self._ultima = clave, {}, None
            self._E = self._energia(self._lienzo())
        s = len(self._E) // 2
        x0, y0 = int(self.centro[0]) - s, int(self.centro[1]) - s
        fase = luz.fase_de(t)
        if presencia < 1:                                   # aparece de abajo hacia arriba, o se va
            y = np.arange(2 * s, dtype=np.float32)
            corte = s + self.escala * 2.1 * (1 - 2 * presencia)
            filas = np.clip((y - corte) / 6, 0, 1) + 1.2 * np.exp(-((y - corte) / 3) ** 2)
            luz.sumar(img, luz.capa(self._modular(fase, filas), self.paleta), x0, y0)
            return True
        nuevo = fase not in self._estados and (puede_guardar or self._ultima is None)
        if nuevo:
            self._estados[fase] = luz.capa(self._modular(fase), self.paleta)
        self._ultima = self._estados.get(fase, self._ultima)
        luz.sumar(img, self._ultima, x0, y0)
        return nuevo

    def _lienzo(self):
        """Medio lado del lienzo. Sin base basta con lo que ocupa la figura y su resplandor: pegada a ti es grande y se redibuja seguido."""
        completo = int(self.escala * 2.7) + 6
        if not self.sin_piso:
            return completo
        partes = [p.vertices + self.corrida(p) for p in self.piezas] if hasattr(self, "piezas") else [self.vertices]
        r = min(4.0, max(float(np.linalg.norm(v, axis=1).max()) for v in partes))
        return min(completo, int(self.escala * r * DISTANCIA / math.sqrt(DISTANCIA ** 2 - r * r)) + 34)

    def _modular(self, fase, filas=1.0):
        E = self._E if self.sin_piso else cv2.add(self._E, self._piso(fase))
        return luz.por_filas(E, luz.onda(len(E), fase) * filas)

    def _energia(self, s):
        """E · Ω de la figura, sin tiempo. Ω: se debilita al alejarse del proyector y del eje."""
        L = np.zeros((2 * s, 2 * s), np.uint8)
        self.dibujar_energia(L, s, s)
        E = luz.energia(L)
        eje = (np.arange(2 * s, dtype=np.float32) - s) / self.escala
        altura = np.clip((PISO - eje) / (PISO + 1.6), 0, 1)
        vertical, radial = 1.06 - 0.42 * altura ** 2, np.exp(-(np.abs(eje) / 2.3) ** 6)
        return cv2.multiply(E, np.clip(np.outer(vertical, radial) * 240, 0, 255).astype(np.uint8), scale=1 / 240)

    def dibujar_energia(self, L, cx, cy):
        """Suma la figura al lienzo de un canal L, con centro en (cx, cy)."""
        self.dibujar_malla(L, cx, cy, self)

    def dibujar_malla(self, L, cx, cy, malla, corre=0.0, radio=1.0):
        """malla: vertices, mallas (Cara) y aristas. corre: cuánto está fuera de su lugar. radio: su tamaño en la figura."""
        giro = VISTA @ self.R if self.base else self.R
        v2 = self._proyectar((malla.vertices + corre) @ giro.T, cx, cy)
        normales, centros, aristas, vecinas = _arreglos(malla)
        vista = (centros + corre) @ giro.T + np.array([0, 0, DISTANCIA], np.float32)
        coseno = -((normales @ giro.T) * vista).sum(axis=1) / (np.linalg.norm(vista, axis=1) + 1e-9)
        frente = coseno > 0
        fresnel = (1 - np.minimum(1.0, np.abs(coseno))) ** 1.6
        chica = self.escala * radio < 40                    # flechas del ojo: caras lisas, sin textura ni puntos
        con_textura = not chica and len(malla.mallas) <= MAX_CARAS_TEXTURA
        fino = max(1, int(self.escala / 95))
        # solo se trabaja el pedazo de lienzo que ocupa la malla
        x0, y0 = np.maximum(np.floor(v2.min(axis=0)).astype(int) - fino - 3, 0)
        x1, y1 = np.minimum(np.ceil(v2.max(axis=0)).astype(int) + fino + 4, [L.shape[1], L.shape[0]])
        if x1 <= x0 or y1 <= y0:
            return
        zona, v2 = L[y0:y1, x0:x1], v2 - np.array([x0, y0], np.float32)
        enteros = np.round(v2).astype(np.int32)
        if con_textura:
            for c, f, delante in zip(malla.mallas, fresnel, frente):
                esquinas = self._proyectar((c.marco + corre) @ giro.T, cx, cy) - np.array([x0, y0], np.float32)
                self._pegar(zona, c.variante, esquinas, enteros[c.idx], (0.62 + 0.38 * float(f)) if delante else 0.24)
        elif malla.mallas:
            fuerza = np.full_like(fresnel, 0.42) if self.escala < 40 else 0.13 + 0.3 * fresnel if chica else 0.15 + 0.42 * fresnel
            fuerza = 255 * fuerza * np.where(frente, 1, 0.4)
            for lado in (True, False):                      # caras del mismo lado no se enciman: un solo lienzo
                capa = np.zeros_like(zona)
                for i in np.flatnonzero(frente == lado):
                    cv2.fillPoly(capa, [enteros[malla.mallas[i].idx]], float(fuerza[i]))
                cv2.add(zona, capa, zona)
        capa = np.zeros_like(zona)
        fuerte, leve = (150, 45) if not con_textura and not chica else (235, 85)
        if chica and self.escala >= 40:                     # pieza chica de una figura grande: que no se queme
            fuerte, leve = (110, 30) if len(malla.mallas) > 8 else (190, 50)
        densa = getattr(malla, "densa", False)
        if densa:                                           # de cientos de triángulos, solo los filos y el contorno
            if getattr(malla, "_filos", None) is None or malla._filos[0] is not normales:
                malla._filos = normales, (normales[vecinas[:, 0]] * normales[vecinas[:, 1]]).sum(axis=1) < 0.8
            contorno = frente[vecinas[:, 0]] != frente[vecinas[:, 1]]
            ver = malla._filos[1] | contorno
            aristas, vecinas = aristas[ver], vecinas[ver]
        if len(aristas):
            lineas = np.round(v2 * 8).astype(np.int32)[aristas]
            delante = frente[vecinas].any(axis=1)
            cv2.polylines(capa, lineas[~delante], False, leve, 1, cv2.LINE_AA, 3)
            cv2.polylines(capa, lineas[delante], False, fuerte, fino, cv2.LINE_AA, 3)
        if con_textura:
            for x, y in v2:
                cv2.circle(capa, (int(x), int(y)), fino + 1, 255, -1, cv2.LINE_AA)
        cv2.add(zona, capa, zona)

    @staticmethod
    def _pegar(L, variante, esquinas, pts, fuerza):
        x, y, w, h = cv2.boundingRect(pts)
        x0, y0, x1, y1 = max(0, x), max(0, y), min(L.shape[1], x + w), min(L.shape[0], y + h)
        if x1 <= x0 or y1 <= y0 or abs(cv2.contourArea(pts)) < 12:
            return
        textura = (CHICAS if max(w, h) < 150 else BASES)[variante]      # cara chica: textura chica, sin ruido
        m = textura.shape[0] - 1
        origen = np.array([[0, 0], [m, 0], [m, m], [0, m]], np.float32)
        M = cv2.getPerspectiveTransform(origen, (esquinas - [x0, y0]).astype(np.float32))
        pieza = cv2.warpPerspective(textura, M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
        mascara = np.zeros_like(pieza)
        cv2.fillPoly(mascara, [pts - [x0, y0]], min(255, 255 * fuerza), cv2.LINE_AA)
        zona = L[y0:y1, x0:x1]
        cv2.add(zona, cv2.multiply(pieza, mascara, scale=1 / 255), zona)

    def _piso(self, fase):
        """La base en este punto del ciclo. Cada anillo gira justo lo que tarda en verse igual."""
        s = self._E.shape[0] // 2
        clave = (round(self.escala, 1), s)
        if self._pisos[0] != clave:
            self._pisos = (clave, {})
        if fase not in self._pisos[1]:
            self._pisos[1][fase] = self._dibujar_piso(s, fase / luz.FASES)
        return self._pisos[1][fase]

    def _dibujar_piso(self, s, u):
        L = np.zeros((2 * s, 2 * s), np.uint8)

        def en_piso(radio, a, y=PISO):
            p = np.stack(np.broadcast_arrays(radio * np.cos(a), y, radio * np.sin(a)), axis=1)
            return np.round(self._proyectar(p.astype(np.float32) @ VISTA.T, s, s) * 8).astype(np.int32)

        lados = [en_piso(r, np.array([0, math.pi])) // 8 for r in (0.32, 1.05)]
        for i in range(5):                                  # haz: trapecios encimados = degradado
            f, y = 1 - i * 0.18, int(s + self.escala * (0.2 + 0.12 * i))
            q = [lados[0][0], lados[0][1], [int(s + (lados[1][1][0] - s) * f), y], [int(s + (lados[1][0][0] - s) * f), y]]
            capa = np.zeros_like(L)
            cv2.fillPoly(capa, [np.array(q, np.int32)], 7)
            cv2.add(L, capa, L)
        capa = np.zeros_like(L)
        for radio, sentido, cortes in ((0.36, 1, 3), (0.72, -1, 4), (1.05, 1, 2)):
            paso = 2 * math.pi / cortes
            arcos = [en_piso(radio, np.linspace(0, paso * 0.78, 40) + paso * (k + sentido * u)) for k in range(cortes)]
            cv2.polylines(capa, arcos, False, 130, 1, cv2.LINE_AA, 3)
        k = np.arange(36)
        a = 2 * np.pi * (k + 3 * u) / 36
        marcas = np.stack([en_piso(1.12, a), en_piso(np.where(k % 3 > 0, 1.22, 1.32), a)], axis=1)
        cv2.polylines(capa, list(marcas), False, 130, 1, cv2.LINE_AA, 3)
        k = np.arange(12)
        sube = np.mod(u + k * 0.618, 1.0)                   # chispas
        for (x, y), f in zip(en_piso(0.8, k * 2.4, PISO - 2.6 * sube) // 8, sube):
            cv2.circle(capa, (int(x), int(y)), 1, 230 * (1 - float(f)), -1, cv2.LINE_AA)
        return cv2.add(L, capa)
