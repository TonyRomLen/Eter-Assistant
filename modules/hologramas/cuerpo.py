"""
Dónde están tu cabeza, tu pecho y tus manos, y qué va delante de qué. Sin modelos nuevos: todo sale de la cara
que ya da YuNet (caja y 5 puntos) y de los 21 puntos de cada mano.

- Cabeza: los ojos y la boca dan tamaño e inclinación; la nariz, cuánto giraste y si miras arriba o abajo.
- Pecho: se calcula desde el cuello con las proporciones de una persona (la cámara no lo mide).
- Manos: posición, giro, tamaño y de qué lado está la palma.
- Profundidad: cada figura recuerda de cuántos píxeles era tu mano al soltarla. Una mano más grande que eso está
  más cerca de la cámara: va delante y la figura no se dibuja encima. La mano que agarra también va delante.

Todo se mide en milímetros de una persona promedio y se pasa a píxeles con `u` (px por mm).
"""

import copy
import math

import cv2
import numpy as np

from .fichas import ALTO, FICHAS, LIBRES, ficha_de, para_dibujar, plantilla_de
from .figuras import DISTANCIA, VISTA, rot
from .mango import mango, muestras
from .modelos import Modelo, Pieza, desde_figura

OJOS, OJOS_BOCA = 63.0, 68.0        # mm entre pupilas y de los ojos a la boca
SESGO = 0.26                        # ángulo entre muñeca→índice, que es como gestos.py mide el giro, y hacia dónde apunta la mano
PALMA = 95.0                        # mm de la muñeca al nudillo medio: lo que mide Mano.tam
NARIZ_BAJO, NARIZ_FUERA = 42.0, 40.0
CUELLO = np.array([0.0, 135.0, 75.0], np.float32)       # base del cuello vista desde los ojos
DELANTE, DETRAS = 1.08, 0.97        # cuánto más grande debe verse la mano para pasar al frente, y para volver atrás
PACIENCIA = {"cabeza": 1.0, "pecho": 1.5, "mano": 0.4}      # segundos sin verla antes de esconder lo que lleva puesto


# ============================================================
# MEDIR TU CUERPO
# ============================================================
class Suave:
    """Filtro 1€ para una lectura que llega a su propio ritmo (el de gestos.py, sin importarlo de vuelta)."""

    def __init__(self, corte, beta):
        self.corte, self.beta, self.x, self.dx, self.t = corte, beta, None, None, None

    def __call__(self, x, t):
        x = np.asarray(x, np.float32)
        if self.x is None or t - self.t > 0.6:
            self.x, self.dx, self.t = x, np.zeros_like(x), t
            return x
        dt = max(t - self.t, 1e-3)
        a = lambda c: 1 / (1 + 1 / (2 * math.pi * c * dt))
        self.dx = self.dx + a(1.0) * ((x - self.x) / dt - self.dx)
        self.x, self.t = self.x + a(self.corte + self.beta * np.abs(self.dx)) * (x - self.x), t
        return self.x


class Parte:
    """Un lugar de tu cuerpo: origen en píxeles, giro (columnas x derecha, y abajo, z fondo) y píxeles por milímetro."""
    __slots__ = ("centro", "R", "u", "t")

    def __init__(self, centro, R, u, t):
        self.centro, self.R, self.u, self.t = np.asarray(centro, np.float32), np.asarray(R, np.float32), float(u), t

    def en(self, mm):
        return self.centro + self.u * (self.R @ np.asarray(mm, np.float32))[:2]


