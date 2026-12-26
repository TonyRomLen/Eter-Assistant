"""
Señales con las manos sobre la escena de hologramas.

- Pinza corta: vértice. Con los otros dedos doblados se conecta al grupo (como en VnAct).
- Pinza y arrastrar: dibuja un trazo de luz. Si sale una línea vertical, es la barra de volumen.
- Pinza sobre un vértice o una arista: mueve el grupo.
- Solo el dedo índice sobre la barra: la recorre y cambia el volumen.
- Puño sobre un holograma: lo ancla (posición, tamaño y giro). Abrir la mano lo suelta. Si tiene mango, se toma del mango.
- Puño sobre algo que llevas puesto (ver cuerpo.py): lo acomoda; si lo jalas lejos, te lo quita.
- Agarrar algo, acelerar la mano y soltarlo en pleno movimiento: lo lanza y se borra.
- Dos puños sobre la misma figura y separarlos: la abre en sus piezas. Juntarlos la vuelve a armar.
- Puño sobre una pieza de una figura abierta: mueve solo esa pieza (y lanzarla la quita).
- Con medidas puestas, pinza en la punta de una cota y jalar: estira la figura.
- Paneles: puño para moverlos, índice quieto sobre un botón para tocarlo. Con física, la palma abierta empuja.
- Las dos palmas al frente, en el centro, y abrirlas: todo se va con ellas a los lados.
- Las dos manos juntas, como en oración: borra todo.
"""

import math

import cv2
import numpy as np

from . import cuerpo, medidas
from .figuras import FIGURAS, Holograma, extruir
from .fisica import Fisica
from .mango import mango
from .paneles import Paneles
from .vn_act import Escena, SistemaVisionIdentidad

MAX_FIGURAS = 10


class UnEuro:
    """Filtro 1€: quieto = muy suave; rápido = sin retraso."""

    def __init__(self, corte=1.6, beta=0.02):
        self.corte, self.beta = corte, beta
        self.x = self.dx = self.t = None

    def __call__(self, x, t):
        x = np.asarray(x, np.float32)
        if self.x is None or t - self.t > 0.4:
            self.x, self.dx, self.t = x, np.zeros_like(x), t
            return x
        dt = max(t - self.t, 1e-3)
        a = lambda c: 1 / (1 + 1 / (2 * math.pi * c * dt))
        self.dx = self.dx + a(1.0) * ((x - self.x) / dt - self.dx)
        k = a(self.corte + self.beta * np.abs(self.dx))
        self.x, self.t = self.x + k * (x - self.x), t
        return self.x


# ============================================================
# ESCENA
# ============================================================
class BarraVolumen:
    def __init__(self, x, arriba, abajo, nivel):
        self.x, self.arriba, self.abajo = float(x), float(arriba), float(abajo)
        self.nivel = float(nivel)           # 0..1
        self.tomada = False
        self.nacio = None

    def nivel_en(self, y):
        return min(1.0, max(0.0, (self.abajo - y) / (self.abajo - self.arriba)))


