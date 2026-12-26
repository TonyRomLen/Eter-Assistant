"""
Figuras hechas de varias piezas: se arman desde un plan, se abren, se guardan y se exportan a STL.

Un plan no lleva coordenadas. Cada pieza dice a cuál va pegada, por qué lado y de qué tamaño es; aquí
se lanza un rayo contra la malla de la otra y se apoya justo en su superficie. Por eso nada queda flotando.

Ejes, como en figuras.py: x derecha, y hacia abajo, z hacia el fondo.
"""

import base64
import hashlib
import json
import math
import re
import struct
import unicodedata
import zlib
from difflib import get_close_matches
from pathlib import Path

import cv2
import numpy as np

from .figuras import DISTANCIA, FIGURAS, VISTA, Cara, Holograma, crear_esfera, crear_prisma, crear_toro, rot
from .texturas import VARIANTES
from .vn_act import crear_cilindro

CARPETA = Path(__file__).resolve().parents[2] / "data" / "hologramas"
MAX_PIEZAS, MAX_COPIAS = 14, 30
RADIO = 1.6                 # del centro a la punta más lejana, ya armada
RADIO_ABIERTA = 2.1         # hasta dónde llegan las piezas al abrirse

LADOS = {"arriba": (0, -1, 0), "abajo": (0, 1, 0), "derecha": (1, 0, 0), "izquierda": (-1, 0, 0),
         "frente": (0, 0, -1), "atras": (0, 0, 1)}
REPETIR = ("no", "par", "esquinas", "alrededor")


# ============================================================
# MALLAS
# ============================================================
def coser(v, caras):
    """Todas las caras con el mismo sentido y hacia afuera (lo necesitan la luz y el STL)."""
    caras = [list(c) for c in caras]
    duenas = {}
    for k, c in enumerate(caras):
        for a, b in zip(c, c[1:] + c[:1]):
            duenas.setdefault((min(a, b), max(a, b)), []).append(k)
    vistas = set()
    for inicio in range(len(caras)):
        if inicio in vistas:
            continue
        vistas.add(inicio)
        grupo, fila = [inicio], [inicio]
        while fila:
            c = caras[fila.pop()]
            for a, b in zip(c, c[1:] + c[:1]):
                for k in duenas[(min(a, b), max(a, b))]:
                    if k in vistas:
                        continue
                    o = caras[k]
                    if (a, b) in zip(o, o[1:] + o[:1]):         # la vecina debe recorrer la orilla al revés
                        o.reverse()
                    vistas.add(k)
                    grupo.append(k)
                    fila.append(k)
        if _volumen(v, [caras[k] for k in grupo]) < 0:
            for k in grupo:
                caras[k].reverse()
    return caras


def _volumen(v, caras):
    c0 = v.mean(axis=0)
    return sum(float(np.dot(v[c[0]] - c0, np.cross(v[c[i]] - c0, v[c[i + 1]] - c0))) for c in caras for i in range(1, len(c) - 1)) / 6