def leer_cara(p):
    """Los 5 puntos de YuNet → (centro de los ojos, u, giro, inclinación hacia abajo cruda, ladeo)."""
    p = np.asarray(p, np.float32)
    a, b = sorted((p[0], p[1]), key=lambda q: q[0])
    d = float(np.linalg.norm(b - a))
    if d < 8:
        return None
    ladeo = math.atan2(b[1] - a[1], b[0] - a[0])
    x, y = np.array([math.cos(ladeo), math.sin(ladeo)]), np.array([-math.sin(ladeo), math.cos(ladeo)])
    ojos = (a + b) / 2
    boca, nariz = (p[3] + p[4]) / 2 - ojos, p[2] - ojos
    alto = float(boca @ y)
    if alto < 4:
        return None
    u = max(d / OJOS, alto / OJOS_BOCA)                 # de lado se angosta, agachado se acorta: vale el que no se encogió
    giro = math.atan(float(nariz @ x) / d * OJOS / NARIZ_FUERA)
    r = float(np.clip(float(nariz @ y) / alto, 0.2, 1.3))
    baja = math.atan((OJOS_BOCA * r - NARIZ_BAJO) / (NARIZ_FUERA - 10 * r))
    return ojos, u, giro, baja, ladeo


class Cuerpo:
    def __init__(self):
        self.cabeza = self.pecho = None
        self._sitio, self._giros, self._tam = Suave(2.0, 0.03), Suave(1.6, 1.2), Suave(0.9, 0.4)
        self._torso = Suave(1.2, 0.02)
        self._neutro = []                               # cómo se ve tu nariz viendo de frente: cada cara es distinta
        self.ultima_mano = None                         # px de la última mano vista

    def cara(self, puntos, t):
        """Desde el hilo de la cara, con los puntos en píxeles del video. None: no se ve."""
        leida = leer_cara(puntos) if puntos is not None else None
        if leida is None:
            return
        ojos, u, giro, baja, ladeo = leida
        if len(self._neutro) < 25 and abs(giro) < 0.3:
            self._neutro.append(baja)
        cero = float(np.clip(np.median(self._neutro), -0.35, 0.35)) if self._neutro else 0.0
        giro, baja, ladeo = self._giros([giro, baja - cero, ladeo], t)
        u = float(self._tam(math.log(u), t))
        u, ojos = math.exp(u), self._sitio(ojos, t)
        R = rot("z", float(ladeo)) @ rot("y", -float(np.clip(giro, -1.2, 1.2))) @ rot("x", float(np.clip(baja, -0.9, 0.9)))
        cabeza = Parte(ojos, R, u, t)
        cuello = self._torso(cabeza.en(CUELLO), t)      # el torso no gira con la cabeza, apenas la acompaña
        self.pecho = Parte(cuello, rot("y", -0.25 * float(np.clip(giro, -1.0, 1.0))), u, t)
        self.cabeza = cabeza

    @staticmethod
    def mano(m, lado):
        """El marco de una mano: dedos hacia −y, dorso hacia −z. lado: de qué lado cae la palma (ver Mano.lado_palma)."""
        dedos = np.array([math.cos(SESGO), math.sin(SESGO), 0], np.float32)
        y, z = -dedos, np.array([0, 0, lado], np.float32)
        return Parte(m.pts[0, :2], m.R @ np.stack([np.cross(y, z), y, z], axis=1), m.tam / PALMA, m.visto)

    def buscar(self, ancla, gestos):
        if ancla.parte != "mano":
            return getattr(self, ancla.parte)
        m = mano_de(gestos.manos, ancla.lado)
        if m is None:
            return None
        if ancla.mango:
            return Parte(m.palma, m.R, m.tam / PALMA, m.visto)
        return self.mano(m, m.lado_palma)

    # ---------------- cada cuadro ----------------
    def paso(self, figuras, gestos, t, H):
        """Mueve lo que llevas puesto y anota la profundidad de todo."""
        vistas = [m for m in gestos.manos if t - m.visto < 0.3]
        if vistas:
            self.ultima_mano = float(max(vistas, key=lambda m: m.visto).tam)
        for f in figuras:
            if f.muere is not None:
                continue
            a = getattr(f, "ancla", None)
            if a is not None:
                self._seguir(f, a, gestos, t, H)
                continue
            f.oculta = False
            duenas = [m for m in vistas if agarra(gestos, m, f)]
            empuña = next((m for m in gestos.manos if m.figura is f and m.agarre.get("mango")), None)
            if empuña is not None:
                al_puño(f, empuña, t)
            elif getattr(f, "en_puño", False):
                f.en_puño, f.sin_piso = False, gestos.escena.fisica.activa
            if duenas:                                  # agarrada: su profundidad es la de esa mano, y ahí se queda al soltarla
                f.prof = float(np.mean([m.tam for m in duenas]))
            elif getattr(f, "prof", None) is None:      # recién hecha: la de tu mano, o a un brazo de tu cara
                f.prof = self.ultima_mano or (1.35 * PALMA * self.cabeza.u if self.cabeza is not None else None)

    def _seguir(self, f, a, gestos, t, H):
        f.sin_piso = True
        p = self.buscar(a, gestos)
        fresca = p is not None and t - p.t < PACIENCIA[a.parte]
        if f.anclada:                                   # la estás acomodando con el puño
            a.sujeta = True
            f.oculta = False
            return
        if a.sujeta:
            a.sujeta = False
            if p is not None and not a.acomodar(f, p):  # te la quitaste: queda suelta donde la dejaste
                soltar(f, t)
                return
        if a.lider is not None:                         # la gemela imita a la primera, también en irse
            if a.lider.muere is not None or a.lider.ancla is None:
                f.despedir(t)
                return
            f.paleta, a.k, f.abierto_objetivo = a.lider.paleta, a.lider.ancla.k, a.lider.abierto_objetivo
        if not fresca:
            f.oculta = a.puesta
            return
        f.oculta = False
        V = p.R @ a.R
        escala = float(np.clip(a.k * p.u, 8, 0.75 * H))
        centro = p.centro - en_mango(f, a.mango, V, escala) if a.mango else p.en(a.mm)
        if not a.puesta:
            a.puesta, a.t0, a.desde = True, t, (f.centro.copy(), visible(f), f.escala)
        s = min(1.0, (t - a.t0) / 0.45)
        if s < 1:                                       # llega volando a su lugar
            s = s * s * (3 - 2 * s)
            c0, R0, e0 = a.desde
            centro, escala, V = c0 + (centro - c0) * s, e0 + (escala - e0) * s, mezclar(R0, V, s)
        elif a.fija is not None:                        # temblores que no se ven no obligan a redibujar
            V0, e0 = a.fija
            if float(np.trace(V0.T @ V)) > 1 + 2 * math.cos(0.022):
                V = V0
            if abs(escala / e0 - 1) < 0.018:
                escala = e0
        a.fija = (V, escala) if s >= 1 else None
        ver_como(f, V)
        f.centro = f.objetivo = np.asarray(centro, np.float32)
        f.escala = f.escala_objetivo = float(escala)
        if a.parte == "mano":
            m = mano_de(gestos.manos, a.lado)
            f.prof = float(m.tam) + 0.5                 # el guante va encima de lo que esa mano sostiene
            if a.dobla:
                doblar(f, m.cierre)
        else:
            f.prof = PALMA * p.u * (1.0 if a.parte == "cabeza" else 0.98)


