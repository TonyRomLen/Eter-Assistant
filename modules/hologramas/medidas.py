"""
Medidas en vivo: cotas, ángulos, volumen, y estirar una figura jalando la punta de una cota.

La figura vive en unidades propias; `f.mm` dice cuántos milímetros vale cada una. Acercarla con el puño
no cambia su tamaño real; estirarla o pedirla más grande, sí.
"""

import math

import cv2
import numpy as np

from .figuras import VISTA, Cara
from .modelos import Modelo, _solidos, _volumen, desde_figura

EJES = {"ancho": 0, "alto": 1, "fondo": 2}
RADIO_MAX = 2.0             # más grande que esto no cabe en su lienzo: se encoge en pantalla, no en milímetros
PLA = 1.24                  # g/cm³


def _caja(f):
    v = np.concatenate([p.vertices for p in f.piezas]) if isinstance(f, Modelo) else f.vertices
    return v.min(axis=0), v.max(axis=0)


def por_unidad(f):
    """Milímetros que vale una unidad. De entrada, lo más largo mide 10 cm."""
    if not f.mm:
        a, b = _caja(f)
        f.mm = 100.0 / float((b - a).max())
    return f.mm


def medir(f):
    """→ ([ancho, alto, fondo] en mm, volumen en cm³)"""
    a, b = _caja(f)
    if getattr(f, "_vol", None) is None or f._vol[0] != len(getattr(f, "piezas", ())):
        f._vol = len(getattr(f, "piezas", ())), sum(_volumen(np.asarray(v), c) for p in desde_figura(f) for v, c in _solidos(p))
    k = por_unidad(f)
    return (b - a) * k, abs(f._vol[1]) * k ** 3 / 1000


def fijar_largo(f, mm, eje=None):
    """Cambia el tamaño real, con las mismas proporciones."""
    a, b = _caja(f)
    f.mm = mm / float((b - a).max() if eje is None else (b - a)[eje])


def estirar(f, eje, factor):
    """Cambia una sola medida, de verdad: mallas, volumen y plan."""
    medidas, _ = medir(f)
    otras = max(m for i, m in enumerate(medidas) if i != eje)
    meta = float(np.clip(medidas[eje] * factor, max(2.0, otras / 25), min(2000.0, otras * 25)))
    k = np.ones(3, np.float32)
    k[eje] = meta / medidas[eje]
    if abs(k[eje] - 1) < 1e-4:
        return
    a, b = _caja(f)
    v = np.concatenate([p.vertices for p in f.piezas]) if isinstance(f, Modelo) else f.vertices
    radio = float(np.linalg.norm(v * k, axis=1).max())
    antes = float(np.linalg.norm(v, axis=1).max())
    ajuste = max(antes, RADIO_MAX) / radio if radio > max(antes, RADIO_MAX) else 1.0
    f._vol = f._vol[0], f._vol[1] * float(k[eje]) * ajuste ** 3
    f.mm = f.mm / ajuste
    k = k * ajuste
    if isinstance(f, Modelo):
        for p in f.piezas:
            p.transformar(k)
            p.aparta = p.aparta * np.minimum(k / ajuste, 1.3).astype(np.float32)
        if f.plan:
            lado = ("ancho", "alto", "fondo")[eje]
            f.plan = [{**p, lado: p[lado] * float(k[eje] / ajuste)} for p in f.plan]
    else:
        f.vertices = (f.vertices * k).astype(np.float32)
        nuevas = []
        for c in f.mallas:                                  # hacia afuera, igual que antes de estirar
            n = Cara(c.idx, f.vertices, c.variante)
            if float(n.normal @ (c.normal / k)) < 0:
                n.normal = -n.normal
            nuevas.append(n)
        f.mallas, f._arr = nuevas, None
    f.version += 1


def _cm(mm):
    return f"{mm / 10:.1f} cm" if mm >= 10 else f"{mm:.1f} mm"


def _texto(img, s, p, tam, color):
    """Con orilla oscura, para leerse encima de lo que sea."""
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):   # más grueso cambiaría el ancho de las letras
        cv2.putText(img, s, (p[0] + dx, p[1] + dy), cv2.FONT_HERSHEY_SIMPLEX, tam, (18, 12, 6), 1, cv2.LINE_AA)
    cv2.putText(img, s, p, cv2.FONT_HERSHEY_SIMPLEX, tam, color, 1, cv2.LINE_AA)