def _tronco():
    """Caja que se angosta hacia arriba: alas, aletas, cuerpos."""
    v = [[x * k, y, z * k] for y, k in ((1, 1.0), (-1, 0.5)) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return np.array(v, np.float32), [[0, 1, 2, 3], [4, 5, 6, 7]] + [[i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i] for i in range(4)]


def _techo():
    """Prisma triangular acostado, con el filo arriba y a lo largo del fondo."""
    v = [[x, y, z] for z in (-1, 1) for x, y in ((-1, 1), (1, 1), (0, -1))]
    return np.array(v, np.float32), [[0, 1, 2], [3, 4, 5]] + [[i, (i + 1) % 3, 3 + (i + 1) % 3, 3 + i] for i in range(3)]


def _cupula():
    v, caras = crear_esfera(12, 8)
    arriba = [i for i in range(len(v)) if v[i, 1] < 1e-3]
    nuevo = {i: k for k, i in enumerate(arriba)}
    caras = [[nuevo[i] for i in c] for c in caras if all(i in nuevo for i in c)]
    orilla = sorted((i for i in arriba if abs(v[i, 1]) < 1e-3), key=lambda i: math.atan2(v[i, 2], v[i, 0]))
    return v[arriba], caras + [[nuevo[i] for i in orilla]]


_FORMAS = {
    "caja": FIGURAS["cubo"], "cilindro": lambda: crear_cilindro(n=12), "cono": FIGURAS["cono"],
    "esfera": lambda: crear_esfera(12, 8), "cupula": _cupula, "piramide": FIGURAS["piramide"], "tronco": _tronco,
    "techo": _techo, "anillo": lambda: crear_toro(16, 6), "hexagono": lambda: crear_prisma(6), "diamante": FIGURAS["octaedro"],
}
FORMAS = tuple(_FORMAS)
_hechas = {}


def unidad(forma):
    """La forma metida justo en el cubo de −1 a 1, con la punta hacia arriba."""
    if forma not in _hechas:
        v, caras = _FORMAS[forma]()
        a, b = v.min(axis=0), v.max(axis=0)
        v = (v - (a + b) / 2) / ((b - a) / 2)
        if forma in ("cono", "piramide") and np.ptp(v[v[:, 1] < 0][:, 0]) > 0.5:
            v = v * [1, -1, 1]
        _hechas[forma] = v.astype(np.float32), coser(v, caras)
    return _hechas[forma]


_GIROS = {"arriba": np.eye(3, dtype=np.float32), "abajo": rot("x", math.pi), "derecha": rot("z", math.pi / 2),
          "izquierda": rot("z", -math.pi / 2), "frente": rot("x", math.pi / 2), "atras": rot("x", -math.pi / 2)}


def _rayo(v, caras, origen, d):
    """Primer punto de la malla que toca un rayo; None si pasa de largo."""
    t = np.array([[c[0], c[i], c[i + 1]] for c in caras for i in range(1, len(c) - 1)])
    a, e1, e2 = v[t[:, 0]], v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]
    h = np.cross(np.broadcast_to(d, e2.shape), e2)
    det = (e1 * h).sum(axis=1)
    bien = np.abs(det) > 1e-9
    inv = np.where(bien, 1 / np.where(bien, det, 1), 0)
    s = origen - a
    u = (s * h).sum(axis=1) * inv
    q = np.cross(s, e1)
    w, k = (q @ d) * inv, (e2 * q).sum(axis=1) * inv
    ok = bien & (u > -1e-5) & (w > -1e-5) & (u + w < 1 + 1e-5) & (k > 0)
    return origen + d * k[ok].min() if ok.any() else None


# ============================================================
# PLAN → PIEZAS
# ============================================================
class _CaraLisa:
    """Triángulo de una pieza densa: nunca lleva textura, así que le basta con esto."""
    __slots__ = ("idx", "normal", "centro", "variante")

    def __init__(self, idx, normal, centro):
        self.idx, self.normal, self.centro, self.variante = idx, normal, centro, VARIANTES[0]


LUZ = np.array([-0.45, -0.65, -0.61], np.float32)       # de dónde viene la luz: arriba, a la izquierda y de frente


class Pieza:
    """
    Una pieza ya en su lugar. `padre` y `dir` dicen hacia dónde se aparta al abrir la figura.
    fina: (vértices, triángulos) con todo el detalle, para el STL; lo que se dibuja es la malla ligera.
    """
    DENSA = 120             # con más triángulos que esto se pinta como superficie sólida

    def __init__(self, nombre, vertices, caras, padre=-1, direccion=(0, 0, 0), fina=None):
        self.nombre, self.padre = str(nombre), int(padre)
        self.dir = np.array(direccion, np.float32)
        self.caras = [list(c) for c in caras]
        self.vertices = np.asarray(vertices, np.float32)
        self.mueve = np.zeros(3, np.float32)            # lo que la corriste tú con la mano
        self.aparta = np.zeros(3, np.float32)           # lo que se aparta con la figura abierta del todo
        self.fina = None if fina is None else (np.asarray(fina[0], np.float32), np.asarray(fina[1], np.int32))
        self.densa = len(self.caras) > self.DENSA and all(len(c) == 3 for c in self.caras)
        self.aristas = None
        self.preparar()

    def transformar(self, k, corre=0.0):
        """(v − corre) · k, en las dos mallas."""
        self.vertices = ((self.vertices - corre) * k).astype(np.float32)
        if self.fina is not None:
            self.fina = ((self.fina[0] - corre) * k).astype(np.float32), self.fina[1]
        self.preparar()

    def preparar(self):
        v, self._arr = self.vertices, None
        self.centro = (v.min(axis=0) + v.max(axis=0)) / 2
        self.radio = float(np.linalg.norm(v - self.centro, axis=1).max())
        if self.densa:
            q = v[np.array(self.caras)]
            n = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
            n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)
            self.mallas = [_CaraLisa(*x) for x in zip(self.caras, n, q.mean(axis=1))]
        else:
            self.mallas = [Cara(c, v, VARIANTES[i % len(VARIANTES)]) for i, c in enumerate(self.caras)]
        if self.aristas is not None:                    # estirarla no cambia qué toca a qué
            return
        cuenta = {}
        for k, c in enumerate(self.caras):
            for a, b in zip(c, c[1:] + c[:1]):
                cuenta.setdefault((min(a, b), max(a, b)), []).append(k)
        self.aristas = list(cuenta.items())