def mano_de(manos, lado):
    """La mano que toca: la de ese lado, la más reciente. lado 0: cualquiera."""
    return max((m for m in manos if lado in (0, m.lado_palma)), key=lambda m: (m.visto, m.tam), default=None)


def visible(f):
    """El giro con el que se ve en pantalla (las figuras con base se miran un poco desde arriba)."""
    return VISTA @ f.R if f.base else f.R


def ver_como(f, V):
    f.R = np.asarray(VISTA.T @ V if f.base else V, np.float32)


def mezclar(A, B, s):
    U, _, Vt = np.linalg.svd((1 - s) * A + s * B)
    R = U @ Vt
    return (R if np.linalg.det(R) > 0 else B).astype(np.float32)


# ============================================================
# ANCLAR
# ============================================================
class Ancla:
    """Una figura pegada a una parte de ti: dónde (mm), con qué giro y de qué tamaño respecto a esa parte."""

    def __init__(self, parte, mm, R, k, lado=0, mango=None, dobla=False, lider=None):
        self.parte, self.mm, self.R, self.k, self.lado = parte, np.asarray(mm, np.float32), np.asarray(R, np.float32), float(k), lado
        self.mango, self.dobla, self.lider = mango, dobla, lider        # mango: lo que devuelve mango.mango, si va empuñada
        self.puesta = self.sujeta = False
        self.t0, self.desde, self.fija = 0.0, None, None

    def acomodar(self, f, p):
        """La moviste con el puño: aprende el nuevo lugar. False si la llevaste lejos, o sea, te la quitaste."""
        corre = (f.centro - p.en(self.mm)) / p.u
        if float(np.linalg.norm(corre)) > {"cabeza": 170, "pecho": 260, "mano": 120}[self.parte]:
            return False
        self.mm = self.mm + p.R.T @ np.array([corre[0], corre[1], 0], np.float32)
        self.R = (p.R.T @ visible(f)).astype(np.float32)
        self.k = f.escala_objetivo / p.u
        self.fija = None
        return True