class EscenaHolo(Escena):
    """La Escena de VnAct, sin figuras automáticas: los hologramas solo aparecen si los pides."""

    def __init__(self):
        super().__init__()
        self.trazos = []            # [np.array (n, 2)]
        self.trazo_vivo = {}        # mano → puntos del trazo que está dibujando
        self.barra = None
        self.leer_nivel = lambda: 0.5
        self.fisica, self.medidas, self.paneles = Fisica(), medidas.Medidas(), Paneles()

    def al_frente(self, f):
        """La última que tocaste es «la última» para las órdenes y las medidas."""
        self.figuras_3d = [g for g in self.figuras_3d if g is not f] + [f]

    def _auto_figura_3d(self):
        pass

    def agregar_figura(self, nombre, centro_px, escala=95.0, paleta="azul"):
        return self.poner(Holograma(nombre, *FIGURAS[nombre](), centro_px, escala, paleta))

    def poner(self, f):
        self.figuras_3d.append(f)
        vivas = [g for g in self.figuras_3d if g.muere is None and getattr(g, "ancla", None) is None]     # lo que llevas puesto no se va solo
        for g in vivas[:max(0, len(vivas) - MAX_FIGURAS)]:
            g.despedir(g.nacio or 0.0)
        return f

    def terminar_trazo(self, puntos):
        """Decide qué fue el trazo: 'volumen' (línea vertical), 'trazo' o None (muy corto)."""
        p = np.array(puntos, np.float32)
        a, b = p[0], p[-1]
        largo = float(np.linalg.norm(b - a))
        recorrido = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
        if np.linalg.norm(p - a, axis=1).max() < 0.045 * self.alto:     # temblor de una pinza corta, no un trazo
            return None
        if self.es_vertical(a, b) and recorrido < largo * 1.35:
            normal = np.array([-(b - a)[1], (b - a)[0]]) / (largo + 1e-6)
            if np.abs((p - a) @ normal).max() < 0.13 * largo:
                self.poner_barra(p[:, 0].mean(), a[1], b[1])
                return "volumen"
        self.trazos.append(cv2.approxPolyDP(p[:, None], 1.5, False)[:, 0])
        return "trazo"

    alto = 720

    def es_vertical(self, a, b):
        return abs(b[1] - a[1]) > 0.17 * self.alto and abs(b[0] - a[0]) < 0.25 * abs(b[1] - a[1])

    def poner_barra(self, x, y1, y2):
        self.barra = BarraVolumen(x, min(y1, y2), max(y1, y2), self.leer_nivel())

    def arista_a_barra(self):
        """Dos vértices unidos en vertical también son una línea vertical."""
        n = len(self.vertices)
        if n >= 2 and self.grupo_actual == [n - 2, n - 1] and self.es_vertical(self.vertices[-2], self.vertices[-1]):
            a, b = self.vertices[-2:]
            self.aristas = [e for e in self.aristas if n - 1 not in e and n - 2 not in e]
            self.vertices, self.grupo_actual = self.vertices[:-2], []
            self.poner_barra((a[0] + b[0]) / 2, a[1], b[1])
            return True
        return False

    def dibujo_a_3d(self, paleta="azul"):
        """El último dibujo (trazo o grupo de vértices) se vuelve un sólido."""
        if self.trazos:
            p = self.trazos.pop()
            largo = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
            cerrado = len(p) >= 3 and float(np.linalg.norm(p[0] - p[-1])) < 0.22 * largo
            p = cv2.approxPolyDP(p[:, None], 0.018 * largo, cerrado)[:, 0]
            if cerrado and len(p) > 3 and np.linalg.norm(p[0] - p[-1]) < 0.12 * largo:
                p = p[:-1]
        elif len(self.grupo_actual) >= 3 or any(len(g) >= 3 for g in self.grupos):
            g = self.grupo_actual if len(self.grupo_actual) >= 3 else next(g for g in reversed(self.grupos) if len(g) >= 3)
            p = np.array([self.vertices[i] for i in g], np.float32)
            c = p.mean(axis=0)
            p = p[np.argsort(np.arctan2(p[:, 1] - c[1], p[:, 0] - c[0]))]
            cerrado = True
            self._borrar_vertices(set(g))
        else:
            return None
        if len(p) < (3 if cerrado else 2):
            return None
        v, caras, radio = extruir(p, cerrado)
        centro = (p.min(axis=0) + p.max(axis=0)) / 2
        f = Holograma("dibujo", v, caras, centro, max(35.0, radio), paleta)
        self.figuras_3d.append(f)
        return f

    def piezas(self):
        """Vértices que están unidos entre sí: [[índices]]."""
        padre = list(range(len(self.vertices)))

        def raiz(i):
            while padre[i] != i:
                i = padre[i]
            return i
        for a, b in self.aristas:
            padre[raiz(a)] = raiz(b)
        grupos = {}
        for i in range(len(padre)):
            grupos.setdefault(raiz(i), []).append(i)
        return list(grupos.values())

    def _borrar_vertices(self, fuera):
        quedan = [i for i in range(len(self.vertices)) if i not in fuera]
        nuevo = {v: k for k, v in enumerate(quedan)}
        self.vertices = [self.vertices[i] for i in quedan]
        self.aristas = [(nuevo[a], nuevo[b]) for a, b in self.aristas if a in nuevo and b in nuevo]
        self.grupos = [[nuevo[i] for i in g if i in nuevo] for g in self.grupos]
        self.grupos = [g for g in self.grupos if g]
        self.grupo_actual = [nuevo[i] for i in self.grupo_actual if i in nuevo]

    def borrar_dibujos(self):
        self.vertices, self.grupos, self.grupo_actual, self.aristas, self.trazos = [], [], [], [], []
        self.trazo_vivo = {}