def _numero(x, defecto, a, b):
    try:
        x = float(x)
        return min(b, max(a, x)) if math.isfinite(x) else defecto
    except (TypeError, ValueError):
        return defecto


def limpiar_plan(plan):
    """Lo que mandó el modelo, dentro de límites: formas que existen, medidas sanas y padres que van antes."""
    crudas = [p for p in plan if isinstance(p, dict) and p.get("forma") in _FORMAS][:MAX_PIEZAS]
    if not crudas:
        raise ValueError("el plan no trae ninguna pieza que exista")
    limpias, nombres = [], []
    for i, p in enumerate(crudas):
        nombre = re.sub(r"\s+", " ", str(p.get("nombre") or p["forma"])).strip().lower()[:24]
        while nombre in nombres:
            nombre += "'"
        pegada = str(p.get("pegada_a") or "").strip().lower()
        padre = -1 if i == 0 else nombres.index(pegada) if pegada in nombres else \
            nombres.index((get_close_matches(pegada, nombres, 1, 0.7) or nombres[:1])[0])
        nombres.append(nombre)
        limpias.append({
            "nombre": nombre, "forma": p["forma"], "pegada_a": nombres[padre] if i else "",
            "lado": p.get("lado") if p.get("lado") in LADOS else "centro",
            "apunta": p.get("apunta") if p.get("apunta") in LADOS else "arriba",
            **{k: _numero(p.get(k), 20.0, 0.5, 400) for k in ("ancho", "alto", "fondo")},
            **{k: _numero(p.get(k), 0.0, -1, 1) for k in ("x", "y", "z")},
            "repetir": p.get("repetir") if p.get("repetir") in REPETIR and i else "no",
            "cantidad": int(_numero(p.get("cantidad"), 4, 2, 8)),
        })
    for p in limpias:
        _enderezar(p)
    mayor = max(p[k] for p in limpias for k in ("ancho", "alto", "fondo"))
    for p in limpias:                                   # nada tan delgado que no se vea ni se pueda imprimir
        for k in ("ancho", "alto", "fondo"):
            p[k] = max(p[k], 0.018 * mayor)
    return limpias


def _enderezar(p):
    """Tropiezos típicos del modelo que se ven en los propios datos de la pieza."""
    # «pedal izquierdo» y «pedal derecho» puestos en el mismo punto
    signo = -1 if re.search(r"\bizq|_izq", p["nombre"]) else 1 if re.search(r"\bder(?:$|ech|\b)|_der", p["nombre"]) else 0
    if signo and p["repetir"] == "no":
        if p["lado"] in ("derecha", "izquierda"):
            p["lado"] = "derecha" if signo > 0 else "izquierda"
        elif abs(p["x"]) < 0.1:
            p["x"] = 0.7 * signo
    elif p["repetir"] == "no" and re.match(r"(?:alas?|brazos?|orejas?|ojos?|piernas?)\b", p["nombre"]) and p["pegada_a"]:
        p["repetir"] = "par"                            # nadie dibuja un pájaro con una sola ala
    # «cañón» parado como poste
    if re.match(r"cañ[oó]n", p["nombre"]) and p["alto"] > 1.5 * p["fondo"]:
        p["lado"] = "atras" if p["lado"] == "atras" else "frente"
        p["alto"], p["fondo"], p["apunta"] = min(p["ancho"], p["fondo"]), p["alto"], p["lado"]
    # un cañón que sale al frente, más largo hacia el frente, pero con el eje parado
    medidas = {"frente": p["fondo"], "atras": p["fondo"], "derecha": p["ancho"], "izquierda": p["ancho"]}
    if p["forma"] in ("cilindro", "cono", "hexagono", "piramide", "tronco") and p["apunta"] in ("arriba", "abajo") and \
            medidas.get(p["lado"], 0) > 1.4 * max(p["alto"], p["ancho"] if p["lado"] in ("frente", "atras") else p["fondo"]):
        p["apunta"] = p["lado"]


