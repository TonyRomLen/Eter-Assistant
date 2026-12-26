"""
De dónde se agarra una herramienta. Si alguna pieza se llama mango, empuñadura, culata… es esa. En las figuras
exactas las piezas no traen nombre: ahí se busca por la forma, según qué clase de cosa es.

El resultado va en las unidades de la figura: `centro` (donde cierra el puño), `eje` (a lo largo del mango, hacia el
lado del pulgar), `frente` (hacia donde apuntan los nudillos) y `largo` (cuánto mango hay).
"""

import re

import numpy as np

from .modelos import clave, desde_figura

_PIEZAS = ("empunadura", "mango", "culata", "agarre", "grip", "handle", "puno", "asa", "cabo", "asta", "palo", "manija")
_HOJA = r"espada|daga|cuchillo|katana|sable|machete|navaja|florete|punal|excalibur|estoque|cimitarra|bisturi"
_LARGO = (r"hacha|martillo|mazo|marro|pico|pala|llave|desarmador|destornillador|brocha|pincel|cepillo|cuchara|tenedor|sarten|cucharon|espatula|"
          r"raqueta|bate|palo|varita|antorcha|linterna|microfono|escoba|paraguas|cetro|hoz|garrote|macana|mjolnir|stormbreaker|serrucho|"
          r"cincel|lima|rodillo|plumero|sonaja|maza|pinzas?|alicates?|desatornillador|paleta|lupa|matamoscas")
_ASTA = r"lanza|baston|tridente|guadana|alabarda|jabalina|arpon|remo|vara|baculo"
_PISTOLA = r"pistola|revolver|blaster|taladro|desert_eagle|glock|atornillador|secadora|escuadra"
_RIFLE = r"rifle|escopeta|fusil|metralleta|ametralladora|subfusil|ballesta|carabina|ak|ak_47|m4|francotirador"
_ASA = r"taza|jarra|tarro|tetera|cafetera|regadera|pichel"
_ARRIBA = r"maleta|maletin|cubeta|balde|canasta|cesta|bolsa|portafolio|caja_de_herramientas"
_CLASES = (("hoja", _HOJA), ("rifle", _RIFLE), ("pistola", _PISTOLA), ("asta", _ASTA), ("largo", _LARGO), ("asa", _ASA), ("arriba", _ARRIBA))
CLASES = tuple(n for n, _ in _CLASES)


def clase_de(*nombres):
    for n in nombres:
        c = clave(n or "")
        halladas = [(m.start(), clase) for clase, patron in _CLASES for m in [re.search(rf"(?:^|_)(?:{patron})(?:e?s)?(?:_|$)", c)] if m]
        if halladas:
            return min(halladas)[1]
    return None


def muestras(piezas, n=5000):
    """Puntos repartidos parejo por la superficie: donde hay más área, más puntos."""
    t = [p.vertices[np.array([[c[0], c[i], c[i + 1]] for c in p.caras for i in range(1, len(c) - 1)])] for p in piezas if p.caras]
    t = np.concatenate(t)
    area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    azar = np.random.default_rng(0)
    k = np.searchsorted(np.cumsum(area) / area.sum(), azar.random(n)).clip(0, len(t) - 1)
    a, b = azar.random((2, n))
    vuelta = a + b > 1
    a[vuelta], b[vuelta] = 1 - a[vuelta], 1 - b[vuelta]
    t = t[k]
    return t[:, 0] + a[:, None] * (t[:, 1] - t[:, 0]) + b[:, None] * (t[:, 2] - t[:, 0])


def _ejes(p):
    """Ejes principales, del más largo al más corto."""
    w, v = np.linalg.eigh(np.cov((p - p.mean(axis=0)).T))
    return v[:, ::-1].T


def _unir(x):
    return x / (float(np.linalg.norm(x)) + 1e-9)


def _hacer(centro, eje, frente, largo):
    eje = _unir(np.asarray(eje, float))
    frente = np.asarray(frente, float) - eje * float(np.dot(frente, eje))
    if np.linalg.norm(frente) < 1e-3:
        otro = np.eye(3)[int(np.abs(eje).argmin())]
        frente = otro - eje * float(otro @ eje)
    return {"centro": np.asarray(centro, np.float32), "eje": eje.astype(np.float32), "frente": _unir(frente).astype(np.float32), "largo": float(largo)}


def _rebanadas(p, eje, n=24):
    """A lo largo de `eje`: (posiciones, ancho mayor, ancho menor) de cada rebanada, y los tres ejes usados."""
    s = p @ eje
    a, b = float(s.min()), float(s.max())
    libre = p - s[:, None] * eje
    _, _, ejes = np.linalg.svd(libre - libre.mean(axis=0), full_matrices=False)
    u, w = ejes[0], ejes[1]
    k = np.clip(((s - a) / (b - a + 1e-9) * n).astype(int), 0, n - 1)
    largo = lambda x: float(np.percentile(x, 97) - np.percentile(x, 3)) if len(x) > 4 else np.nan
    mayor = np.array([largo(p[k == i] @ u) for i in range(n)])
    menor = np.array([largo(p[k == i] @ w) for i in range(n)])
    lleno = lambda x: np.interp(np.arange(n), np.flatnonzero(~np.isnan(x)), x[~np.isnan(x)])
    return a, b, lleno(mayor), lleno(menor), u, w