# ============================================================
# MANOS
# ============================================================
class Mano:
    """Una mano seguida entre fotogramas, con su propio estado (VnAct tenía uno solo)."""
    _sig = 0

    def __init__(self):
        Mano._sig += 1
        self.id = Mano._sig
        self.filtro_R = self.tam = None
        self.huella = []            # (t, palma) del último medio segundo
        self.visto = 0.0
        self.pinza = False
        self.cuenta = {}
        self.figura = None; self.grupo = None; self.trazo = None
        self.pieza = None           # (figura, pieza) que mueve de una figura abierta
        self.panel = self.asa = None
        self.palma_antes = self.solto = None        # para la física: ver fisica.py
        self.espera = False         # acaba de abrir o armar algo: no agarra nada hasta abrir la mano
        self.pts = None
        self.agarre = {}
        self.votos = self.dicho = 0.0
        self.lado_palma, self.cierre, self.tam_cerca, self._tams = 1, 0.0, 0.0, []

    def leer(self, lm, W, H, t, dicho=None):
        # Posición sin filtrar, como en VnAct: así va al ritmo de la mano. Solo se suavizan tamaño y giro.
        self.pts, self.visto = np.array(lm, np.float32) * np.array([W, H, W], np.float32), t
        p = self.pts[:, :2]
        d = lambda i, j: float(np.linalg.norm(p[i] - p[j]))
        tam = max(d(0, 9), 1.15 * d(5, 17), 1.0)
        self.tam = tam if self.tam is None else 0.8 * self.tam + 0.2 * tam
        # dedo extendido: la punta queda más lejos de la muñeca que su nudillo medio
        self.dedos = [d(punta, 0) > 1.12 * d(medio, 0) for punta, medio in ((8, 6), (12, 10), (16, 14), (20, 18))]
        self.palma = p[[0, 5, 9, 13, 17]].mean(axis=0)
        self.huella = [h for h in self.huella if t - h[0] < 0.5] + [(t, self.palma)]
        ratio = d(4, 8) / tam
        self.pinza = ratio < (0.36 if self.pinza else 0.24)
        indice_doblado = d(8, 0) < 0.84 * d(6, 0)          # en una pinza la punta queda más lejos que en un puño
        self.puño = not any(self.dedos) and indice_doblado
        if self.puño:
            self.pinza = False
        self.abierta = sum(self.dedos) >= 3 and not self.pinza
        self.extendida = sum(self.dedos) >= 3 and p[12, 1] < p[0, 1]     # dedos estirados hacia arriba
        self.solo_indice = self.dedos[0] and not any(self.dedos[1:]) and not self.pinza
        self.punto = (p[4] + p[8]) / 2          # donde actúa la pinza
        self.indice = p[8]
        a, b = p[5] - p[0], p[17] - p[0]
        self.cruz = float(a[0] * b[1] - a[1] * b[0]) / (self.tam ** 2)
        R = SistemaVisionIdentidad._matriz_rotacion_mano(None, self.pts)
        volteada = self.filtro_R is not None and float(np.trace(self.filtro_R.T @ R)) < 0      # a más de 120° no hay punto medio
        self.R = R if self.filtro_R is None or volteada else self._mezclar(self.filtro_R, R)
        self.filtro_R = self.R
        antes = self._tams[-1][1] if self._tams else tam
        self._tams = [x for x in self._tams if t - x[0] < 0.15] + [(t, 0.6 * antes + 0.4 * tam)]
        self.tam_cerca = max(x for _, x in self._tams)      # de canto la mano se ve chica, pero no se alejó
        self._leer_forma(dicho, W)

    def _leer_forma(self, dicho, W):
        """Cuánto está cerrada y qué mano es. Los dedos solo se doblan hacia la palma: eso dice de qué lado cae."""
        q = self.pts
        d3 = lambda i, j: float(np.linalg.norm(q[i] - q[j]))
        largo = max(d3(0, 9), 1.0)
        abre = np.mean([d3(punta, 0) for punta in (8, 12, 16, 20)]) / largo
        self.cierre += (float(np.clip((1.7 - abre) / 0.75, 0, 1)) - self.cierre) * 0.5
        n = np.cross(q[5] - q[0], q[17] - q[5])
        n = n / (float(np.linalg.norm(n)) + 1e-6)
        dobla = float(np.mean([(q[punta] - q[medio]) @ n for punta, medio in ((8, 6), (12, 10), (16, 14), (20, 18))])) / largo
        if abs(dobla) > 0.12:
            self.votos = float(np.clip(self.votos + np.clip(4 * dobla, -1, 1), -40, 40))
        if dicho in ("Left", "Right"):
            # MediaPipe nombra la mano como si la imagen no estuviera en espejo: tu izquierda le sale «Right»
            self.dicho = float(np.clip(self.dicho + (1 if dicho == "Right" else -1), -8, 8))
        señas = self.votos + (np.sign(self.dicho) * 6 if self.dicho else 0)
        # +1 es tu izquierda. Sin ninguna pista, la que se ve a la izquierda del espejo
        self.lado_palma = (1 if señas > 0 else -1) if abs(señas) > 0.5 else (1 if self.palma[0] < W / 2 else -1)

    @staticmethod
    def _mezclar(A, B):
        U, _, Vt = np.linalg.svd(0.65 * A + 0.35 * B)
        return (U @ Vt).astype(np.float32)

    def lanzamiento(self, W):
        """Velocidad (px/s) si la mano iba rápido y en línea recta en este instante; si no, None."""
        fin = self.huella[-1][0]
        h = [(t, p) for t, p in self.huella if fin - t < 0.36]
        mejor = None
        for i, (t0, a) in enumerate(h):
            for t1, b in h[i + 1:]:
                if 0.06 <= t1 - t0 <= 0.21:
                    v = (b - a) / (t1 - t0)
                    if mejor is None or np.linalg.norm(v) > np.linalg.norm(mejor):
                        mejor = v
        if mejor is None or np.linalg.norm(mejor) < 0.7 * W:
            return None
        puntos = np.array([p for _, p in h])
        recta = float(np.linalg.norm(puntos[-1] - puntos[0]))
        camino = float(np.linalg.norm(np.diff(puntos, axis=0), axis=1).sum())
        return mejor if recta > 0.09 * W and recta > 0.7 * camino else None

    def seguido(self, nombre, condicion, n):
        """True cuando la condición lleva n fotogramas seguidos (evita falsos de un cuadro)."""
        self.cuenta[nombre] = self.cuenta.get(nombre, 0) + 1 if condicion else 0
        return self.cuenta[nombre] >= n