def _copias(p, centro):
    """Transformaciones (M, corrimiento) de cada copia alrededor de la pieza que la sostiene."""
    lado, uno = p["lado"], np.eye(3, dtype=np.float32)
    espejo = lambda *ejes: np.diag([-1.0 if e in ejes else 1.0 for e in "xyz"]).astype(np.float32)
    if p["repetir"] == "par":
        M = [uno, espejo("x")]
    elif p["repetir"] == "esquinas":
        otro = "y" if lado in ("frente", "atras") else "z"
        M = [uno, espejo("x"), espejo(otro), espejo("x", otro)]
    elif p["repetir"] == "alrededor":
        eje = "z" if lado in ("frente", "atras") else "y"
        M = [rot(eje, 2 * math.pi * k / p["cantidad"]) for k in range(p["cantidad"])]
    else:
        M = [uno]
    return [(m, centro - m @ centro) for m in M]


def armar(plan):
    """Plan → (plan limpio, [Pieza]) con cada pieza tocando a la que la sostiene."""
    plan = limpiar_plan(plan)
    mayor = max(p[k] for p in plan for k in ("ancho", "alto", "fondo"))
    hechas, piezas = {}, []                             # nombre → {v, caras, centro, copias: [(M, t, índice)]}
    for p in plan:
        v, caras = unidad(p["forma"])
        medio = np.array([p["ancho"], p["alto"], p["fondo"]], np.float32) / 2
        v = (v @ _GIROS[p["apunta"]].T) * medio
        corre = np.array([p["x"], -p["y"], -p["z"]], np.float32)
        if not p["pegada_a"]:
            hechas[p["nombre"]] = {"v": v, "caras": caras, "centro": np.zeros(3, np.float32),
                                   "copias": [(np.eye(3, dtype=np.float32), np.zeros(3, np.float32), len(piezas))]}
            piezas.append(Pieza(p["nombre"], v, caras))
            continue
        base = hechas[p["pegada_a"]]
        if p["repetir"] == "alrededor" and p["lado"] in ("arriba", "abajo") and np.abs(corre[[0, 2]]).max() < 0.1 and \
                p["ancho"] > float(np.ptp(base["v"], axis=0)[0]):
            p["repetir"] = "no"                         # un rotor más ancho que su base va una vez, al centro
        a, b = base["v"].min(axis=0), base["v"].max(axis=0)
        centro, mitad = (a + b) / 2, (b - a) / 2
        if p["lado"] == "centro":
            d = np.zeros(3, np.float32)
            if p["repetir"] in ("par", "esquinas") and abs(corre[0]) < 0.1:
                corre[0] = 0.6
            if p["repetir"] == "esquinas" and abs(corre[2]) < 0.1:
                corre[2] = -0.6
            lugar = centro + np.clip(corre, -0.95, 0.95) * mitad
        else:
            d = np.array(LADOS[p["lado"]], np.float32)
            libre = 1 - np.abs(d)
            corre = np.clip(corre, -0.95, 0.95) * libre
            if p["repetir"] in ("par", "esquinas"):     # una copia encima de otra no sirve: se separan
                ejes = {"par": [0], "esquinas": [0, 1] if p["lado"] in ("frente", "atras") else [0, 2]}[p["repetir"]]
                for e in ejes:
                    if libre[e] and abs(corre[e]) < 0.1:
                        corre[e] = 0.6
            elif p["repetir"] == "alrededor" and p["lado"] in ("arriba", "abajo") and np.abs(corre).max() < 0.1:
                corre[0] = 0.7
            toque = None
            for k in (1, 0.85, 0.7, 0.5, 0.25, 0):      # en una esfera la esquina no toca: se acerca hasta tocar
                desde = centro + corre * k * mitad + d * (float(np.abs(d) @ mitad) * 2 + 1)
                toque = _rayo(base["v"], base["caras"], desde, -d)
                if toque is not None:
                    break
            if toque is None:                           # el hueco de un anillo: a su orilla
                toque = centro + d * mitad
            grueso = float(np.abs(d) @ medio)
            entra = 0.12 * min(2 * grueso, 2 * float(np.abs(d) @ mitad))
            lugar = toque + d * (grueso - entra)
        v = v + lugar
        propias = _copias(p, centro)
        copias = []
        for M0, t0, padre in base["copias"]:
            for M1, t1 in propias:
                if len(piezas) >= MAX_COPIAS:
                    break
                M, t = M0 @ M1, M0 @ t1 + t0
                volteada = np.linalg.det(M) < 0
                hacia = d if d.any() else (lugar - centro) / (float(np.linalg.norm(lugar - centro)) + 1e-6)
                puesta = v @ M.T + t
                aqui = (puesta.min(axis=0) + puesta.max(axis=0)) / 2
                if any(np.abs(aqui - o.centro).max() < 0.02 * mayor and np.abs(np.ptp(puesta, axis=0) - np.ptp(o.vertices, axis=0)).max()
                       < 0.05 * mayor for o in piezas):
                    continue                            # la misma pieza dos veces («ala izq» y «ala der», las dos en par)
                copias.append((M, t, len(piezas)))
                piezas.append(Pieza(p["nombre"], puesta, [c[::-1] for c in caras] if volteada else caras, padre, M @ hacia))
        hechas[p["nombre"]] = {"v": v, "caras": caras, "centro": lugar, "copias": copias or base["copias"][:1]}
    return plan, encajar(piezas)


