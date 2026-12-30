"""
Evetrismo: un prisma semiesférico solo, en un cuarto oscuro con polvo, y un haz de luz
morado cálido que entra desde donde viene tu luz de verdad. Vacío, lejano; no duele ni alegra.

El prisma es un Holograma como los demás (se agarra, se gira, se agranda y se borra).
El cuarto se pinta sobre la cámara mientras el prisma exista.
"""

import math

import cv2
import numpy as np

from .figuras import Holograma

NOMBRE = "evetrismo"
HAZ = (215, 105, 190)           # (B, G, R): morado tirando a cálido
MOTAS = 240
OSCURO = 0.2                    # cuánto queda de la cámara con el cuarto apagado


def luz_real(frame, subzonas=5):
    """
    De dónde viene la luz, con el método de «calcular_gradientes» del X-Ray de Antony:
    se parte la imagen en subzonas, se promedia la luminosidad de cada una y la luz va de
    la más clara (origen) a la más oscura (destino). Si casi no hay diferencia: None.
    """
    hls = cv2.cvtColor(cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HLS)
    l = hls[:, :, 1]                                                # en HLS la L es el canal 1 (el 2 es saturación)
    alto, ancho = l.shape
    paso_y, paso_x = alto // subzonas, ancho // subzonas
    gradientes = [((x + paso_x / 2) / ancho, (y + paso_y / 2) / alto, float(l[y:y + paso_y, x:x + paso_x].mean()))
                  for y in range(0, paso_y * subzonas, paso_y) for x in range(0, paso_x * subzonas, paso_x)]
    origen, destino = max(gradientes, key=lambda g: g[2]), min(gradientes, key=lambda g: g[2])
    return (origen[:2], destino[:2]) if origen[2] - destino[2] > 20 else None


def malla_semiesfera(lados=10, anillos=3):
    """Media esfera facetada con la base plana abajo (en pantalla, y crece hacia abajo)."""
    v = []
    for a in range(anillos):
        f = math.pi / 2 * a / anillos
        giro = math.pi / lados * (a % 2)
        v += [[1.25 * math.cos(f) * math.cos(2 * math.pi * i / lados + giro), 0.6 - 1.25 * math.sin(f),
               1.25 * math.cos(f) * math.sin(2 * math.pi * i / lados + giro)] for i in range(lados)]
    cima = len(v)
    v.append([0, -0.65, 0])
    caras = [list(range(lados))]                                    # la base
    for a in range(anillos - 1):
        for i in range(lados):
            j = (i + 1) % lados
            b, s = a * lados, (a + 1) * lados
            if a % 2 == 0:                                          # el anillo de arriba va medio paso adelante
                caras += [[b + i, b + j, s + i], [b + j, s + j, s + i]]
            else:
                caras += [[b + i, s + j, s + i], [b + i, b + j, s + j]]
    u = (anillos - 1) * lados
    caras += [[u + i, u + (i + 1) % lados, cima] for i in range(lados)]
    return np.array(v, np.float32), caras


class Evetrismo(Holograma):
    def __init__(self, centro_px, escala_px):
        vertices, caras = malla_semiesfera()
        super().__init__(NOMBRE, vertices, caras, centro_px, escala_px, "morado")
        self.giro = 0.16                                            # casi no se nota
        r = np.random.default_rng(36)
        self._motas = r.random((MOTAS, 2))
        self._fase = r.random(MOTAS) * 2 * math.pi
        self._tam = r.random(MOTAS)
        self._cuarto = None
        self.hacia_luz = np.array([-0.8, -0.6], np.float32)         # hasta que se mida: arriba a la izquierda
        self._medida = None

    def _medir_luz(self, frame, t):
        """Cuatro veces por segundo; gira suave para que el haz no brinque."""
        if self._medida is not None and t - self._medida < 0.25:
            return
        primera, self._medida = self._medida is None, t
        luz = luz_real(frame)
        if luz is None:
            return
        (ox, oy), (dx, dy) = luz
        d = np.array([(ox - dx) * frame.shape[1], (oy - dy) * frame.shape[0]], np.float32)
        d /= np.linalg.norm(d) + 1e-9
        d = d if primera else 0.8 * self.hacia_luz + 0.2 * d
        if np.linalg.norm(d) > 1e-3:
            self.hacia_luz = d / np.linalg.norm(d)

    def _modular(self, fase, filas=1.0):
        self.sin_piso, antes = True, self.sin_piso                  # está solo: sin base de proyector
        try:
            return super()._modular(fase, filas)
        finally:
            self.sin_piso = antes

    # ---------------- el cuarto ----------------
    def _pintar_cuarto(self, W, H):
        """El haz y el charco de luz. Se recalculan solo si cambian la luz, el tamaño o el lugar del prisma."""
        luz = np.zeros((H, W), np.uint8)
        c = np.array(self.centro, np.float32)
        r = self.escala * 1.3
        d = self.hacia_luz
        lado = np.array([-d[1], d[0]], np.float32)
        lejos = c + d * float(math.hypot(W, H))                     # entra desde fuera de la pantalla
        haz = np.array([lejos + lado * 1.7 * r, c + lado * 1.15 * r, c - lado * 1.15 * r, lejos - lado * 1.7 * r], np.int32)
        cv2.fillPoly(luz, [haz], 105, cv2.LINE_AA)
        luz = cv2.GaussianBlur(luz, (0, 0), max(3, W / 90))
        cv2.ellipse(luz, (int(c[0]), int(c[1] + 0.66 * r)), (int(1.5 * r), max(2, int(0.24 * r))), 0, 0, 360, 120, -1)
        luz = cv2.GaussianBlur(luz, (0, 0), 4)
        color = cv2.merge([cv2.convertScaleAbs(luz, alpha=c / 255) for c in HAZ])
        return luz, color

    def ambiente(self, img, t, frame):
        """Oscurece la cámara y pone haz y polvo. `frame`: la cámara sin tocar, para medir tu luz."""
        self._medir_luz(frame, t)
        p = self.presencia(t)
        if p <= 0.01:
            return
        H, W = img.shape[:2]
        clave = (W, H, int(self.centro[0]) // 12, int(self.centro[1]) // 12, int(self.escala) // 8,
                 round(math.atan2(self.hacia_luz[1], self.hacia_luz[0]) * 12))
        if self._cuarto is None or self._cuarto[0] != clave:
            self._cuarto = (clave, *self._pintar_cuarto(W, H))
        _, luz, color = self._cuarto
        cv2.convertScaleAbs(img, img, alpha=1 - (1 - OSCURO) * p)
        cv2.addWeighted(img, 1.0, color, p, 0, img)
        # polvo: sube y baja muy lento, y solo brilla donde le pega la luz
        x = (self._motas[:, 0] + 0.012 * np.sin(0.21 * t + self._fase) + 0.003 * t) % 1.0
        y = (self._motas[:, 1] + 0.018 * np.sin(0.13 * t + 2 * self._fase)) % 1.0
        for px, py, tam in zip((x * (W - 1)).astype(int), (y * (H - 1)).astype(int), self._tam):
            f = p * (0.08 + 0.92 * min(1.0, int(luz[py, px]) / 110))
            tono = tuple(min(255.0, float(img[py, px, i]) + f * (90 + 0.6 * c)) for i, c in enumerate(HAZ))
            cv2.circle(img, (int(px), int(py)), 2 if tam > 0.82 else 1, tono, -1, cv2.LINE_AA)