def caja(f):
    v = np.concatenate([p.vertices for p in desde_figura(f)])
    return v.min(axis=0), v.max(axis=0)


def anclar(f, parte, cuerpo, lado=0, par=False):
    """Le pone su ancla a `f`. Con par=True devuelve además la gemela, espejeada, para la otra mano."""
    soltar(f, None)
    propia = ficha_de(f.nombre, getattr(f, "pedido", None))
    ficha = propia if propia is not None and propia.parte == parte else LIBRES[parte]
    a, b = caja(f)
    lados = np.maximum(b - a, 1e-3)
    g = mango(f) if parte == "mano" and propia is None else None
    if g is not None:                                   # una espada en la mano va empuñada
        k = crecer(f, g, f.escala_objetivo, _u(cuerpo, parte) * PALMA) / _u(cuerpo, parte)
        f.ancla = Ancla(parte, (0, 0, 0), giro_mango(g), k, lado, mango=g)
        return None
    lugar, alto, mm = np.array(ficha.lugar, np.float32), ficha.alto, ficha.mm
    if ficha is FICHAS[0]:
        armado = isinstance(f, Modelo) and f.plan
        if armado:                                      # manda la pieza que cubre la cabeza, no las mejillas ni las antenas
            v = max(desde_figura(f), key=lambda p: float(np.prod(np.ptp(p.vertices, axis=0)))).vertices
            a, b = v.min(axis=0), v.max(axis=0)
            lados = np.maximum(b - a, 1e-3)
        if lados[1] < 0.9 * lados[0]:
            lugar, alto, mm = np.array([0, -28, 85], np.float32), 1, 215    # casco abierto, de bici: va encima, no te tapa la cara
        elif armado:
            mm = max(mm, min(1.25 * mm, 245 * float(lados[0] / lados[1])))  # que no asome la frente
    k = mm / float(lados[ficha.eje]) if ficha.eje is not None else f.escala_objetivo / _u(cuerpo, parte)
    c = (a + b) / 2
    punto = np.array([c[0], (a[1], c[1], b[1])[alto + 1], a[2] if ficha.fondo else c[2]], np.float32)
    if ficha.eje == ALTO and parte == "mano":           # se centra por los dedos: el pulgar la jalaría hacia su lado
        q = muestras(desde_figura(f))
        x = q[q[:, 1] < a[1] + 0.3 * lados[1], 0]
        punto[0] = (np.percentile(x, 4) + np.percentile(x, 96)) / 2 if len(x) > 20 else c[0]
    # el dibujo tiene perspectiva: lo que se ajusta al frente (lentes, máscara) se ve más grande que en el centro
    cerca = DISTANCIA / max(DISTANCIA + float(punto[2]), 0.6)
    if ficha.eje is not None and ficha.fondo:
        k /= cerca
    ancla = Ancla(parte, lugar - punto * k * [cerca, cerca, 1], np.eye(3), k, lado, dobla=ficha.eje == ALTO and parte == "mano")
    if parte == "mano" and ficha.par and isinstance(f, Modelo):
        suyo = -(_pulgar(f) or -1)                      # para qué mano es, según de qué lado le sale el pulgar con el dorso al frente
        ancla.lado = lado or suyo
        if ancla.lado != suyo:                          # hace falta el de la otra: se espejea
            espejear(f)
        f.ancla = ancla
        if par:
            otra = gemela(f)
            otra.ancla = Ancla(parte, ancla.mm * [-1, 1, 1], ancla.R, k, -ancla.lado, dobla=ancla.dobla, lider=f)
            return otra
        return None
    f.ancla = ancla
    return None