def encajar(piezas):
    """Centra y ajusta el tamaño del conjunto, y calcula cuánto se aparta cada pieza al abrirse."""
    v = np.concatenate([p.vertices for p in piezas])
    centro = (v.min(axis=0) + v.max(axis=0)) / 2
    k = RADIO / (float(np.linalg.norm(v - centro, axis=1).max()) + 1e-9)
    for p in piezas:
        p.transformar(k, centro)
    if len(piezas) > 1:
        suelta = []
        for p in piezas:                                # la rama entera se aparta con la pieza que la sostiene
            if p.padre < 0:
                suelta.append(np.zeros(3, np.float32))
                continue
            otra = p.centro - piezas[p.padre].centro
            otra = otra - p.dir * float(otra @ p.dir)
            suelta.append(suelta[p.padre] + p.dir + 0.8 * otra)
        suelta = np.array(suelta)
        for hueco in np.arange(0.75, 0.05, -0.05):
            c = np.array([p.centro for p in piezas]) + suelta * hueco
            r = np.array([p.radio for p in piezas])[:, None]
            medio = ((c - r).min(axis=0) + (c + r).max(axis=0)) / 2
            if (np.linalg.norm(c - medio, axis=1) + 0.7 * r[:, 0]).max() < RADIO_ABIERTA:
                break
        for p, s in zip(piezas, suelta):
            p.aparta = (s * hueco - medio).astype(np.float32)
    return piezas


