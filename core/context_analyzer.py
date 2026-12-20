"""
Analizador de contexto de Éter: da continuidad a las búsquedas, sin IA.

1. TEMA:      palabras que más se repiten en los <h1> de las páginas leídas.
              Cada página vota una vez por palabra.
2. SUBTEMAS:  palabras repetidas en los <h2>..<h6> (Motor, Historia, Costo...).
3. Pregunta nueva -> ¿sigue el tema? Lo sigue si se apoya en él ("¿y cuánto
   cuesta?", "quién lo inventó", "su velocidad") y no trae un sujeto nuevo.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

from core.text_analyzer import STOPWORDS, normalizar, terminos

MAX_PALABRAS_TEMA = 4
MAX_RESPUESTA = 900                 # caracteres de la última respuesta que se recuerdan

_PALABRA = re.compile(r"[^\W_]+(?:[-.][^\W_]+)*[+#]*")
_VACIAS = STOPWORDS | set("""
cuanta cuantos cuantas hay mas menos the what how why when where who which vs ser hacer
dime cuentame explica explicame hablame detalle detalles info informacion ejemplo ejemplos algo
""".split())

# Palabras que preguntan algo DE un tema, pero no son un tema por sí solas
_ATRIBUTOS = set(terminos("""
precio costo valor peso tamaño medida altura largo ancho velocidad alcance autonomia potencia
motor material color forma estructura parte componente tipo clase version modelo caracteristica
especificacion funcion funcionamiento uso aplicacion ventaja desventaja beneficio riesgo problema
limite diferencia historia origen creador inventor autor fundador dueño fabricante fecha año edad
lugar ubicacion pais nombre significado causa consecuencia efecto solucion alternativa futuro
actualidad cantidad resumen importancia pros contras dato
cuesta vale mide pesa dura sirve funciona creo invento fabrica fabrico nacio murio
hizo lleva alcanza consume gasta pertenece llama usa utiliza paso ocurrio empezo termino salio gano existe significa compone
"""))

_MARCADOR = re.compile(r"^(?:y|e|pero|entonces|tambien|ademas|aparte|ok y|oye y)\b[\s,]*")
_TIEMPO = r"(?:ano|mes|semana|dia|noche|tarde|vez|momento|fin|siglo|verano|invierno)"
_ANAFORA = re.compile(
    rf"\b(?:sus?|es[ae]s?|esos?|este|esto|estos|estas|aquel(?:la|los|las)?|ellos?|ellas?|dich[oa]s?)\b(?! {_TIEMPO})"
    rf"|(?<!donde )(?<!como )(?<!cuando )\besta\b(?! {_TIEMPO})"
    r"|\b(?:el|la|los|las) mism[oa]s?\b")
_CLITICO = re.compile(
    r"\b(?:quien|quienes|como|cuando|donde|cuanto|por que|para que) (?:se )?(?P<a>lo|le|les) \w+"
    r"|\b(?:quien|quienes|cuando) (?P<b>la|los|las) \w+$")
_INTERROGA = re.compile(
    r"^(?:(?:a|de|en|por|para|con|desde|hasta) )?"
    r"(?:que|quien(?:es)?|como|cuando|cuant[oa]s?|donde|cual(?:es)?)\b")
_DEFINE = re.compile(r"^(?:que|quien(?:es)?) (?:es|son|fue|fueron|era|eran)\b")
_DETERMINANTE = {"el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al"}


@dataclass
class _Token:
    clave: str
    palabra: str
    inicio: int
    fin: int


@dataclass
class Resolucion:
    consulta: str                   # lo que se busca en la web
    seguimiento: bool               # True = continúa el tema actual


def _tokens(texto: str) -> list:
    salida = []
    for m in _PALABRA.finditer(texto):
        palabra, n = m.group(0), normalizar(m.group(0))
        if n in _VACIAS or (len(n) < 2 and not n.isdigit()):
            continue
        if any(c.isdigit() for c in n):
            clave = re.sub(r"[-.]", "", n)          # F-22 = F22
        else:
            partes = terminos(n)
            if not partes:
                continue
            clave = "-".join(partes)
        salida.append(_Token(clave, palabra, m.start(), m.end()))
    return salida


class AnalizadorContexto:
    def __init__(self):
        self.olvidar()

    def olvidar(self):
        self.tema = ""              # "Lockheed Martin F-22 Raptor"
        self.claves = []            # de más a menos importante
        self.subtemas = set()
        self.consulta = ""          # última consulta ya resuelta
        self.pregunta = ""
        self.respuesta = ""

    # ============================================================
    # 1. APRENDER EL TEMA DE LAS PÁGINAS LEÍDAS
    # ============================================================
    def registrar(self, consulta: str, paginas: list, seguimiento: bool = False):
        """paginas: [(sitio, [h1, ...], [h2..h6, ...])]"""
        self.consulta = consulta
        subtemas = self._repetidas([(s, sub) for s, _, sub in paginas], 2)[0]
        if seguimiento and self.claves:
            self.subtemas |= set(subtemas)
            return
        self.subtemas = set(subtemas)

        de_consulta = [t.clave for t in _tokens(consulta) if t.clave not in _ATRIBUTOS]
        minimo = max(2, math.ceil(0.3 * len(paginas)))
        votos, palabras, posicion = self._repetidas(
            [(s, h1) for s, h1, _ in paginas], 1, protegidas=set(de_consulta))
        elegidas = [k for k, n in votos.items() if n >= minimo or k in de_consulta]
        # Lo que preguntó el usuario manda; después, los más repetidos
        elegidas.sort(key=lambda k: (k not in de_consulta, -votos[k], posicion[k]))
        self.claves = elegidas[:MAX_PALABRAS_TEMA]

        if self.claves:
            # En el orden en que las escribe el <h1> que contiene más de ellas
            titulos = [[t.clave for t in _tokens(h)] for _, h1, _ in paginas for h in h1]
            guia = max(titulos, key=lambda h: len(set(h) & set(self.claves)))
            orden = sorted(self.claves, key=lambda k: guia.index(k) if k in guia else 99 + posicion[k])
            self.tema = " ".join(palabras[k].most_common(1)[0][0] for k in orden)
        else:                       # ningún <h1> ayudó: usar la propia consulta
            propios = [t for t in _tokens(consulta) if t.clave in de_consulta][:3]
            self.claves = [t.clave for t in propios]
            self.tema = " ".join(t.palabra for t in propios)

    @staticmethod
    def _repetidas(paginas, minimo, protegidas=frozenset()):
        """(páginas que contienen cada palabra, cómo se escribe, posición media)"""
        votos, palabras, lugares = Counter(), {}, {}
        for sitio, titulos in paginas:
            dominio = re.sub(r"[^a-z0-9]", "", normalizar(sitio))
            vistas = set()
            for titulo in titulos:
                for i, t in enumerate(_tokens(titulo)):
                    # El nombre del propio sitio no es el tema
                    if t.clave in vistas or (
                        len(t.clave) > 3 and t.clave in dominio and t.clave not in protegidas
                    ):
                        continue
                    vistas.add(t.clave)
                    votos[t.clave] += 1
                    palabras.setdefault(t.clave, Counter())[t.palabra] += 1
                    lugares.setdefault(t.clave, []).append(i)
        votos = Counter({k: n for k, n in votos.items() if n >= minimo})
        return votos, palabras, {k: sum(v) / len(v) for k, v in lugares.items()}

    def recordar_respuesta(self, pregunta: str, respuesta: str):
        self.pregunta, self.respuesta = pregunta, respuesta[:MAX_RESPUESTA]

    # ============================================================
    # 2. ¿LA PREGUNTA NUEVA SIGUE EL TEMA?
    # ============================================================
    def resolver(self, texto: str) -> Resolucion:
        texto = texto.strip(" ¿?¡!.,")
        if not self.claves:
            return Resolucion(texto, False)

        norm = normalizar(texto)
        marcador = _MARCADOR.match(norm) if len(norm) == len(texto) else None
        if marcador:
            texto, norm = texto[marcador.end():], norm[marcador.end():]
        tokens = _tokens(texto)

        # Ya menciona el tema: se busca tal cual
        # "un motor" es un sujeto nuevo; "el motor", el del tema
        nuevos = [t for t in tokens if t.clave not in self.claves
                  and (t.clave not in _ATRIBUTOS | self.subtemas
                       or norm[:t.inicio].split()[-1:] in (["un"], ["una"]))]
        if any(t.clave in self.claves for t in tokens):
            return Resolucion(texto, not nuevos or any(t.clave == self.claves[0] for t in tokens))

        pregunta = bool(_INTERROGA.match(norm))
        nombres = [t for t in nuevos if self._es_nombre(t, texto)]
        sujetos = nombres or [t for t in nuevos if self._tiene_determinante(t, norm)]

        if not nombres and (_ANAFORA.search(norm) or _CLITICO.search(norm)):
            return self._seguir(self._sin_pronombres(texto))
        if marcador:
            if pregunta and not sujetos:
                return self._seguir(texto)
            if not pregunta and nuevos and len(tokens) <= 4:
                return self._cambiar_sujeto(texto)      # "¿y el F-35?"
            return self._seguir(texto) if not nuevos else Resolucion(texto, False)
        if not nuevos and not (_DEFINE.match(norm) and any(t.clave in self.subtemas for t in tokens)):
            return self._seguir(texto)                  # "cuánto cuesta", "ventajas", "más detalles"
        # "cómo despega": una sola palabra y sin sujeto. "cómo cocinar" sí es otro tema
        if pregunta and not sujetos and len(tokens) == 1 and not _DEFINE.match(norm) \
                and not re.search(r"(?:ar|er|ir)(?:l[oae]s?|me|se)?$", normalizar(tokens[0].palabra)):
            return self._seguir(texto)
        return Resolucion(texto, False)

    def _seguir(self, texto):
        return Resolucion(re.sub(r"\s+", " ", f"{texto} {self.tema}").strip(), True)

    def _cambiar_sujeto(self, texto):
        """'cuánto cuesta el F-22' + '¿y el F-35?' -> 'cuánto cuesta el F-35'"""
        sujeto = re.sub(r"^(?:(?:con|de|del|para|sobre|el|la|los|las|un|una) )+", "", texto, flags=re.I)
        viejos = [t for t in _tokens(self.consulta) if t.clave in self.claves]
        if not viejos:
            return Resolucion(sujeto, False)
        marco = self.consulta
        for t in reversed(viejos):
            marco = marco[:t.inicio] + ("\x00" if t is viejos[0] else "") + marco[t.fin:]
        return Resolucion(re.sub(r"\s+", " ", marco.replace("\x00", sujeto)).strip(), False)

    @staticmethod
    def _es_nombre(t, texto):
        return any(c.isdigit() for c in t.palabra) or (t.inicio > 0 and t.palabra[0].isupper())

    @staticmethod
    def _tiene_determinante(t, norm):
        antes = norm[:t.inicio].split()
        return bool(antes) and antes[-1] in _DETERMINANTE

    @staticmethod
    def _sin_pronombres(texto):
        norm = normalizar(texto)
        if len(norm) != len(texto):
            return texto
        tramos = [m.span() for m in _ANAFORA.finditer(norm)]
        m = _CLITICO.search(norm)
        if m:
            tramos.append(m.span("a" if m.group("a") else "b"))
        for a, b in sorted(tramos, reverse=True):
            texto = texto[:a] + texto[b:]
        return re.sub(r"\s+", " ", re.sub(r"\b(?:de|a|con|en|por|para|sobre)\s*$", "", texto.strip())).strip()

    # ============================================================
    # 3. MEMORIA PARA EL MODELO
    # ============================================================
    def para_modelo(self) -> str:
        if not self.tema:
            return ""
        texto = f"\nTEMA DEL QUE VIENEN HABLANDO: {self.tema}\n"
        if self.respuesta:
            texto += f"Antes preguntó: {self.pregunta}\nY le respondiste: {self.respuesta}\n"
        return texto