def _u(cuerpo, parte):
    p = cuerpo.cabeza if parte != "mano" else None
    return p.u if p is not None else (cuerpo.ultima_mano or 1.5 * PALMA) / PALMA


def _pulgar(f):
    """−1 o 1: de qué lado sale el pulgar de un guante parado. El pulgar pesa poco y estira la caja hacia su lado."""
    a, b = caja(f)
    corre = float(muestras(f.piezas)[:, 0].mean()) - (a[0] + b[0]) / 2
    return 0 if abs(corre) < 0.004 else (-1 if corre > 0 else 1)


def _espejo(p):
    n = Pieza(p.nombre, p.vertices * [-1, 1, 1], [c[::-1] for c in p.caras], p.padre, p.dir * [-1, 1, 1],
              p.fina and (p.fina[0] * [-1, 1, 1], p.fina[1][:, ::-1]))
    n.aparta = (p.aparta * [-1, 1, 1]).astype(np.float32)
    return n


def espejear(f):
    f.piezas = [_espejo(p) for p in f.piezas]
    f.version += 1


def gemela(f):
    """La otra del par: la misma figura vista en un espejo."""
    g = Modelo(f.nombre, [_espejo(p) for p in f.piezas], f.centro.copy(), f.escala, f.paleta)
    g.nacio, g.R, g.escala_objetivo, g.sin_piso = f.nacio, f.R.copy(), f.escala_objetivo, True
    return g


def soltar(f, t):
    """La figura deja de seguirte y se queda flotando donde está."""
    if getattr(f, "ancla", None) is None:
        return False
    doblar(f, 0)
    f.ancla, f.oculta, f.sin_piso, f.vel = None, False, False, None
    f.objetivo = f.centro.copy()
    if t is not None:
        f.escala_objetivo = float(np.clip(f.escala_objetivo, 30, 300))
    return True


def en_mango(f, g, V, escala):
    """Píxeles del centro de la figura a su mango, con ese giro y esa escala."""
    p = V @ g["centro"]
    return p[:2] * escala * DISTANCIA / max(float(p[2]) + DISTANCIA, 0.6)


def crecer(f, g, escala, tam):
    """La primera vez que la empuñas, si el mango es más corto que tu puño la figura crece (hasta 1.6×) para que se vea."""
    if getattr(f, "empunada", False):
        return escala
    f.empunada = True
    return escala * float(np.clip(0.9 * tam / max(g["largo"] * escala, 1), 1, 1.6))


def al_puño(f, m, t):
    """La figura que esa mano empuña: el mango pasa por el puño, y la cabeza sale del lado del pulgar."""
    g = m.agarre["mango"]
    s = min(1.0, max(0.0, (t - m.agarre["t"]) / 0.22))
    s = s * s * (3 - 2 * s)
    V = mezclar(m.agarre["V"], m.R @ giro_mango(g), s) if s < 1 else m.R @ giro_mango(g)
    ver_como(f, V)
    f.sin_piso = f.en_puño = True
    centro = m.palma - en_mango(f, g, V, f.escala)
    f.centro = f.objetivo = np.asarray(m.palma + m.agarre["offset"] * (1 - s) + (centro - m.palma) * s, np.float32)


