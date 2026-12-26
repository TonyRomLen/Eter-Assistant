"""
Física de los hologramas: gravedad, rebotes y choques. Apagada, nada de esto corre.

El contorno de cada figura es el de su malla ya proyectada, no un círculo: una espada choca como espada.
Lo que tienes agarrado y tu palma abierta empujan, pero nada los empuja a ellos.
"""

import math

import numpy as np

from .figuras import VISTA, rot

PX_POR_METRO = 260
MUNDOS = {"tierra": 9.8, "luna": 1.62, "marte": 3.7, "jupiter": 24.8, "cero": 0.0, "reves": -9.8}
REBOTE, REBOTE_CERO = 0.55, 0.92
REDONDAS = {"esfera", "icosaedro", "anillo"}


class Fisica:
    def __init__(self):
        self.activa, self.mundo, self.g = False, "tierra", 0.0
        self.suelo = 0.0

    def poner(self, mundo):
        self.mundo, self.g = mundo, MUNDOS[mundo] * PX_POR_METRO
        self.activa = True

    def quitar(self, figuras):
        self.activa = False
        for f in figuras:
            f.sin_piso, f.vel, f.omega = False, None, 0.0
            f.objetivo = f.centro.copy()

    @staticmethod
    def contorno(f):
        """Puntos de la figura en pantalla, medidos desde su centro. Se rehace solo si giró, creció o se abrió."""
        clave = (f.R.tobytes(), round(f.escala, 1), f.estado())
        if getattr(f, "_contorno", (None,))[0] != clave:
            piezas = getattr(f, "piezas", None)
            v = f.vertices if piezas is None else np.concatenate([p.vertices + f.corrida(p) for p in piezas])
            f._contorno = clave, f._proyectar(v @ (VISTA @ f.R).T, 0, 0).astype(np.float32)
        return f._contorno[1]

    def paso(self, figuras, manos, W, H, t, dt):
        if not self.activa or dt <= 0:
            return
        self.suelo = 0.94 * H if self.g >= 0 else 0.06 * H
        vivas = [f for f in figuras if f.muere is None and f.vuelo is None and f.presencia(t) > 0.6]
        for i, f in enumerate(vivas):
            f.sin_piso = True
            if f.vel is None:
                f.vel = np.zeros(2, np.float32)
                if self.g == 0:                             # sin peso, quietas parecerían apagadas: se van a la deriva
                    f.vel = np.array([math.cos(2.4 * i + 0.5), math.sin(2.4 * i + 0.5)], np.float32) * 45
            antes = getattr(f, "_antes", None)
            f.mano = f.anclada or f.guiada > t              # la llevas tú: mueve a las demás, no se mueve sola
            if f.mano:
                f.vel = np.clip((f.centro - antes) / dt, -2 * W, 2 * W) if antes is not None else f.vel * 0
                f.omega = 0.0
        palmas = [m for m in manos if m.abierta and t - m.visto < 0.12]
        n = 2
        for _ in range(n):
            self._avanzar([f for f in vivas if not f.mano], W, H, dt / n)
            for i, a in enumerate(vivas):
                for b in vivas[i + 1:]:
                    if not (a.mano and b.mano):
                        self._chocar(a, b)
            for m in palmas:
                self._palma(m, vivas, dt)
        for m in palmas:
            m.palma_antes = m.palma.copy()
        for m in manos:
            if m not in palmas:
                m.palma_antes = None
        for f in vivas:
            if not f.mano:
                self._girar(f, dt)
                f.objetivo = f.centro.copy()
            f._antes = f.centro.copy()

    def _avanzar(self, libres, W, H, dt):
        e = REBOTE if self.g else REBOTE_CERO
        for f in libres:
            f.vel = f.vel + np.array([0, self.g * dt], np.float32)
            rapidez = float(np.linalg.norm(f.vel))
            if rapidez > 2.2 * W:
                f.vel = f.vel * (2.2 * W / rapidez)
            p = f.centro + f.vel * dt
            c = self.contorno(f)
            (x0, y0), (x1, y1) = c.min(axis=0), c.max(axis=0)
            f.apoyada = False
            for eje, a, b, fin in ((0, x0, x1, W), (1, y0, y1, H)):
                bajo, alto = -a, fin - b
                if eje == 1 and self.g > 0:
                    alto = self.suelo - b
                elif eje == 1 and self.g < 0:
                    bajo = self.suelo - a
                if alto < bajo:                             # más grande que la pantalla
                    p[eje] = (alto + bajo) / 2
                    f.vel[eje] = 0
                    continue
                toca = -1 if p[eje] < bajo else 1 if p[eje] > alto else 0
                if not toca:
                    continue
                p[eje] = bajo if toca < 0 else alto
                if f.vel[eje] * toca > 0:
                    golpe = abs(float(f.vel[eje]))
                    chico = eje == 1 and self.g and golpe < 40 + 3 * abs(self.g) * dt
                    f.vel[eje] = 0 if chico else -f.vel[eje] * e
                    if not chico and eje == 1 and abs(f.vel[0]) > 40:
                        f.omega += float(f.vel[0]) / (2.2 * f.escala) * 0.5
                if eje == 1 and self.g and toca * self.g > 0:
                    f.apoyada = True
                    f.vel[0] *= math.exp(-dt * (0.5 if f.nombre in REDONDAS else 3.0))
                    if abs(f.vel[0]) < 4:
                        f.vel[0] = 0
            f.centro = p.astype(np.float32)

    def _chocar(self, a, b):
        d = b.centro - a.centro
        lejos = float(np.linalg.norm(d))
        if lejos > 5 * (a.escala + b.escala):
            return
        n = d / lejos if lejos > 1 else np.array([0, 1], np.float32)
        encima = float((self.contorno(a) @ n).max() - (self.contorno(b) @ n).min()) - lejos
        if encima <= 0:
            return
        wa, wb = (0.0 if f.mano else (90 / f.escala) ** 2 for f in (a, b))
        parte = 0.8 * max(0.0, encima - 0.5) / (wa + wb)
        a.centro, b.centro = a.centro - n * parte * wa, b.centro + n * parte * wb
        if self.g and abs(n[1]) > 0.93:                     # en equilibrio sobre una punta no se queda: resbala
            bajo, alto = (a, b) if n[1] * self.g < 0 else (b, a)
            arriba = np.array([0, -1.0 if self.g > 0 else 1.0], np.float32)
            c = self.contorno(bajo)
            tope = c[(c @ arriba) > float((c @ arriba).max()) - 6, 0]
            if not alto.mano and float(np.ptp(tope)) < 0.35 * bajo.escala:
                lado = 1.0 if alto.centro[0] >= bajo.centro[0] else -1.0
                alto.vel = alto.vel + np.array([lado * 25, 0], np.float32)
                alto.omega += lado * 0.12
        acerca = float((b.vel - a.vel) @ n)
        if acerca < 0:
            rebote = (REBOTE if self.g else REBOTE_CERO) if -acerca > 60 else 0.0
            j = -(1 + rebote) * acerca / (wa + wb)
            a.vel, b.vel = a.vel - n * j * wa, b.vel + n * j * wb
            if -acerca > 90:
                lado = float((b.vel - a.vel) @ np.array([-n[1], n[0]]))
                for f, w in ((a, wa), (b, wb)):
                    f.omega += (1 if w else 0) * float(np.clip(lado / (3 * f.escala), -3, 3))

    def _palma(self, m, vivas, dt):
        """Tu mano abierta es una raqueta: sostiene, empuja y golpea."""
        r = 0.75 * m.tam
        v = (m.palma - m.palma_antes) / dt if m.palma_antes is not None else np.zeros(2, np.float32)
        for f in vivas:
            if f.mano:
                continue
            d = f.centro - m.palma
            lejos = float(np.linalg.norm(d))
            n = d / lejos if lejos > 1 else np.array([0, -1], np.float32)
            encima = r - float((self.contorno(f) @ n).min()) - lejos
            if m.solto is f:                                # acabas de soltarla: no la avientes con la misma mano
                if encima <= 0:
                    m.solto = None
                continue
            if encima <= 0:
                continue
            f.centro = (f.centro + n * min(encima, 40)).astype(np.float32)
            acerca = float((f.vel - v) @ n)
            if acerca < 0:
                f.vel = f.vel - n * acerca * (1.5 if -acerca > 120 else 1.0)

    def _girar(self, f, dt):
        """Gira por los golpes; apoyada, cae sobre su cara más cercana al piso."""
        if f.apoyada and f.nombre in REDONDAS:
            f.omega = float(f.vel[0]) / (1.15 * f.escala)
        elif f.apoyada:
            f.omega *= math.exp(-dt * 6)
        else:
            f.omega *= math.exp(-dt * 0.4)
        f.omega = float(np.clip(f.omega, -9, 9))
        if abs(f.omega) > 0.05:
            f.R = (rot("z", f.omega * dt) @ f.R).astype(np.float32)
        else:
            f.omega = 0.0
        if f.apoyada and f.nombre not in REDONDAS and abs(f.omega) < 1.5:
            abajo = np.array([0, 1.0 if self.g > 0 else -1.0, 0], np.float32)
            normales = np.array([c.normal for c in f.mallas]) if f.mallas and len(f.mallas) <= 16 else np.vstack([np.eye(3), -np.eye(3)])
            n = (normales @ f.R.T)
            n = n[int((n @ abajo).argmax())]
            eje = np.cross(n, abajo)
            seno = float(np.linalg.norm(eje))
            angulo = math.atan2(seno, float(n @ abajo))
            if angulo > 0.01 and seno > 1e-6:
                f.aplicar_rotacion(_alrededor(eje / seno, angulo * min(1.0, 9 * dt) if angulo > 0.03 else angulo))


def _alrededor(eje, a):
    x, y, z = eje
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]], np.float32)
    return np.eye(3, dtype=np.float32) + math.sin(a) * K + (1 - math.cos(a)) * (K @ K)