def _por_forma(p, clase):
    if clase in ("hoja", "largo", "asta"):
        eje = _ejes(p)[0]
        if eje[1] > 0:                                  # hacia arriba
            eje = -eje
        a, b, mayor, menor, u, _ = _rebanadas(p, eje)
        n, L = len(mayor), b - a
        s = p @ eje
        medio = lambda x, r: p[np.abs(s - x) < r].mean(axis=0)
        if clase == "asta":
            x, largo = a + 0.42 * L, 0.3 * L
        elif clase == "hoja":
            i = int(mayor.argmax())
            en = (i + 0.5) / n
            if mayor[i] > 1.3 * float(np.median(mayor)) and (0.06 < en < 0.45 or 0.55 < en < 0.94):     # la guarda: el mango es el lado corto
                if en > 0.5:
                    eje, en, s = -eje, 1 - en, -s
                    a, b = -b, -a
                x, largo = a + en * L / 2, en * L
            else:                                       # sin guarda: el mango es más grueso que la hoja; en la duda, abajo
                abajo, arriba = float(np.median(menor[:n // 4])), float(np.median(menor[-n // 4:]))
                if arriba > 1.25 * abajo:
                    eje, s = -eje, -s
                    a, b = -b, -a
                x, largo = a + 0.14 * L, 0.24 * L
        else:                                           # martillo, hacha, sartén: la cabeza es lo ancho y se toma del otro extremo
            if mayor[:n // 3].mean() > 1.1 * mayor[-n // 3:].mean():
                eje, s = -eje, -s
                a, b = -b, -a
            x, largo = a + 0.2 * L, 0.4 * L
        eje_ = eje
        centro = medio(x, 0.06 * L) if (np.abs(s - x) < 0.06 * L).sum() > 3 else p.mean(axis=0) + eje_ * (x - float(p.mean(axis=0) @ eje_))
        punta = p[s > b - 0.4 * L]                      # el filo o la cara del martillo, al frente
        recto = centro + np.outer(punta @ eje_ - float(centro @ eje_), eje_)
        vara = p[(s > a + 0.05 * L) & (s < a + 0.4 * L)]        # el eje sale un poco chueco: la vara dice por dónde va
        if clase == "largo" and len(vara) > 20:
            v = _ejes(vara)[0]
            v = v * (1 if v @ eje_ > 0 else -1)
            if v @ eje_ > 0.8:
                eje_, recto = v, centro + np.outer((punta - centro) @ v, v)
        salida = (punta - recto) @ u
        frente = u * (1 if salida.max() >= -salida.min() else -1)
        return _hacer(centro, eje_, frente, largo)
    if clase in ("pistola", "rifle"):
        x = 0 if np.ptp(p[:, 0]) >= np.ptp(p[:, 2]) else 2
        h, y, n = p[:, x], p[:, 1], 28
        a, L = float(h.min()), float(np.ptp(h))
        k = np.clip(((h - a) / L * n).astype(int), 0, n - 1)
        baja = np.array([np.percentile(y[k == i], 97) if (k == i).sum() > 4 else np.nan for i in range(n)])
        sube = np.array([np.percentile(y[k == i], 3) if (k == i).sum() > 4 else np.nan for i in range(n)])
        llenas = ~np.isnan(baja)
        baja, sube = (np.interp(np.arange(n), np.flatnonzero(llenas), q[llenas]) for q in (baja, sube))
        alto = baja - sube
        q = max(2, n // 5)
        atras = 0 if alto[:q].mean() > alto[-q:].mean() else n - 1         # el cañón es delgado; la culata, no
        vientre = float(np.percentile(baja, 35))
        corte = vientre + 0.35 * (float(baja.max()) - vientre)
        tramos, i = [], 0
        while i < n:
            if baja[i] > corte:
                j = i
                while j + 1 < n and baja[j + 1] > corte:
                    j += 1
                tramos.append((i, j))
                i = j
            i += 1
        if not tramos:
            return None
        if clase == "rifle":                            # la culata llega hasta la orilla de atrás; lo que se empuña va después de ella
            dentro = [t for t in tramos if atras not in t] or tramos
            i, j = min(dentro, key=lambda t: abs((t[0] + t[1]) / 2 - atras))
        else:
            i, j = max(tramos, key=lambda t: float(baja[t[0]:t[1] + 1].max()) - 0.02 * abs((t[0] + t[1]) / 2 - atras) * L / n)
        fondo = float(baja[i:j + 1].max())
        m = (k >= i) & (k <= j) & (y > vientre + 0.1 * (fondo - vientre))
        g = p[m]
        arriba, abajo = g[g[:, 1] < np.percentile(g[:, 1], 35)].mean(axis=0), g[g[:, 1] > np.percentile(g[:, 1], 65)].mean(axis=0)
        frente = np.zeros(3)
        frente[x] = 1.0 if atras == 0 else -1.0
        eje = arriba - abajo
        if abs(eje[1]) < 0.5 * np.linalg.norm(eje):
            eje = np.array([0, -1.0, 0])
        return _hacer((arriba + abajo) / 2, eje, frente, fondo - vientre)
    if clase == "asa":
        lados = []
        for x in (0, 2):
            q, otro = p[:, x], p[:, 2 - x]
            a, b = float(q.min()), float(q.max())
            for lado, orilla in enumerate((q < a + 0.1 * (b - a), q > b - 0.1 * (b - a))):
                lados.append((float(np.ptp(otro[orilla])) / float(np.ptp(otro)), x, lado, a, b))
        _, x, lado, a, b = min(lados)                   # la orilla más delgada: ahí está el asa
        cerca = p[p[:, x] < a + 0.1 * (b - a)] if lado == 0 else p[p[:, x] > b - 0.1 * (b - a)]
        frente = np.zeros(3)
        frente[x] = 1.0 if lado == 0 else -1.0
        return _hacer(cerca.mean(axis=0), (0, -1, 0), frente, float(np.ptp(cerca[:, 1])) + 1e-3)
    x = 0 if np.ptp(p[:, 0]) >= np.ptp(p[:, 2]) else 2  # maleta, cubeta: el asa va arriba, acostada
    a, L = float(p[:, 1].min()), float(np.ptp(p[:, 1]))
    asa = p[p[:, 1] < a + 0.06 * L]
    return _hacer(asa.mean(axis=0), np.eye(3)[x], (0, 1, 0), float(np.ptp(asa[:, x])))


def _por_nombre(piezas, clase):
    """La pieza que se llama mango. Si va por pares o repetida, la primera."""
    for n in _PIEZAS:
        p = next((p for p in piezas if re.search(rf"(?:^|_){n}s?(?:_|$)", clave(p.nombre))), None)
        if p is not None:
            break
    else:
        return None
    resto = [q for q in piezas if q is not p]
    if not resto:
        return None
    puntos, otros = muestras([p], 1500), muestras(resto, 3000)
    a, b = p.vertices.min(axis=0), p.vertices.max(axis=0)
    centro, lejos = (a + b) / 2, otros.mean(axis=0)
    if clase in ("pistola", "rifle"):
        eje = np.array([0, -1.0, 0])
    elif n == "asa" or clase in ("asa", "arriba"):
        eje = np.eye(3)[0 if np.ptp(puntos[:, 0]) >= np.ptp(puntos[:, 2]) else 2] if clase == "arriba" else np.array([0, -1.0, 0])
        return _hacer(centro, eje, (0, 1, 0) if clase == "arriba" else lejos - centro, float(np.ptp(puntos @ eje)))
    else:
        eje = _ejes(puntos)[0]
        lados = np.sort(b - a)
        if lados[2] < 1.25 * lados[1]:                  # tan ancho como largo: su eje es hacia donde está lo demás
            eje = lejos - centro
        eje = eje * (1 if float((lejos - centro) @ eje) >= 0 else -1)
    s = puntos @ eje
    largo = float(np.ptp(s))
    total = float(np.ptp(np.concatenate([s, otros @ eje])))
    frente = lejos - centro if clase in ("pistola", "rifle") else _ejes(otros)[1]
    if clase not in ("pistola", "rifle"):               # hacia donde más sobresale la cabeza: el filo
        d = (otros - centro) @ frente
        frente = frente * (1 if d.max() >= -d.min() else -1)
    if largo > 0.45 * total and clase not in ("pistola", "rifle"):         # mango largo: no se toma de en medio
        corre = (0.42 if clase == "asta" else 0.2) * largo
        centro = centro + _unir(eje) * (corre - largo / 2)
        largo *= 0.4
    return _hacer(centro, eje, frente, largo)


def mango(f):
    """Dónde se agarra esta figura, o None si no es de las que tienen mango."""
    piezas = desde_figura(f)
    marca = getattr(f, "version", 0), tuple(id(p) for p in piezas)
    if getattr(f, "_mango", (None,))[0] == marca:
        return f._mango[1]
    clase = clase_de(f.nombre, getattr(f, "pedido", None)) or getattr(f, "clase_mango", None)
    g = None
    if not getattr(f, "sin_mango", False):
        g = _por_nombre(piezas, clase)
        if g is None and clase in CLASES:
            g = _por_forma(muestras(piezas), clase)
    f._mango = marca, g
    return g