def giro_mango(g):
    """De la figura a la mano: el mango va a lo largo del puño (la cabeza, del lado del pulgar) y su frente, hacia los nudillos."""
    frente, eje = g["frente"], g["eje"]
    return (rot("z", SESGO) @ np.stack([frente, -eje, np.cross(frente, -eje)], axis=1).T).astype(np.float32)


# ---------------- el guante cierra con tu mano ----------------
NIVELES = 4


def doblar(f, cierre):
    """cierre 0..1. Los dedos del guante se enrollan hacia la palma; cada nivel se calcula una vez y se guarda."""
    nivel = int(round(NIVELES * float(cierre)))
    antes = getattr(f, "_doblez", None)
    if antes is not None and antes["nivel"] == 0 and antes[0] is not f.piezas:
        antes = None                                    # le quitaron o cambiaron piezas
    if antes is None:
        if nivel == 0:
            return
        antes = f._doblez = {"nivel": 0, 0: f.piezas}
    # un poco de resistencia: entre dos niveles no salta de uno a otro
    if nivel == antes["nivel"] or (nivel and abs(cierre * NIVELES - antes["nivel"]) < 0.65):
        return
    if nivel not in antes:
        antes[nivel] = _enrollar(antes[0], nivel / NIVELES * math.radians(215))
    f.piezas = antes[nivel]
    antes["nivel"] = nivel
    f.version += 1


def _enrollar(piezas, total):
    v = np.concatenate([p.vertices for p in piezas])
    tope, base = float(v[:, 1].min()), float(v[:, 1].max())
    alto = base - tope
    nudillos = base - 0.60 * alto                       # de ahí hacia arriba, dedos
    largo = nudillos - tope
    fondo = float(np.median(v[v[:, 1] < nudillos][:, 2])) if (v[:, 1] < nudillos).any() else 0.0
    salen = []
    for p in piezas:
        w = p.vertices.copy()
        s = np.maximum(nudillos - w[:, 1], 0)           # cuánto dedo hay desde el nudillo
        dedo = s > 0
        g, r = total * s[dedo] / largo, largo / total
        z = np.minimum(w[dedo, 2] - fondo, 0.85 * r)                          # la palma está hacia +z: por dentro, la curva es más cerrada
        w[dedo, 1] = nudillos - (r - z) * np.sin(g)
        w[dedo, 2] = fondo + r - (r - z) * np.cos(g)
        q = copy.copy(p)
        q.vertices, q._arr, q._solido, q._filos = w.astype(np.float32), None, None, None
        if not q.densa:
            q.preparar()
        salen.append(q)
    return salen


# ============================================================
# QUÉ TAPA A QUÉ
# ============================================================
def agarra(gestos, m, f):
    return m.figura is f or (m.pieza is not None and m.pieza[0] is f) or (m.asa is not None and m.asa[0][1] is f) or \
        (gestos.jalar is not None and gestos.jalar["f"] is f and m in gestos.jalar["manos"])


def tapan(gestos, f, t):
    """[(mano, si la está agarrando)] de las manos que van delante de `f`."""
    salen, estado = [], getattr(f, "_delante", None)
    if estado is None:
        estado = f._delante = {}
    a = getattr(f, "ancla", None)
    for m in gestos.manos:
        if t - m.visto > 0.25:
            continue
        if agarra(gestos, m, f):
            estado[m.id] = True
            salen.append((m, True))
            continue
        if a is not None and a.parte == "mano" and mano_de(gestos.manos, a.lado) is m:
            if a.mango:
                salen.append((m, True))
            continue                                    # su propio guante sí la cubre
        if getattr(f, "prof", None) is None:
            continue
        va = m.tam_cerca > f.prof * (DETRAS if estado.get(m.id) else DELANTE)
        estado[m.id] = va
        if va:
            salen.append((m, False))
    for i in [i for i in estado if all(m.id != i for m in gestos.manos)]:
        del estado[i]
    return salen


