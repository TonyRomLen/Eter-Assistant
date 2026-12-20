"""
Analizador matemático de páginas web de Éter.

Elige, sin IA, los fragmentos en los que coinciden varias fuentes:

1. Divide cada página en secciones según su jerarquía <h1>..<h6>.
2. Contexto:    coseno entre vectores TF-IDF de las secciones.
3. Estructura:  coseno entre las rutas de títulos + cercanía de nivel.
       sim(a, b) = 0.65 * contexto + 0.35 * estructura
4. Consenso:    promedio, sobre los demás sitios, de la sección más parecida.
       puntaje = peso(hn) * (0.5 * relevancia + 0.5 * consenso)
       (baja si la sección casi no tiene texto o no toca la pregunta)
5. Selección sin repetir (MMR) y, en cada sección, sus frases más centrales.
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urlparse

PESO_CONTEXTO = 0.65
PESO_ESTRUCTURA = 0.35
PENALIZACION_REPETIDO = 0.6
UMBRAL_COINCIDENCIA = 0.25      # similitud mínima para decir "coinciden"
MAX_SECCIONES_POR_PAGINA = 20
MIN_BLOQUE = 40                 # caracteres: menos que esto suele ser menú

STOPWORDS = set("""
a al algo algun alguna algunas alguno algunos ante antes asi aun aunque cada como con contra
cual cuales cuando cuanto de del desde donde dos el ella ellas ellos en entre era eran es esa
esas ese eso esos esta estan estar estas este esto estos fue fueron ha han hasta hay la las le
les lo los mas me mi mientras mis mucho muy nada ni no nos nosotros o os otra otras otro otros
para pero poco por porque pues que quien quienes se sea segun ser si sido sin sobre solo son su
sus tal tambien tan tanto te tiene tienen toda todas todo todos tu tus un una unas uno unos usted
y ya yo busca buscar the of and to in is are for on with that this as by an be from or it was at
""".split())

_RUIDO = re.compile(
    r"cookies?\b|suscrib|newsletter|boletin|inicia(?:r)? sesion|derechos reservados|"
    r"politica de privacidad|aviso legal|comparti(?:r|do) en|articulos? relacionad|"
    r"te puede interesar|subscribe|sign in|all rights reserved"
)


_TITULO_INUTIL = re.compile(
    r"^(?:referencias?|bibliografia|notas?|fuentes?|enlaces externos|vease tambien|"
    r"comentarios?|indice|contenidos?|tabla de contenidos?|references|see also|"
    r"external links|further reading)\b(?: y (?:referencias|notas|enlaces))?$"
)
# Derivados que comparten raíz: forma, formar, formado, formación -> form
_SUFIJOS = ("aciones", "iciones", "acion", "icion", "amiento", "imiento", "mente",
            "arse", "erse", "irse", "ando", "iendo", "ado", "ada", "ido", "ida",
            "ar", "er", "ir", "an", "en")


@dataclass
class Seccion:
    url: str
    nivel: int                      # 1..6
    titulo: str
    ruta: tuple                     # títulos padres, del h1 hacia abajo
    texto: str
    sitio: str = ""
    h1: tuple = ()                  # <h1> de la página (o su <title>)
    contexto: dict = field(default_factory=dict)
    arbol: dict = field(default_factory=dict)
    puntaje: float = 0.0
    coincidencias: int = 1          # sitios que dicen algo parecido


# ============================================================
# 1. HTML -> SECCIONES
# ============================================================
class _LectorHTML(HTMLParser):
    OMITIR = {"script", "style", "nav", "footer", "aside", "form", "noscript",
              "svg", "button", "select", "template", "iframe"}
    BLOQUES = {"p", "li", "td", "th", "dd", "dt", "blockquote", "pre", "div",
               "section", "article", "tr", "ul", "ol", "table", "main"}
    TITULOS = {"h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titulo_pagina = ""
        self.h1 = []
        self.secciones = []         # [nivel, titulo, ruta, [bloques]]
        self._omitir = []
        self._pila = []             # [(nivel, titulo)]
        self._buf, self._buf_titulo = [], []
        self._chars_enlace = 0
        self._en_enlace = self._en_title = False
        self._en_titulo = None

    def handle_starttag(self, tag, attrs):
        if tag in self.OMITIR:
            self._omitir.append(tag)
        elif self._omitir:
            return
        elif tag in self.TITULOS:
            self._cerrar_bloque()
            self._en_titulo, self._buf_titulo = int(tag[1]), []
        elif tag == "title":
            self._en_title = True
        elif tag == "a":
            self._en_enlace = True
        elif tag == "br":
            self._buf.append(" ")
        elif tag in self.BLOQUES and self._en_titulo is None:
            self._cerrar_bloque()

    def handle_endtag(self, tag):
        if tag in self.OMITIR:
            if tag in self._omitir:
                while self._omitir.pop() != tag:
                    pass
        elif self._omitir:
            return
        elif tag in self.TITULOS:
            self._cerrar_titulo()
        elif tag == "title":
            self._en_title = False
        elif tag == "a":
            self._en_enlace = False
        elif tag in self.BLOQUES and self._en_titulo is None:
            self._cerrar_bloque()

    def handle_data(self, data):
        if self._omitir:
            return
        if self._en_title:
            self.titulo_pagina += data
        elif self._en_titulo is not None:
            self._buf_titulo.append(data)
        else:
            self._buf.append(data)
            if self._en_enlace:
                self._chars_enlace += len(data.strip())

    def _cerrar_titulo(self):
        nivel, self._en_titulo = self._en_titulo, None
        titulo = _espacios("".join(self._buf_titulo))
        if nivel is None or not titulo:
            return
        while self._pila and self._pila[-1][0] >= nivel:
            self._pila.pop()
        if nivel == 1:
            self.h1.append(titulo)
        ruta = tuple(t for _, t in self._pila)
        self._pila.append((nivel, titulo))
        self.secciones.append([nivel, titulo, ruta, []])

    def _cerrar_bloque(self):
        texto = _espacios("".join(self._buf))
        enlaces, self._buf, self._chars_enlace = self._chars_enlace, [], 0
        # Bloques cortos o hechos casi solo de enlaces = menús
        if len(texto) < MIN_BLOQUE or enlaces > len(texto) * 0.5:
            return
        if len(texto) < 300 and _RUIDO.search(normalizar(texto)):
            return
        if not self.secciones:      # texto antes del primer <hn>
            self.secciones.append([1, _espacios(self.titulo_pagina), (), []])
        bloques = self.secciones[-1][3]
        if texto not in bloques:
            bloques.append(texto)


def _espacios(texto):
    return re.sub(r"\s+", " ", re.sub(r"\[\d+\]", "", texto)).strip()


def _unir(bloques):
    """Une párrafos y viñetas cerrando con punto los que no lo traen."""
    return " ".join(b if b[-1] in ".!?:;…»”\"" else b + "." for b in bloques)


def extraer_secciones(html: str, url: str) -> list:
    lector = _LectorHTML()
    lector.feed(html)
    lector._cerrar_bloque()
    sitio = re.sub(r"^www\.", "", urlparse(url).netloc.lower())
    # "Agujero negro - Wikipedia" -> "Agujero negro"
    h1 = tuple(lector.h1[:2]) or (re.split(r"\s[-|–—]\s", _espacios(lector.titulo_pagina))[0],)
    return [
        Seccion(url=url, nivel=n, titulo=t, ruta=r, texto=_unir(b), sitio=sitio, h1=h1)
        for n, t, r, b in lector.secciones
        if b and not _RUIDO.search(normalizar(t)) and not _TITULO_INUTIL.match(normalizar(t).strip(" :."))
    ]


# ============================================================
# 2. VECTORES
# ============================================================
def normalizar(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def terminos(texto: str) -> list:
    salida = []
    for p in re.findall(r"[a-z0-9]+(?:[+#]+)?", normalizar(texto)):
        if p in STOPWORDS or (len(p) < 2 and not p.isdigit()):
            continue
        # Plurales: agujeros -> agujero, canciones -> cancion
        if len(p) > 5 and p.endswith("es") and p[-3] in "nrldz":
            p = p[:-2]
        elif len(p) > 3 and p.endswith("s"):
            p = p[:-1]
        salida.append(_raiz(p))
    return salida


def _raiz(p: str) -> str:
    for sufijo in _SUFIJOS:
        if p.endswith(sufijo) and len(p) - len(sufijo) >= 4:
            return p[:-len(sufijo)]
    return p[:-1] if len(p) > 4 and p[-1] in "aeo" else p


def _unitario(v: dict) -> dict:
    norma = math.sqrt(sum(x * x for x in v.values()))
    return {k: x / norma for k, x in v.items()} if norma else {}


def coseno(a: dict, b: dict) -> float:
    """Coseno entre vectores unitarios dispersos."""
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b[k] for k, x in a.items() if k in b)


def _tfidf(conteo, idf) -> dict:
    return _unitario({t: (1 + math.log(n)) * idf.get(t, 0.0) for t, n in conteo.items() if n > 0})


def _vectorizar(secciones, consulta):
    conteos = []
    for s in secciones:
        c = Counter(terminos(s.texto))
        for t in terminos(s.titulo):
            c[t] += 2               # el título pesa más que el cuerpo
        conteos.append(c)

    n = len(secciones)
    df = Counter(t for c in conteos for t in c)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}

    for s, c in zip(secciones, conteos):
        s.contexto = _tfidf(c, idf)
        # Ruta de títulos: el propio pesa 1, el padre 1/2, el abuelo 1/3...
        arbol = Counter()
        for distancia, titulo in enumerate((s.titulo, *reversed(s.ruta)), 1):
            for t in set(terminos(titulo)):
                arbol[t] += 1 / distancia
        s.arbol = _unitario({t: x * idf.get(t, 1.0) for t, x in arbol.items()})
    return _tfidf(Counter(terminos(consulta)), idf), idf


# ============================================================
# 3. SIMILITUD Y PUNTAJE
# ============================================================
def estructura(a: Seccion, b: Seccion) -> float:
    titulos = coseno(a.arbol, b.arbol)
    if not titulos:
        return 0.0                  # compartir solo el nivel <hn> no dice nada
    return 0.7 * titulos + 0.3 * (1 - abs(a.nivel - b.nivel) / 5)


def similitud(a: Seccion, b: Seccion) -> float:
    return PESO_CONTEXTO * coseno(a.contexto, b.contexto) + PESO_ESTRUCTURA * estructura(a, b)


def peso_jerarquia(nivel: int) -> float:
    """h1 = 1.00, h2 = 0.91, h3 = 0.83 ... h6 = 0.67"""
    return 1 / (1 + 0.1 * (nivel - 1))


def _puntuar(secciones, consulta):
    vector_q, idf = _vectorizar(secciones, consulta)
    relevancia = {
        id(s): 0.6 * coseno(vector_q, s.contexto) + 0.4 * coseno(vector_q, s.arbol)
        for s in secciones
    }

    # Solo se comparan las secciones más relevantes de cada página
    por_url = {}
    for s in secciones:
        por_url.setdefault(s.url, []).append(s)
    candidatas = []
    for grupo in por_url.values():
        grupo.sort(key=lambda s: relevancia[id(s)], reverse=True)
        candidatas += grupo[:MAX_SECCIONES_POR_PAGINA]

    otros_sitios = max(1, len({s.sitio for s in candidatas}) - 1)
    consenso = {}
    for s in candidatas:
        mejor = {}
        for o in candidatas:
            if o.sitio != s.sitio:
                mejor[o.sitio] = max(mejor.get(o.sitio, 0.0), similitud(s, o))
        consenso[id(s)] = sum(mejor.values()) / otros_sitios
        s.coincidencias = 1 + sum(v >= UMBRAL_COINCIDENCIA for v in mejor.values())

    max_r = max((relevancia[id(s)] for s in candidatas), default=0) or 1
    max_c = max(consenso.values(), default=0) or 1
    for s in candidatas:
        r, c = relevancia[id(s)] / max_r, consenso[id(s)] / max_c
        s.puntaje = peso_jerarquia(s.nivel) * (0.5 * r + 0.5 * c)
        s.puntaje *= 0.5 + 0.5 * min(1, len(s.texto) / 300)  # título bueno, texto vacío
        if r == 0:
            s.puntaje *= 0.2        # coinciden, pero en algo que no se preguntó
    return candidatas, vector_q, idf


def _elegir(candidatas, maximo):
    """MMR: alto puntaje y poco parecido con lo ya elegido."""
    elegidas, resto = [], list(candidatas)
    minimo = 0.25 * max((s.puntaje for s in resto), default=0)
    # Con varios sitios, ninguno puede acaparar la respuesta
    por_sitio = Counter()
    tope = 2 if len({s.sitio for s in resto}) > 1 else maximo
    while resto and len(elegidas) < maximo:
        def valor(s):
            repetido = max((coseno(s.contexto, e.contexto) for e in elegidas), default=0)
            return s.puntaje * (1 - PENALIZACION_REPETIDO * repetido)
        mejor = max(resto, key=valor)
        if valor(mejor) < minimo:
            break
        resto.remove(mejor)
        elegidas.append(mejor)
        por_sitio[mejor.sitio] += 1
        if por_sitio[mejor.sitio] >= tope:
            resto = [s for s in resto if s.sitio != mejor.sitio]
    return elegidas


# ============================================================
# 4. FRASES CENTRALES
# ============================================================
def _frases_centrales(s: Seccion, vector_q, idf, limite, usadas):
    frases = []
    for f in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡0-9])", s.texto):
        if len(f) < 30:
            continue
        v = _tfidf(Counter(terminos(f)), idf)
        if v and all(coseno(v, u) < 0.8 for u in usadas):
            frases.append((f, v))

    def valor(i):
        _, v = frases[i]
        # Centralidad en la sección + cercanía a la pregunta + ventaja al inicio
        return 0.5 * coseno(v, s.contexto) + 0.4 * coseno(v, vector_q) + 0.1 / (1 + i)

    elegidas, largo = [], 0
    for i in sorted(range(len(frases)), key=valor, reverse=True):
        if largo + len(frases[i][0]) <= limite:
            elegidas.append(i)
            largo += len(frases[i][0]) + 1
    usadas.extend(frases[i][1] for i in elegidas)
    return " ".join(frases[i][0] for i in sorted(elegidas))


# ============================================================
# API PÚBLICA
# ============================================================
def analizar(secciones: list, consulta: str, max_chars: int = 2800, max_secciones: int = 5) -> str:
    """Devuelve los fragmentos con más consenso, o "" si no hay material."""
    secciones = [s for s in secciones if s.texto]
    if not secciones:
        return ""

    candidatas, vector_q, idf = _puntuar(secciones, consulta)
    elegidas = _elegir(candidatas, max_secciones)

    partes, usadas, disponible = [], [], max_chars
    for i, s in enumerate(elegidas):
        titulo = " > ".join((*s.ruta[-1:], s.titulo)) or s.sitio
        cabecera = f"## {titulo[:120]}\n[{s.sitio}; coinciden {s.coincidencias} sitio(s)]\n"
        cupo = disponible // (len(elegidas) - i) - len(cabecera) - 2
        texto = _frases_centrales(s, vector_q, idf, cupo, usadas)
        if texto:
            partes.append(cabecera + texto)
            disponible -= len(partes[-1]) + 2
    return "\n\n".join(partes)