# ============================================================
# EN PANTALLA
# ============================================================
class Modelo(Holograma):
    """Holograma de varias piezas. `abierto`: 0 armado, 1 desarmado."""

    def __init__(self, nombre, piezas, centro_px, escala_px=95.0, paleta="azul", plan=None):
        self.piezas, self.plan = piezas, plan
        self.abierto = self.abierto_objetivo = 0.0
        super().__init__(nombre, np.zeros((1, 3), np.float32), [], centro_px, escala_px, paleta)

    def actualizar(self, t, dt):
        super().actualizar(t, dt)
        if self.abierto != self.abierto_objetivo:
            self.abierto += (self.abierto_objetivo - self.abierto) * (1 - math.exp(-dt * 9))
            if abs(self.abierto_objetivo - self.abierto) < 0.004:
                self.abierto = self.abierto_objetivo
        if self.abierto_objetivo == 0:                  # al armarla, lo que moviste vuelve a su sitio
            for p in self.piezas:
                p.mueve = p.mueve * math.exp(-dt * 9) if np.abs(p.mueve).max() > 0.004 else np.zeros(3, np.float32)

    def estado(self):
        return self.version, self.sin_piso, round(self.abierto, 3), len(self.piezas), b"".join(np.round(p.mueve, 3).tobytes() for p in self.piezas)

    def corrida(self, p):
        return p.aparta * self.abierto + p.mueve

    def dibujar_energia(self, L, cx, cy):
        densas = [p for p in self.piezas if p.densa]
        if densas:
            self._dibujar_solido(L, cx, cy, densas)
        for p in self.piezas:
            if not p.densa:
                self.dibujar_malla(L, cx, cy, p, self.corrida(p), 0.8 * p.radio)

    def _dibujar_solido(self, L, cx, cy, piezas):
        """Figuras de miles de triángulos: superficie con sombra que tapa lo de atrás, y un filo claro donde acaba cada pieza."""
        giro = (VISTA @ self.R if self.base else self.R).T
        puntos, hondo, tono = [], [], []
        for k, p in enumerate(piezas):
            if getattr(p, "_solido", None) is None or p._solido[0] is not p.vertices:
                c = np.array([m.idx for m in p.mallas])
                t = p.vertices[c]
                n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
                if np.einsum("ij,ij->i", t[:, 0], n).sum() < 0:
                    n = -n
                en_punta = np.zeros_like(p.vertices)            # la luz se promedia entre caras vecinas: no se ven los triángulos
                for j in range(3):
                    np.add.at(en_punta, c[:, j], n)
                suave = en_punta[c].sum(axis=1)
                unir = lambda x: x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
                p._solido = p.vertices, c, unir(n), unir(suave)
            _, c, n, suave = p._solido
            v = (p.vertices + self.corrida(p)) @ giro
            vista = v[c].mean(axis=1) + np.array([0, 0, DISTANCIA], np.float32)
            ve = np.flatnonzero(((n @ giro) * vista).sum(axis=1) < 0)
            s = suave[ve] @ giro
            luz_ = np.clip(s @ LUZ, 0, 1)
            orilla = (1 - np.clip(np.abs(s[:, 2]), 0, 1)) ** 2.5
            puntos.append(np.round(self._proyectar(v, cx, cy) * 8).astype(np.int32)[c[ve]])
            hondo.append(vista[ve, 2])
            tono.append(np.stack([18 + 105 * luz_ ** 1.3 + 70 * orilla, np.full(len(ve), 40 + k * 53 % 211), np.zeros(len(ve))], axis=1))
        puntos, hondo, tono = np.concatenate(puntos), np.concatenate(hondo), np.concatenate(tono)
        if not len(puntos):
            return
        x0, y0 = np.maximum(puntos.min(axis=(0, 1)) // 8 - 3, 0)
        x1, y1 = np.minimum(puntos.max(axis=(0, 1)) // 8 + 4, [L.shape[1], L.shape[0]])
        if x1 <= x0 or y1 <= y0:
            return
        capa = np.zeros((y1 - y0, x1 - x0, 3), np.uint8)        # canal 0: luz; canal 1: de qué pieza es
        puntos -= np.array([x0, y0], np.int32) * 8
        orden = np.argsort(-hondo)                              # de atrás hacia adelante
        for q, color in zip(puntos[orden], tono[orden].tolist()):
            cv2.fillConvexPoly(capa, q, color, cv2.LINE_8, 3)
        filo = cv2.morphologyEx(capa[..., 1], cv2.MORPH_GRADIENT, np.ones((2, 2), np.uint8))
        capa[..., 0][filo > 0] = 215
        cv2.add(L[y0:y1, x0:x1], capa[..., 0], L[y0:y1, x0:x1])

    # --- piezas sueltas ---
    def en_pantalla(self, p):
        """Centro de una pieza en píxeles."""
        c = (p.centro + self.corrida(p)) @ (VISTA @ self.R).T
        return self._proyectar(c[None], *self.centro)[0]

    def correr(self, p, desde, dx, dy):
        """Mueve una pieza (dx, dy) píxeles desde donde estaba, sin salirse del holograma."""
        giro = VISTA @ self.R
        quieta = giro @ (p.centro + p.aparta * self.abierto)
        meta = quieta + giro @ desde + np.array([dx, dy, 0], np.float32) / self.escala
        meta[:2] *= min(1.0, 2.1 / (float(np.linalg.norm(meta[:2])) + 1e-6))
        p.mueve = (giro.T @ (meta - quieta)).astype(np.float32)

    def quitar(self, fuera):
        """Saca piezas. Las que colgaban de ellas se quedan, colgadas de la que sigue."""
        quedan = [p for p in self.piezas if p not in fuera]
        for p in quedan:
            while p.padre >= 0 and self.piezas[p.padre] in fuera:
                p.padre = self.piezas[p.padre].padre
        sitio = {id(p): i for i, p in enumerate(quedan)}
        for p in quedan:
            p.padre = sitio[id(self.piezas[p.padre])] if p.padre >= 0 else -1
        if self.plan:
            nombres = {p.nombre for p in quedan}
            padres = {p["nombre"]: p["pegada_a"] for p in self.plan}
            plan = [dict(p) for p in self.plan if p["nombre"] in nombres]
            for p in plan:
                while p["pegada_a"] and p["pegada_a"] not in nombres:
                    p["pegada_a"] = padres[p["pegada_a"]]
            self.plan = plan
        self.piezas = quedan

    def soltar_pieza(self, p, t):
        """La pieza como holograma aparte, en el mismo lugar (para que salga volando)."""
        copia = Pieza(p.nombre, p.vertices - p.centro, p.caras, fina=p.fina and (p.fina[0] - p.centro, p.fina[1]))
        suelta = Modelo(p.nombre, [copia], self.en_pantalla(p), self.escala, self.paleta)
        suelta.R, suelta.nacio, suelta.base = self.R.copy(), t - 10, True
        suelta.sin_piso = True
        self.quitar([p])
        return suelta


def desde_figura(f):
    """Cualquier holograma como lista de piezas (en su propia escala)."""
    return f.piezas if isinstance(f, Modelo) else [Pieza(f.nombre, f.vertices, coser(f.vertices, f.caras))]


# ============================================================
# GUARDAR Y EXPORTAR
# ============================================================
def clave(nombre):
    s = unicodedata.normalize("NFD", str(nombre).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:50]
    return f"holo_{s}" if re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)\d", s) else s


def largo_mm(f):
    """Lo que mide su lado más largo, si ya le pusiste tamaño real."""
    v = np.concatenate([p.vertices for p in desde_figura(f)])
    return round(float(np.ptp(v, axis=0).max()) * f.mm, 2) if f.mm else None


def _empacar(a):
    return base64.b64encode(zlib.compress(np.ascontiguousarray(a).tobytes(), 6)).decode()


def _desempacar(s, tipo):
    return np.frombuffer(zlib.decompress(base64.b64decode(s)), tipo).reshape(-1, 3).copy()


def ruta_exacta(pedido):
    """Dónde vive la figura exacta de ese pedido. «un gato» y «el gato» son la misma; «un gato con alas» es otra."""
    s = unicodedata.normalize("NFD", str(pedido).lower())
    s = " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in s if unicodedata.category(c) != "Mn")))
    s = re.sub(r"^(?:un|una|unos|unas|el|la|los|las|mi|mis) ", "", s)
    corta = clave(s)
    if corta != s.replace(" ", "_"):                    # recortada: que dos pedidos largos no caigan en el mismo archivo
        corta += "_" + hashlib.sha1(s.encode()).hexdigest()[:8]
    return CARPETA / f"exacto_{corta}.json"


def guardar(f, nombre, ruta=None):
    """→ (ruta, si ya había una con ese nombre). La anterior se conserva como .anterior.json."""
    CARPETA.mkdir(parents=True, exist_ok=True)
    ruta = ruta or CARPETA / f"{clave(nombre) or 'holograma'}.json"
    datos = {"nombre": nombre, "exacto": getattr(f, "exacto", False), "pedido": getattr(f, "pedido", None), "mango": getattr(f, "clase_mango", None), "paleta": f.paleta, "escala": round(f.escala_objetivo, 1), "largo_mm": largo_mm(f), "plan": getattr(f, "plan", None),
             "piezas": [{"nombre": p.nombre, "padre": p.padre, "dir": p.dir.round(4).tolist(),
                         "v": p.vertices.round(4).tolist(), "c": p.caras,
                         **({"fv": _empacar(p.fina[0]), "fc": _empacar(p.fina[1])} if p.fina else {})} for p in desde_figura(f)]}
    habia = ruta.exists()
    nueva = ruta.with_suffix(".nuevo")
    nueva.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    if habia:
        ruta.replace(ruta.with_name(ruta.stem + ".anterior.json"))
    nueva.replace(ruta)
    return ruta, habia


def guardados():
    """{nombre: ruta}"""
    lista = {}
    # las exactas se guardan solas: van primero, para que con el mismo nombre gane la que guardaste tú
    for r in sorted(CARPETA.glob("*.json"), key=lambda r: (not r.name.startswith("exacto_"), r.name)) if CARPETA.is_dir() else []:
        if not r.name.endswith(".anterior.json"):
            try:
                lista[json.loads(r.read_text(encoding="utf-8"))["nombre"]] = r
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return lista


def buscar(nombre):
    """Ruta del guardado que más se parece a lo que dijiste, o None."""
    por_clave = {clave(n): r for n, r in guardados().items()}
    cerca = get_close_matches(clave(nombre), por_clave, 1, 0.8)
    return por_clave[cerca[0]] if cerca else None


def cargar(ruta, centro_px):
    d = json.loads(Path(ruta).read_text(encoding="utf-8"))
    piezas = [Pieza(p["nombre"], p["v"], p["c"], p["padre"], p["dir"],
                    (_desempacar(p["fv"], np.float32), _desempacar(p["fc"], np.int32)) if "fv" in p else None) for p in d["piezas"]]
    f = Modelo(d["nombre"], encajar(piezas), centro_px, float(d.get("escala", 95)), d.get("paleta", "azul"), d.get("plan"))
    f.exacto, f.pedido, f.clase_mango = bool(d.get("exacto")), d.get("pedido"), d.get("mango")
    if d.get("largo_mm"):
        v = np.concatenate([p.vertices for p in f.piezas])
        f.mm = d["largo_mm"] / float(np.ptp(v, axis=0).max())
    return f


def _triangulos(v, cara):
    """Corta un polígono (también con entrantes) en triángulos, sin cambiar su sentido."""
    if len(cara) == 3:
        return [cara]
    p = v[cara]
    n = np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0)
    n = n / (np.linalg.norm(n) + 1e-12)
    cruz = lambda a, b, c: float(np.dot(np.cross(v[b] - v[a], v[c] - v[a]), n))
    resto, salida = list(cara), []
    while len(resto) > 3:
        for i in range(len(resto)):
            a, b, c = resto[i - 1], resto[i], resto[(i + 1) % len(resto)]
            if cruz(a, b, c) <= 1e-12:
                continue
            if any(cruz(a, b, q) >= 0 and cruz(b, c, q) >= 0 and cruz(c, a, q) >= 0 for q in resto if q not in (a, b, c)):
                continue
            salida.append([a, b, c])
            resto.pop(i)
            break
        else:                                           # polígono que se cruza solo: abanico y ya
            break
    return salida + [[resto[0], resto[i], resto[i + 1]] for i in range(1, len(resto) - 1)]