class Gestos:
    PACIENCIA = 0.45            # segundos que se perdona perder la mano

    def __init__(self, escena, poner_volumen=lambda nivel: None, avisar=lambda texto: None):
        self.escena, self.poner_volumen, self.avisar = escena, poner_volumen, avisar
        self.manos = []
        self.separar = None         # gesto de abrir las dos palmas
        self.jalar = None           # dos puños sobre una figura: la abren o la arman
        self._juntas = None         # (desde cuándo, x izquierda, x derecha)
        self._par = None            # última vez que se vieron dos manos: (t, distancia en tamaños de mano)
        self._reza, self._rezo = None, False
        self.W, self.H = 1280, 720
        self.activos = True         # apagados, las manos solo se siguen (para un guante o una espada), no mandan

    def activar(self, si):
        if si == self.activos:
            return
        self.activos = si
        for m in self.manos:        # nada se queda agarrado, y al volver no agarras con la mano ya cerrada
            self._soltar(m)
            m.espera = True
        self.separar = self._juntas = self._par = self._reza = None
        self._rezo = False

    def actualizar(self, landmarks, W, H, t, dt, ancho_cara=None, nueva=True, lados=None):
        """landmarks: [[(x, y, z)] * 21] normalizados. nueva=False: el detector aún no da otra lectura. lados: "Left"/"Right" de cada una."""
        self.W, self.H, self.escena.alto = W, H, H
        if nueva:
            self._asociar(landmarks, t, lados)
        for m in [m for m in self.manos if t - m.visto > self.PACIENCIA]:
            self._perder(m)
            self.manos.remove(m)
        if not self.activos:
            return
        # mientras no hayas abierto las manos, juntarlas en oración le gana a la seña de separar
        if (self.separar is None or max(self.separar["paso"]) < 0.03 * W) and self._oracion(t, nueva):
            self.separar = self._juntas = None
            return
        if self._palmas(t, nueva):
            return
        if nueva and not self._acercandose(t):
            for m in self.manos:
                if m.visto == t:
                    self._una_mano(m, dt)

    def _asociar(self, landmarks, t, lados=None):
        libres = list(self.manos)
        for k, lm in enumerate(landmarks):
            if len(lm) < 21:
                continue
            muñeca = np.array([lm[0][0] * self.W, lm[0][1] * self.H])
            cerca = min(libres, key=lambda m: np.linalg.norm(m.pts[0, :2] - muñeca), default=None)
            if cerca is None or np.linalg.norm(cerca.pts[0, :2] - muñeca) > 0.25 * self.W:
                cerca = Mano()
                self.manos.append(cerca)
            else:
                libres.remove(cerca)
            cerca.leer(lm, self.W, self.H, t, lados[k] if lados else None)

    # ---------------- dos manos ----------------
    def _visibles(self, t):
        ultima = max((m.visto for m in self.manos), default=-1)
        return sorted((m for m in self.manos if m.visto == ultima and t - m.visto < 0.3), key=lambda m: m.palma[0])

    @staticmethod
    def _de_frente(izq, der, minimo):
        """Las dos palmas hacia la cámara (en espejo, cada pulgar apunta al centro)."""
        return izq.cruz < -minimo and der.cruz > minimo

    def _acercandose(self, t):
        """Dos manos abiertas y muy juntas: vienen a una seña de dos manos, no a dibujar."""
        v = self._visibles(t)
        if len(v) == 2 and all(m.extendida for m in v) and self._par and self._par[1] < 1.6:
            for m in v:
                self._soltar(m)
            return True
        return False

    def _oracion(self, t, nueva):
        """Manos pegadas y de canto → borra todo. True mientras dura la pose."""
        if not nueva:
            return self._reza is not None
        v, espera = self._visibles(t), 0.3
        pose = False
        if len(v) == 2:
            a, b = v
            tam = (a.tam + b.tam) / 2
            palmas = float(np.linalg.norm(a.palma - b.palma)) / tam
            puntas = float(np.linalg.norm(a.pts[12, :2] - b.pts[12, :2])) / tam
            estiradas = a.extendida and b.extendida
            self._par = (t, palmas) if estiradas else None
            pose = estiradas and palmas < 0.8 and puntas < 0.85 and not self._de_frente(a, b, 0.42)
        elif len(v) == 1 and self._par:
            # Al pegarse, el detector suele fundirlas en una sola: vale si desapareció estando casi juntas
            m = v[0]
            pose = self._par[1] < 1.35 and t - self._par[0] < 0.5 and m.extendida and abs(m.cruz) < 0.42
            if pose:
                self._par, espera = (t, self._par[1]), 0.45
        if not pose:
            self._reza, self._rezo = None, False
            return False
        for m in v:
            self._soltar(m)
        self._reza = t if self._reza is None else self._reza
        if not self._rezo and t - self._reza >= espera:
            self._rezo = True
            self._borrar_todo(t)
        return True

    def _borrar_todo(self, t):
        e = self.escena
        habia = bool(e.paneles.cerrar(None, t) or [f for f in e.figuras_3d if f.muere is None] or e.trazos or e.vertices or e.barra)
        for f in e.figuras_3d:
            f.despedir(t)
        e.borrar_dibujos()
        e.barra = None
        if habia:
            self.avisar("🙏 Borré todo.")

    def _palmas(self, t, nueva):
        """Palmas al frente cerca del centro → al abrirlas, todo lo de cada lado se va con su mano."""
        if self.separar is None:
            if not nueva:
                return False
            v = self._visibles(t)
            ok = len(v) == 2 and all(m.extendida for m in v) and self._de_frente(*v, 0.18)
            if ok:
                izq, der = v[0].palma[0], v[1].palma[0]
                ok = der - izq < 0.56 * self.W and 0.2 * self.W < (der + izq) / 2 < 0.8 * self.W
            if not ok:
                if self._juntas and t - self._juntas[3] > 0.2:      # una lectura mala no reinicia la seña
                    self._juntas = None
                return False
            if self._juntas is None:
                self._juntas = (t, izq, der, t)
                return False
            t0, x0, x1, _ = self._juntas
            self._juntas = (t0, x0, x1, t)
            if t - t0 < 0.1:
                return False
            for m in v:
                self._soltar(m)
            self.separar = {"ids": [m.id for m in v], "x": [x0, x1], "paso": [0.0, 0.0], "visto": t,
                            "cosas": self._cosas((x0 + x1) / 2), "n": len(self.escena.vertices)}
        s = self.separar
        por_id = {m.id: m for m in self.manos}
        manos = [por_id.get(i) for i in s["ids"]]
        if all(manos) and all(sum(m.dedos) >= 2 and t - m.visto < 0.2 for m in manos):
            s["visto"] = t
            for lado, signo in ((0, -1), (1, 1)):
                x = float(manos[lado].palma[0])
                if max(s["paso"]) < 0.02 * self.W and (s["x"][lado] - x) * signo > 0:
                    s["x"][lado] = x                                # aún las estás juntando
                # solo hacia afuera: al bajar los brazos nada regresa
                s["paso"][lado] = max(s["paso"][lado], 1.4 * (x - s["x"][lado]) * signo)
                self._empujar(s, lado, signo, s["paso"][lado])
        elif t - s["visto"] > self.PACIENCIA:
            self.separar = self._juntas = None
            return False
        return True

    def _cosas(self, mitad):
        """Todo lo que se puede apartar: [(lado, x del centro, mover(dx))]."""
        e, cosas = self.escena, []

        def agregar(x, mover, figura=False):
            cosas.append((0 if x < mitad else 1, float(x), mover, figura))
        for f in e.figuras_3d:
            if f.muere is None and getattr(f, "ancla", None) is None:
                ini = f.objetivo.copy()
                agregar(ini[0], lambda dx, f=f, ini=ini: self._llevar(f, ini + np.array([dx, 0], np.float32)), True)
        for p in e.paneles.lista:
            if p.muere is None:
                ini = p.objetivo.copy()
                agregar(ini[0], lambda dx, p=p, ini=ini: setattr(p, "objetivo", ini + np.array([dx, 0], np.float32)), True)
        for p in e.trazos:
            ini = p.copy()
            agregar((ini[:, 0].min() + ini[:, 0].max()) / 2,
                    lambda dx, p=p, ini=ini: p.__setitem__(slice(None), ini + np.array([dx, 0], ini.dtype)))
        for g in e.piezas():
            ini = {i: np.array(e.vertices[i], np.float32) for i in g}
            xs = [v[0] for v in ini.values()]

            def mover(dx, ini=ini):
                for i, v in ini.items():
                    e.vertices[i] = v + np.array([dx, 0], np.float32)
            agregar((min(xs) + max(xs)) / 2, mover)
        if e.barra:
            b, x0 = e.barra, e.barra.x
            agregar(x0, lambda dx: setattr(b, "x", x0 + dx))
        return cosas

    def _llevar(self, f, objetivo):
        f.objetivo, f.guiada = objetivo, max((m.visto for m in self.manos), default=0.0) + 0.6

    def _empujar(self, s, lado, signo, paso):
        if len(self.escena.vertices) != s["n"]:                     # borraste algo con la voz a media seña
            return
        mias = [c for c in s["cosas"] if c[0] == lado]
        margen = 0.07 * self.W
        # las figuras de un lado viajan en grupo, sin encimarse; cada dibujo se detiene por su cuenta
        tope = lambda x: max(0.0, x - margen if signo < 0 else self.W - margen - x)
        grupo = min((tope(x) for _, x, _, figura in mias if figura), default=0.0)
        for _, x, mover, figura in mias:
            mover(signo * min(paso, grupo if figura else tope(x)))

    # ---------------- una mano ----------------
    def _perder(self, m):
        """La mano salió de cámara. Si iba lanzada hacia la orilla, lo que llevaba se va con ella."""
        v = m.lanzamiento(self.W)
        if v is not None:
            x, y = m.palma + v * 0.15
            if not (0.03 * self.W < x < 0.97 * self.W and 0.03 * self.H < y < 0.97 * self.H):
                self._lanzar(m, v)
        self._soltar(m)

    def _lanzar(self, m, v):
        """Lo que llevabas agarrado sale volando y desaparece."""
        if m.panel is not None:
            p, m.panel = m.panel, None
            p.anclado, p.muere = False, m.visto
            p.vuelo = v
        elif m.pieza is not None:                                   # solo esa pieza sale volando; lo demás se queda
            f, p = m.pieza
            f.anclada, m.pieza = False, None
            if p in f.piezas and len(f.piezas) > 1:
                f = f.soltar_pieza(p, m.visto)
                self.escena.figuras_3d.append(f)
            rapidez = float(np.linalg.norm(v))
            f.vuelo = v * (min(max(rapidez, 1.1 * self.W), 2.2 * self.W) / rapidez)
            f.despedir(m.visto)
        elif m.figura is not None:
            f = m.figura
            f.anclada, m.figura = False, None
            if self.escena.fisica.activa:                           # con física, lanzarla es lanzarla: rebota
                f.vel, m.solto = np.array(v, np.float32), f
                return
            rapidez = float(np.linalg.norm(v))
            f.vuelo = v * (min(max(rapidez, 1.1 * self.W), 2.2 * self.W) / rapidez)
            f.despedir(m.visto)
        elif m.grupo:
            self.escena._borrar_vertices(set(m.grupo))
            for otra in self.manos:                                 # los índices cambiaron
                otra.grupo = None

    def _soltar(self, m):
        if self.jalar and m in self.jalar["manos"]:
            self._dejar_de_jalar()
        if m.figura is not None:
            m.figura.anclada = False
        if m.pieza is not None:
            m.pieza[0].anclada = False
        if m.panel is not None:
            m.panel.anclado = False
        if m.asa is not None:
            m.asa[0][1].anclada = False
        if m.trazo is not None:
            self.escena.trazo_vivo.pop(m.id, None)
        if self.escena.barra:
            self.escena.barra.tomada = False
        m.figura = m.grupo = m.trazo = m.pieza = m.panel = m.asa = None

    # ---------------- abrir y armar con dos puños ----------------
    def _jala(self, m):
        """El segundo puño cae sobre la figura que ya tiene la otra mano."""
        for otra in self.manos:
            f = otra.figura or (otra.pieza[0] if otra.pieza else None)
            if otra is m or f is None or f.muere is not None or getattr(f, "ancla", None) is not None or len(getattr(f, "piezas", ())) < 2:
                continue
            if np.linalg.norm(f.centro - m.palma) < max(170, 2.4 * f.escala):
                if otra.pieza:
                    otra.pieza[1].mueve = np.zeros(3, np.float32)
                m.figura = otra.figura = m.pieza = otra.pieza = None
                f.anclada = True
                medio = (m.palma + otra.palma) / 2
                self.jalar = {"manos": (otra, m), "f": f, "d": float(np.linalg.norm(m.palma - otra.palma)),
                              "abierto": f.abierto_objetivo, "offset": f.objetivo - medio}
                return True
        return False

    def _jalando(self):
        a, b = self.jalar["manos"]
        f = self.jalar["f"]
        if a.seguido("abrir", a.abierta, 2) or b.seguido("abrir", b.abierta, 2) or f.muere is not None:
            self._dejar_de_jalar()
            return
        d = float(np.linalg.norm(a.palma - b.palma))
        f.abierto_objetivo = float(np.clip(self.jalar["abierto"] + (d - self.jalar["d"]) / (2.6 * (a.tam + b.tam) / 2), 0, 1))
        f.objetivo = (a.palma + b.palma) / 2 + self.jalar["offset"]

    def _dejar_de_jalar(self):
        f, manos, self.jalar = self.jalar["f"], self.jalar["manos"], None
        f.anclada = False
        if f.abierto_objetivo < 0.3:                                # a medias no queda: o armada o bien abierta
            f.abierto_objetivo = 0.0
        elif f.abierto_objetivo > 0.8:
            f.abierto_objetivo = 1.0
        for m in manos:
            m.espera, m.huella = True, []                           # separarlas rápido no es lanzar

    def _una_mano(self, m, dt):
        e = self.escena
        if self.jalar and m in self.jalar["manos"]:
            if m is self.jalar["manos"][1] or self.jalar["manos"][1].visto < m.visto:
                self._jalando()
            return
        if m.espera:
            if not m.seguido("libre", m.abierta, 2):
                return
            m.espera = False
        # --- panel agarrado ---
        if m.panel is not None:
            p = m.panel
            if m.seguido("abrir", m.abierta, 2) or p.muere is not None:
                v = m.lanzamiento(self.W)
                if v is not None and p.muere is None:
                    self._lanzar(m, v)
                p.anclado, m.panel = False, None
                return
            p.objetivo = m.palma + m.agarre["offset"]
            return
        # --- estirar por la punta de una cota ---
        if m.asa is not None:
            asa, inicio, antes = m.asa
            f = asa[1]
            if not m.pinza or f.muere is not None or not e.medidas.activas:
                f.anclada, m.asa = False, None
                return
            factor = medidas.jalar(asa, inicio, m.punto)
            if abs(factor / antes - 1) > 0.012:
                medidas.estirar(f, asa[2], factor / antes)
                m.asa = asa, inicio, factor
            return
        # --- una pieza de una figura abierta ---
        if m.pieza is not None:
            f, p = m.pieza
            if m.seguido("abrir", m.abierta, 2) or f.muere is not None or f.abierto_objetivo == 0 or p not in f.piezas:
                v = m.lanzamiento(self.W)
                if v is not None and f.muere is None and f.abierto_objetivo:
                    self._lanzar(m, v)
                f.anclada, m.pieza = False, None
                return
            f.correr(p, m.agarre["mueve"], *(m.palma - m.agarre["palma"]))
            return
        # --- holograma anclado con el puño ---
        if m.figura is not None:
            f = m.figura
            if m.seguido("abrir", m.abierta, 2) or f.muere is not None:
                v = m.lanzamiento(self.W)
                if v is not None:
                    self._lanzar(m, v)
                elif e.fisica.activa:
                    m.solto = f                             # con la velocidad que ya le medía la física
                f.anclada, m.figura = False, None
                return
            if m.agarre.get("mango"):
                cuerpo.al_puño(f, m, m.visto)
            else:
                f.objetivo = m.palma + m.agarre["offset"]
                f.aplicar_rotacion(m.R @ m.agarre["R"].T)
                m.agarre["R"] = m.R.copy()
            f.escala_objetivo = float(np.clip(m.agarre["escala"] * m.tam / m.agarre["tam"], 30, 0.42 * self.H))
            return
        if m.seguido("puño", m.puño, 3):
            if self._jala(m):
                return
            panel = next((p for p in reversed(e.paneles.lista) if p.muere is None and not p.anclado and p.contiene(m.palma, 20)), None)
            if panel is not None:
                m.panel, panel.anclado, m.agarre = panel, True, {"offset": panel.centro - m.palma}
                return
            f = self._al_alcance(m)
            if f is not None:
                f.anclada = True
                e.al_frente(f)
                if getattr(f, "abierto", 0) > 0.45 and len(f.piezas) > 1:
                    p = min(f.piezas, key=lambda p: np.linalg.norm(f.en_pantalla(p) - m.palma))
                    m.pieza, m.agarre = (f, p), {"palma": m.palma.copy(), "mueve": p.mueve.copy()}
                    return
                m.figura = f
                g = mango(f) if getattr(f, "ancla", None) is None else None
                m.agarre = {"offset": f.centro - m.palma, "R": m.R.copy(), "tam": m.tam, "mango": g, "t": m.visto, "V": cuerpo.visible(f),
                            "escala": cuerpo.crecer(f, g, f.escala, m.tam) if g else f.escala}
                return

        # --- botones de los paneles ---
        if m.solo_indice and e.paneles.lista and e.paneles.tocar(m.indice, m.visto):
            return

        # --- barra de volumen con el índice ---
        b = e.barra
        if b is not None:
            x, y = m.indice
            alcance = max(30, 0.035 * self.W) * (1.8 if b.tomada else 1)
            sobre = m.solo_indice and abs(x - b.x) < alcance and b.arriba - 40 < y < b.abajo + 40
            if m.seguido("barra", sobre, 3):
                b.tomada, m.en_barra = True, True
                meta = b.nivel_en(y)
                paso = 1.1 * dt                             # como mucho 110 % por segundo: sin sustos de volumen
                b.nivel += float(np.clip(meta - b.nivel, -paso, paso))
                self.poner_volumen(b.nivel)
                return
            if not sobre and getattr(m, "en_barra", False):
                b.tomada = m.en_barra = False

        # --- pinza ---
        if m.trazo is not None:
            if m.pinza:
                if np.linalg.norm(m.punto - m.trazo[-1]) > 3:
                    m.trazo.append(m.punto.copy())
                return
            puntos, m.trazo = m.trazo, None
            e.trazo_vivo.pop(m.id, None)
            que = e.terminar_trazo(puntos)
            if que == "volumen":
                self.avisar("🔊 Barra de volumen lista: recórrela con el índice.")
            elif que is None:
                self._vertice(m, puntos[0])
            return
        if m.grupo is not None:
            if not m.pinza:
                v = m.lanzamiento(self.W)
                if v is not None:
                    self._lanzar(m, v)
                m.grupo = None
                return
            e.grupo_arrastrado = m.grupo
            e.mover_grupo(m.punto - m.antes)
            m.antes = m.punto.copy()
            return
        if m.pinza:
            asa = e.medidas.asa_en(m.punto) if e.medidas.activas else None
            if asa is not None and asa[1].muere is None and not asa[1].anclada:
                asa[1].anclada, m.asa = True, (asa, m.punto.copy(), 1.0)
                return
            grupo = self._grupo_cercano(m.punto)
            if grupo:
                m.grupo, m.antes = grupo, m.punto.copy()
            else:
                m.trazo = [m.punto.copy()]
                e.trazo_vivo[m.id] = m.trazo

    def _al_alcance(self, m):
        """Lo que agarra ese puño: lo suelto más cercano (por su centro o por su mango); si no hay, algo que lleves puesto."""
        vivas = [f for f in self.escena.figuras_3d if f.muere is None and not f.anclada and not getattr(f, "oculta", False)]

        def lejos(f):
            d = float(np.linalg.norm(f.centro - m.palma))
            g = mango(f) if not getattr(f, "abierto", 0) else None
            return min(d, float(np.linalg.norm(f.centro + cuerpo.en_mango(f, g, cuerpo.visible(f), f.escala) - m.palma))) if g else d
        sueltas = [(d, i) for i, f in enumerate(vivas) if getattr(f, "ancla", None) is None
                   for d in [lejos(f)] if d < max(90, (1.5 + 0.7 * getattr(f, "abierto", 0)) * f.escala)]
        if sueltas:
            return vivas[min(sueltas)[1]]
        puestas = [(float(np.linalg.norm(f.centro - m.palma)) / f.escala, i) for i, f in enumerate(vivas)
                   if getattr(f, "ancla", None) is not None and f.ancla.parte != "mano"]
        return vivas[min(puestas)[1]] if puestas and min(puestas)[0] < 0.9 else None

    def _vertice(self, m, p):
        """Pinza corta: como en VnAct, los otros dedos doblados conectan al grupo."""
        e = self.escena
        conectar = not any(m.dedos[1:])
        if not conectar:
            e.iniciar_grupo_nuevo()
        e.agregar_vertice(p, conectar_a_grupo=conectar)
        if conectar and e.arista_a_barra():
            self.avisar("🔊 Barra de volumen lista: recórrela con el índice.")

    def _grupo_cercano(self, p):
        e = self.escena
        for i, v in enumerate(e.vertices):
            if np.linalg.norm(v - p) < 32:
                return next((g for g in e.grupos + [e.grupo_actual] if i in g), [i])
        for i, j in e.aristas:
            a, b = e.vertices[i], e.vertices[j]
            k = float(np.clip(np.dot(p - a, b - a) / (np.dot(b - a, b - a) + 1e-6), 0, 1))
            if np.linalg.norm(a + k * (b - a) - p) < 26:
                return next((g for g in e.grupos + [e.grupo_actual] if i in g), [i, j])
        return None