class Medidas:
    def __init__(self):
        self.activas = False
        self.asas = []              # [(punto en pantalla, figura, eje, dirección, distancia al centro)]

    def asa_en(self, p, alcance=36):
        cerca = min(self.asas, key=lambda a: np.linalg.norm(a[0] - p), default=None)
        return cerca if cerca is not None and np.linalg.norm(cerca[0] - p) < alcance else None

    def pintar(self, img, f, color, vivo=(120, 215, 255), tomada=None):
        """Cotas pegadas a la figura, sus ángulos y la ficha. Con la figura abierta no hay cotas que valgan."""
        self.asas = []
        if f is None or getattr(f, "abierto", 0) > 0.05:
            return
        giro = VISTA @ f.R if f.base else f.R
        a, b = _caja(f)
        medidas, volumen = medir(f)
        px = lambda q: f._proyectar(np.asarray(q, np.float32).reshape(-1, 3) @ giro.T, *f.centro)
        centro = (a + b) / 2
        for eje in range(3):
            o1, o2 = [e for e in range(3) if e != eje]
            q = np.array([centro, centro])
            q[0, eje], q[1, eje] = a[eje], b[eje]
            d = np.abs(np.diff(px(q), axis=0)[0])
            parada, mejor = d[1] > 1.5 * d[0], None         # se decide una vez: las cuatro orillas se comparan igual
            for s1 in (0, 1):
                for s2 in (0, 1):
                    q = np.array([centro, centro])
                    q[0, eje], q[1, eje] = a[eje], b[eje]
                    for o, s in ((o1, s1), (o2, s2)):
                        borde = (b if s else a)[o]
                        q[:, o] = borde + (0.16 if s else -0.16)
                    p = px(q)
                    # el alto se acota a un lado; ancho y fondo, abajo
                    nota = -p[:, 0].mean() if parada else p[:, 1].mean()
                    if mejor is None or nota > mejor[0]:
                        mejor = nota, p
            p = mejor[1]
            d = p[1] - p[0]
            largo = float(np.linalg.norm(d))
            if largo < 24:                                  # de punta: ni se lee ni se puede jalar
                continue
            u = d / largo
            n = np.array([-u[1], u[0]], np.float32) * 6
            c = vivo if tomada is not None and tomada[0] is f and tomada[1] == eje else color
            r = lambda q: tuple(int(x) for x in q)
            cv2.line(img, r(p[0]), r(p[1]), c, 1, cv2.LINE_AA)
            for q in p:
                cv2.line(img, r(q - n), r(q + n), c, 1, cv2.LINE_AA)
                cv2.circle(img, r(q), 5, c, -1 if c is vivo else 1, cv2.LINE_AA)
                hacia = u if q is p[1] else -u
                self.asas.append((q.copy(), f, eje, hacia, float((q - f.centro) @ hacia)))
            medio = p.mean(axis=0)
            fuera = medio - f.centro
            fuera = fuera / (float(np.linalg.norm(fuera)) + 1e-6)
            texto = _cm(medidas[eje])
            ancho = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, 0.46, 1)[0][0]
            q = medio + fuera * 14
            _texto(img, texto, (int(q[0] - (ancho if fuera[0] < -0.3 else ancho / 2 if fuera[0] < 0.3 else 0)), int(q[1] + 5 + 8 * max(0, fuera[1]))),
                        0.46, c)
        self._angulos(img, f, giro, px, vivo)
        self._ficha(img, f, medidas, volumen, color)

    @staticmethod
    def angulos(f, cara):
        """Ángulos interiores de una cara, en grados."""
        p = f.vertices[cara.idx]
        antes, sigue = np.roll(p, 1, axis=0) - p, np.roll(p, -1, axis=0) - p
        coseno = (antes * sigue).sum(axis=1) / (np.linalg.norm(antes, axis=1) * np.linalg.norm(sigue, axis=1) + 1e-9)
        g = np.degrees(np.arccos(np.clip(coseno, -1, 1)))
        return np.where(np.cross(sigue, antes) @ cara.normal * _sentido(p, cara.normal) < 0, 360 - g, g)

    def _angulos(self, img, f, giro, px, color):
        """En la cara que más te ve de frente."""
        if not f.mallas or len(f.mallas) > 16:
            return
        cara = max(f.mallas, key=lambda c: -float((giro @ c.normal)[2]))
        if len(cara.idx) > 8:
            return
        p = px(f.vertices[cara.idx])
        c = p.mean(axis=0)
        for q, g in zip(p, self.angulos(f, cara)):
            d = c - q
            q = q + d * min(0.45, 26 / (float(np.linalg.norm(d)) + 1e-6))
            texto = f"{g:.0f}"
            w = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, 0.38, 1)[0][0]
            _texto(img, texto, (int(q[0] - w / 2), int(q[1] + 4)), 0.38, color)
            cv2.circle(img, (int(q[0] + w / 2 + 3), int(q[1] - 5)), 1, color, 1, cv2.LINE_AA)

    @staticmethod
    def _ficha(img, f, medidas, volumen, color):
        menor = max(float(min(medidas)), 1e-6)
        aprox = "~" if len(getattr(f, "piezas", ())) > 1 else ""        # piezas encimadas se cuentan dos veces
        lineas = [f"PROPORCION {medidas[0] / menor:.1f} : {medidas[1] / menor:.1f} : {medidas[2] / menor:.1f}",
                  f"VOLUMEN {aprox}{volumen:.1f} cm3", f"PLA MACIZO {aprox}{volumen * PLA:.0f} g"]
        x = int(f.centro[0] + 1.75 * f.escala)
        if x + 190 > img.shape[1]:
            x = int(f.centro[0] - 1.75 * f.escala) - 190
        y = int(np.clip(f.centro[1] - 1.5 * f.escala, 24, img.shape[0] - 60))
        for i, s in enumerate(lineas):
            _texto(img, s, (x, y + 18 * i), 0.42, color)


def _sentido(p, normal):
    return 1.0 if float(np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0) @ normal) > 0 else -1.0


def jalar(asa, inicio, punto):
    """Factor de estiramiento según cuánto se alejó la mano del centro a lo largo de la cota."""
    _, f, _, hacia, lejos = asa
    ahora = float((punto - f.centro) @ hacia)
    antes = float((inicio - f.centro) @ hacia)
    return max(0.05, (lejos + ahora - antes) / max(lejos, 1.0)) if math.isfinite(ahora) else 1.0