_DEDOS = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))


def silueta(m, W, H, brazo):
    """(x0, y0, máscara de 0 a 255) con la forma de la mano. brazo: también el principio del antebrazo."""
    clave_ = (m.visto, brazo, W, H)
    if getattr(m, "_silueta", (None,))[0] == clave_:
        return m._silueta[1]
    p, g = m.pts[:, :2], m.tam
    grueso, borde = 0.21 * g, int(0.36 * g) + 4
    puntos = [p]
    if brazo:
        d = p[0] - p[9]
        codo = p[0] + d / (float(np.linalg.norm(d)) + 1e-6) * 0.9 * g
        puntos.append(codo[None])
    todos = np.concatenate(puntos)
    x0, y0 = np.maximum(np.floor(todos.min(axis=0)).astype(int) - borde, 0)
    x1, y1 = np.minimum(np.ceil(todos.max(axis=0)).astype(int) + borde, [W, H])
    if x1 - x0 < 2 or y1 - y0 < 2:
        m._silueta = clave_, None
        return None
    M = np.zeros((y1 - y0, x1 - x0), np.uint8)
    q = lambda x: np.round((np.asarray(x) - [x0, y0]) * 8).astype(np.int32)
    palma = [q(p[[0, 1, 2, 5, 9, 13, 17]])]
    casco = cv2.convexHull(palma[0])
    cv2.fillConvexPoly(M, casco, 255, cv2.LINE_AA, 3)
    cv2.polylines(M, [casco], True, 255, max(1, int(0.8 * grueso)), cv2.LINE_AA, 3)
    for i, dedo in enumerate(_DEDOS):
        cv2.polylines(M, [q(p[list(dedo)])], False, 255, max(1, int(grueso * (1.12 if i == 0 else 0.88 if i == 4 else 1.0))), cv2.LINE_AA, 3)
    if brazo:
        cv2.line(M, tuple(map(int, q(p[0]))), tuple(map(int, q(codo))), 255, max(1, int(0.6 * g)), cv2.LINE_AA, 3)
    n = max(3, int(0.05 * g) | 1)
    M = cv2.blur(M, (n, n))
    m._silueta = clave_, (int(x0), int(y0), M)
    return m._silueta[1]


def pintar(img, f, gestos, t, puede):
    """Pinta `f` y devuelve la cámara donde una mano va delante."""
    H, W = img.shape[:2]
    r = 2.7 * f.escala + 8
    quedan = []
    for m, agarrando in tapan(gestos, f, t):
        s = silueta(m, W, H, not agarrando)
        if s is None:
            continue
        x, y, M = s
        a, b = max(x, int(f.centro[0] - r)), max(y, int(f.centro[1] - r))
        c, d = min(x + M.shape[1], int(f.centro[0] + r)), min(y + M.shape[0], int(f.centro[1] + r))
        if c > a and d > b:
            quedan.append((slice(b, d), slice(a, c), img[b:d, a:c].copy(), M[b - y:d - y, a - x:c - x]))
    f.pintar(img, t, puede)
    for filas, columnas, antes, M in quedan:
        zona, M3 = img[filas, columnas], cv2.merge([M] * 3)
        cv2.multiply(zona, 255 - M3, zona, scale=1 / 255)
        cv2.add(zona, cv2.multiply(antes, M3, scale=1 / 255), zona)


__all__ = ["Cuerpo", "Ancla", "anclar", "soltar", "ficha_de", "para_dibujar", "plantilla_de", "pintar", "al_puño"]