def _solidos(p):
    """Mallas cerradas de una pieza. Una pared sin grosor (dibujo abierto) se vuelve una placa por cara."""
    if p.densa or all(len(k) == 2 for _, k in p.aristas):
        return [(p.vertices, p.caras)]
    placas = []
    for c in p.mallas:
        q, n = p.vertices[c.idx], len(c.idx)
        v = np.concatenate([q - c.normal * 0.05, q + c.normal * 0.05])
        caras = [list(range(n)), list(range(n, 2 * n))] + [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
        placas.append((v, coser(v, caras)))
    return placas


def exportar_stl(f, nombre, mm=100.0):
    """STL binario en milímetros, parado sobre la cama. → (ruta, medidas, parte más delgada en mm)"""
    piezas = desde_figura(f)
    partes = []
    for p in piezas:
        if p.fina:
            partes.append(p.fina[0][p.fina[1]])
        else:
            partes += [np.array([v[t] for c in caras for t in _triangulos(v, c)]).reshape(-1, 3, 3) for v, caras in _solidos(p)]
    tri = np.concatenate(partes).astype(np.float64)
    tri = np.stack([tri[..., 0], tri[..., 2], -tri[..., 1]], axis=-1)       # Z hacia arriba, sin voltear las caras
    a, b = tri.min(axis=(0, 1)), tri.max(axis=(0, 1))
    k = mm / float((b - a).max())
    tri = (tri - [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, a[2]]) * k
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    largo = np.linalg.norm(n, axis=1)
    tri, n = tri[largo > 1e-9], (n / np.maximum(largo, 1e-12)[:, None])[largo > 1e-9]
    datos = np.zeros(len(tri), np.dtype([("n", "<3f4"), ("v", "<9f4"), ("x", "<u2")]))
    datos["n"], datos["v"] = n, tri.reshape(-1, 9)
    CARPETA.mkdir(parents=True, exist_ok=True)
    ruta = CARPETA / f"{clave(nombre) or 'holograma'}.stl"
    ruta.write_bytes(b"Eter hologramas, mm".ljust(80, b" ") + struct.pack("<I", len(tri)) + datos.tobytes())
    delgada = min(float(np.ptp(p.vertices, axis=0).min()) for p in piezas) * k
    return ruta, (b - a) * k, delgada
