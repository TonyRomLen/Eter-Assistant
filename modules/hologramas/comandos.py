"""
Lo que dices (o escribes) → orden para los hologramas. Con la cámara cerrada solo se
atiende si nombras los hologramas; abierta, basta «crea un cubo rojo» o «más grande».
"""

import re

from core.intent_router import es_encargo, limpiar, normalizar
from .fichas import ficha_de
from .luz import PALETAS

_FIGURAS = (
    ("cubo", r"cubos?|cuadrados?|cajas?"), ("piramide", r"piramides?"), ("cilindro", r"cilindros?|tubos?"),
    ("hexagono", r"(?:prismas? )?hexagon(?:os?|al(?:es)?)"), ("pentagono", r"(?:prismas? )?pentagon(?:os?|al(?:es)?)"),
    ("prisma", r"prismas?(?: triangular(?:es)?)?|triangulos?"), ("octaedro", r"octaedros?|diamantes?|rombos?"),
    ("icosaedro", r"icosaedros?"), ("esfera", r"esferas?|bolas?|planetas?|globos?"), ("cono", r"conos?"),
    ("anillo", r"anillos?|donas?|toros?|toroides?"),
)
_COLORES = {"azul": r"azul(?:es)?|cian", "dorado": r"dorad[oa]s?|amarill[oa]s?|naranjas?|oro", "rojo": r"roj[oa]s?",
            "verde": r"verdes?", "morado": r"morad[oa]s?|violetas?|rosas?", "blanco": r"blanc[oa]s?"}
_NUMEROS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6}
_CREAR = (r"(?:crea|crear|creame|pon|ponme|poner|haz|hazme|muestra|muestrame|genera|generame|aparece|dibuja|dibujame|"
          r"invoca|saca|dame|quiero|agrega|anade|proyecta|proyectame|trae|traeme)")
_QUITAR = r"(?:quita|quitame|borra|borrame|elimina|desaparece|limpia|cierra|saca)"
_HOLO = r"(?:hologramas?|holograficos?|holograficas?)"
_DISENAR = (r"(?:crea|crear|creame|haz|hazme|hacer|hacerme|dibuja|dibujame|disena|disename|construye|construyeme|inventa|inventame|"
            r"inventate|arma|armame|modela|modelame|genera|generame|invoca|proyecta|proyectame|imagina)")
_TRAER = r"(?:trae|traeme|carga|cargame|abre|abreme|muestra|muestrame|saca|pon|ponme|recupera|dame|invoca|proyecta)"
_ALGO = r"(?:holograma|figura|diseno|dibujo|modelo|objeto)"
# Con la cámara abierta sigues pidiendo otras cosas: nada de esto es una figura
_NO_FIGURA = (r"\b(?:html|pdf|txt|pagina|paginas|sitio|web|archivos?|carpetas?|codigo|scripts?|programas?|juegos?|app|apps|aplicacion|"
              r"tablas?|listas?|textos?|notas?|resumen|resumenes|cuentos?|poemas?|chistes?|cartas?|correos?|mensajes?|tareas?|recordatorios?|"
              r"alarmas?|capturas?|fotos?|videos?|cancion|canciones|playlist|informes?|ensayos?|recetas?|planes|plan|ejercicios?|preguntas?|favor|"
              r"clic|clics|click|zoom|busquedas?|barra|copia|respaldo|clase|funcion|api|excel|word|presentacion|dibujos?|prueba|pausa|rato|"
              r"analisis|sintesis|comparacion|traduccion|investigacion|descripcion|explicacion|lugar|espacio|esfuerzo|cuenta|calculo)\b")

assert set(_COLORES) == set(PALETAS)


def _figura(t):
    return next((n for n, p in _FIGURAS if re.search(rf"\b(?:{p})\b", t)), None)


def _color(t):
    return next((n for n, p in _COLORES.items() if re.search(rf"\b(?:{p})\b", t)), None)


def _con_acentos(original, t):
    """Las últimas palabras como las dijiste: «avion» → «avión»."""
    palabras = re.sub(r"[^\w\s]", " ", original).split()
    n = len(t.split())
    return " ".join(palabras[-n:]).lower() if n and normalizar(" ".join(palabras[-n:])) == t else t


def nombre_corto(que):
    """«una espada roja grande» → «espada»: así se llama la figura."""
    sobra = "|".join([*_COLORES.values(), r"un[oa]?s?|el|la|los|las|mi|mis", r"grandes?|chic[oa]s?|pequen[oa]s?|enormes?|mini|gran"])
    quedan = [p for p in que.lower().split() if not re.fullmatch(sobra, normalizar(p))]
    return re.sub(r"(?: (?:de|con|color|en))+$", "", " ".join(quedan))[:40] or que[:40]


def _mm(t):
    """«de 12 cm», «a 80 milímetros» → milímetros."""
    m = re.search(r"\b(\d+(?:[.,]\d+)?) ?(mm|milimetros?|cm|centimetros?)\b", t)
    return None if not m else min(1000.0, max(5.0, float(m[1].replace(",", ".")) * (10 if m[2][0] == "c" else 1)))


_PANELES = {"reloj": r"reloj|hora(?: actual)?|fecha", "sistema": r"sistema|rendimiento|cpu|ram|procesador|memoria|pc|compu(?:tadora)?|bateria",
            "musica": r"musica|cancion|reproductor|spotify|youtube", "respuesta": r"respuestas?|eter|chat|texto|lo que (?:dices|contestas)"}
_MOSTRAR = r"(?:pon|ponme|abre|abreme|muestra|muestrame|saca|activa|enciende|crea|quiero|agrega|proyecta|trae|dame)"
_FUERA = r"(?:quita|quitame|cierra|cierrame|apaga|borra|elimina|desactiva|esconde|oculta)"
_MUNDOS = {"luna": r"luna|lunar", "marte": r"marte|marciana", "jupiter": r"jupiter", "cero": r"cero|espacio|ingravidez",
           "reves": r"(?:al|del) reves|invertida|para arriba|hacia arriba", "tierra": r"tierra|normal|terrestre"}
_EJE = {"alto": r"alt[oa]|altura|largo hacia arriba", "ancho": r"anch[oa]|anchura", "fondo": r"fondo|profund[oa]|profundidad"}


def _paneles(t):
    """Paneles flotantes. «Pon música» no es un panel; «pon el panel de música», sí."""
    m = re.fullmatch(rf"({_MOSTRAR}|{_FUERA}) (?:(?:el|la|los|las|un|una|mi|tu|tus|todos los) )?(.+?)(?: (?:aqui|flotando|flotante|en (?:la )?pantalla|al lado|a mi lado))?", t)
    if not m:
        return None
    ver, que = not re.fullmatch(_FUERA, m[1]), m[2]
    if re.fullmatch(r"panel(?:es)?(?: flotantes?)?", que):
        return {"orden": "panel", "que": None, "ver": ver}
    p = re.fullmatch(r"panel(?:es)? (?:(?:de|del|con|para) )?(?:(?:la|el|las|los|mi|tus?|lo) )?(.+)", que)
    for nombre, patron in _PANELES.items():
        if p and re.fullmatch(patron, p[1]):
            return {"orden": "panel", "que": nombre, "ver": ver}
    if re.fullmatch(r"reloj|hora|respuestas", que) or (que in ("cpu", "ram", "rendimiento") and ver):
        return {"orden": "panel", "que": "reloj" if que in ("reloj", "hora") else "respuesta" if que == "respuestas" else "sistema", "ver": ver}
    return None


def _fisica(t):
    if re.fullmatch(rf"(?:{_FUERA}|deten|para|sin|desactiva) (?:la )?(?:fisica|gravedad)", t):
        return {"orden": "fisica", "mundo": None}
    m = re.fullmatch(rf"(?:(?:{_MOSTRAR}|cambia|haz|que haya|con|simula|usa)(?: (?:a|la|una))* )?(?:gravedad|fisica)(?: (.+))?", t)
    if not m:
        return None
    if not m[1]:
        return {"orden": "fisica", "mundo": "tierra"}
    resto = re.sub(r"^(?:(?:de|del|en|como|a|la|el|modo|al (?=normal)) ?)+(?=\w)", "", m[1])
    for mundo, patron in _MUNDOS.items():
        if re.fullmatch(patron, m[1]) or re.fullmatch(patron, resto):
            return {"orden": "fisica", "mundo": mundo}
    return None


def _medidas(t):
    if re.fullmatch(rf"(?:{_FUERA}) (?:las |los )?(?:medidas|cotas|angulos|dimensiones)", t):
        return {"orden": "medidas", "ver": False}
    if re.fullmatch(rf"(?:{_MOSTRAR}|dime) (?:(?:me|las|sus|los) )*(?:medidas|cotas|angulos|dimensiones|proporciones|volumen de la figura)(?: (?:de|del) .+)?|medidas|mide(?:l[oa])?|cuanto mide", t):
        return {"orden": "medidas", "ver": True}
    unidad = r"(\d+(?:[.,]\d+)?) ?(mm|milimetros?|cm|centimetros?|metros?|m)"
    m = re.fullmatch(rf"(?:que mida|hazl[oa] (?:de|medir)|ponl[oa] (?:de|a|en)|debe medir) {unidad}(?: de (.+))?", t)
    if m:
        eje = next((e for e, p in _EJE.items() if m[3] and re.fullmatch(p, m[3])), None)
        if not m[3] or eje or m[3] == "largo":
            mm = float(m[1].replace(",", ".")) * (1000 if m[2] in ("m", "metro", "metros") else 10 if m[2][0] == "c" else 1)
            return {"orden": "tamano", "mm": min(5000.0, max(1.0, mm)), "eje": eje}
    veces = {"doble": 2.0, "triple": 3.0, "mitad": 0.5}
    m = re.fullmatch(r"(?:estira(?:l[oa])?|hazl[oa]|ponl[oa]|que sea)(?: (?:al?|el|la))? (doble|triple|mitad) de (.+)", t)
    if m:
        eje = next((e for e, p in _EJE.items() if re.fullmatch(p, m[2])), None)
        return {"orden": "estirar", "eje": eje, "factor": veces[m[1]]} if eje else None
    m = re.fullmatch(r"(?:hazl[oa]|ponl[oa]|que sea|estira(?:l[oa])?)(?: un poco)? (mas|menos) (.+)", t)
    if m:
        eje = next((e for e, p in _EJE.items() if re.fullmatch(p, m[2])), None)
        return {"orden": "estirar", "eje": eje, "factor": 1.3 if m[1] == "mas" else 0.75} if eje else None
    return None


_EXACTO = (r"(?:(?:de|en) (?:una )?(?:manera|forma|modo) (?:mas )?(?:exact[ao]|precis[ao]|realista|detallad[ao])|en modo (?:exacto|realista|detallado)|"
           r"(?:mas |bien |muy )?(?:exact[ao]|realista|detallad[ao])|exactamente(?: igual)?|con (?:todo(?: el)? |mucho |mas )?(?:detalle|precision|exactitud|realismo))")


def _exacto(t, original, abierto, holo):
    """«Arma una pistola de manera exacta»: la hace el modelo 3D, no Qwen. Vale también con la cámara cerrada."""
    if abierto and re.fullmatch(rf"(?:(?:haz|arma|crea|vuelve a hacer|rehaz)l[oa]|ahora|otra vez|de nuevo|mejor)(?: (?:pero|ahora|otra vez))* {_EXACTO}", t):
        return {"orden": "inventar", "que": None, "color": None, "exacto": True, "nuevo": bool(re.search(r"\b(?:rehaz|vuelve|otra vez|de nuevo)", t))}
    nuevo = re.search(r" (?:otra vez|de nuevo|desde cero)$|^(?:me )?(?:puedes )?vuelve a ", t)    # aunque ya haya una guardada
    m = re.fullmatch(rf"(?:me )?(?:puedes )?(?:vuelve a )?((?:{_DISENAR}|armar|armarme|hacer|hacerme|crear|esculpir|esculpe|esculpeme)) (?:{_EXACTO} )?((?:un|una|unos|unas|el|la|mi|otro|otra) .{{2,80}}?)(?: {_EXACTO})?(?: (?:otra vez|de nuevo|desde cero))?", t)
    if not m or not re.search(rf"\b{_EXACTO}(?:$| (?:otra vez|de nuevo|desde cero)$| (?:un|una|unos|unas|el|la|mi|otro|otra)\b)", t) or re.search(_NO_FIGURA, t) or len(t.split()) > 18:
        return None
    if not (abierto or holo or re.match(r"arma|esculp|modela", m[1])):
        return None                                             # cerrada, «haz una lista exacta» no es de hologramas
    palabras, n = re.sub(r"[^\w\s]", " ", original).split(), len(t[m.start(2):].split())
    que = " ".join(palabras[-n:][:len(m[2].split())])           # como lo dijiste, con sus acentos y mayúsculas
    que = que if normalizar(que) == m[2] else m[2]
    if re.match(r"otr[oa] ", m[2]):
        nuevo, que = True, ("un " if m[2].startswith("otro") else "una ") + que.split(" ", 1)[1]
    return {"orden": "inventar", "que": re.sub(rf"(?i)\s*\b{_HOLO}(?: de)?\b", "", que).strip(), "color": _color(t), "exacto": True, "nuevo": bool(nuevo)}


_PARTES = {"cabeza": r"cabeza|cara|rostro|craneo|frente|ojos|cabello|pelo", "pecho": r"pecho|torso|cuerpo|tronco|cuello|hombros|espalda",
           "mano": r"(?:manos?|munecas?|brazos?|antebrazos?|punos?|palmas?)(?: (?:derech|izquierd)[oa])?"}
_PARTE = "|".join(_PARTES.values())
_PONER = r"(?:ancla|engancha|fija|sujeta|pega|coloca|pon|encaja|amarra|acomoda)"
_LO = r"(?:me)?l[oa]s?"
_ESA = r"(?:el|la|los|las|mi|mis|est[aeo]s?|es[aeo]s?)"


def _parte(dicho):
    """«mano derecha» → qué parte, de qué lado (+1 izquierda, −1 derecha, 0 no dijo) y si dijo varias."""
    if not dicho:
        return {"parte": None, "lado": 0, "varias": False}
    return {"parte": next(p for p, patron in _PARTES.items() if re.fullmatch(patron, dicho)),
            "lado": 1 if "izquierd" in dicho else -1 if "derech" in dicho else 0,
            "varias": bool(re.match(r"(?:manos|munecas|brazos|antebrazos|punos|palmas)", dicho))}


def _anclar(t, original, abierto):
    """Ponerte una figura o quitártela; y «hazme un casco y ánclalo a mi cabeza», todo de una vez."""
    donde = rf"(?:a|en|sobre|de|con) (?:(?:mi|mis|la|el|las|los|cada) )?(?P<parte>{_PARTE})"
    m = re.search(rf" (?:(?:y|e|luego|despues) )+(?:que )?(?:me l[oa]s? (?:pones|pongas|anclas|ancles)|{_PONER}{_LO})(?: {donde})?$", t) or \
        (re.search(rf" (?:en|a|sobre) (?:mi|mis) (?P<parte>{_PARTE})$", t) if re.match(rf"(?:me )?(?:puedes )?(?:{_DISENAR}|{_CREAR}) (?:un|una|unos|unas|otro|otra) ", t) else None)
    if m and m.start() and len(t[:m.start()].split()) > 1:
        palabras, n = re.sub(r"[^\w\s]", " ", original).split(), len(t.split())
        o = interpretar(" ".join(palabras[-n:][:len(t[:m.start()].split())]), abierto)
        if o and o["orden"] in ("inventar", "crear", "traer"):
            return {**o, "anclar": _parte(m["parte"])}
    if not abierto:
        return None
    m = re.fullmatch(rf"(?:(?:desancla|desengancha|despega|suelta)(?:me|r)?(?:l[oa]s?)?(?: {_ESA} (?P<que>.{{2,40}}?))?(?: de (?:mi |mis |la |el |las |los )?(?:{_PARTE}))?"
                     rf"|quita(?:me|te)?(?:l[oa]s?)?(?: {_ESA} (?P<que2>.{{2,40}}?))? de (?:mi|mis|la|el|las|los) (?:{_PARTE}))", t)
    if m and not re.search(_NO_FIGURA, m["que"] or m["que2"] or ""):
        return {"orden": "desanclar", "que": m["que"] or m["que2"]}
    m = re.fullmatch(rf"(?:me )?(?:puedes )?{_PONER}r?(?:{_LO}|me)?(?: {_ESA} (?P<que>.{{2,40}}?))? {donde}", t)
    if m:
        return {"orden": "anclar", "que": m["que"], **_parte(m["parte"])}
    if re.fullmatch(rf"(?:me )?(?:puedes )?(?:(?:ancla|engancha)r?{_LO}|ponmel[oa]s?)", t):
        return {"orden": "anclar", "que": None, **_parte(None)}
    m = re.fullmatch(rf"(?:me )?(?:puedes )?(ancla|anclame|anclar|engancha|ponme|pon) {_ESA} (.{{2,40}})", t)
    if m and (m[1].startswith(("ancl", "eng")) or ficha_de(m[2])) and not re.search(_NO_FIGURA, m[2]):
        return {"orden": "anclar", "que": m[2], **_parte(None)}
    return None


def _de_piezas(t, original, abierto, holo):
    """Guardar, traer, exportar, desarmar, armar y pedir cambios."""
    if abierto or holo:
        if re.match(r"(?:exporta\w*|convierte\w*|pasa\w*|guarda\w*|haz(?:lo|la)|crea|dame|descarga\w*)\b.*\b(?:stl|imprimir|impresora|impresion)\b"
                    r"|exporta(?:l[oa])?\b(?! .*\b(?:pdf|word|excel|chat)\b)", t):
            sin = re.sub(r"\b(?:a|en|de|como|para|al?)? ?(?:un )?(?:archivo )?(?:stl|(?:la )?(?:impresion|impresora|imprimir)(?:l[oa])?(?: (?:3d|en 3d))?)\b", " ", t)
            sin = re.sub(r"\b(?:de|a)? ?\d+(?:[.,]\d+)? ?(?:mm|milimetros?|cm|centimetros?)\b.*", " ", sin)
            sin = re.sub(rf"^\w+ ?|\b(?:el|la|mi|este|esta|ese|esa|esto|eso|{_ALGO}|{_HOLO})\b", " ", sin)
            return {"orden": "exportar", "que": re.sub(r"\s+", " ", sin).strip() or None, "mm": _mm(t)}
        m = re.fullmatch(rf"guarda(?:l[oa]|me)?(?: (?:est[aeo]|es[aeo]|el|la|mi)(?: {_ALGO})?)? como (?:el |la |mi )?(.{{2,40}})", t)
        if m and not re.search(_NO_FIGURA, t.split(" como ")[0]):
            return {"orden": "guardar", "nombre": _con_acentos(original, m[1])}
        if re.fullmatch(rf"guardal[oa]|guarda (?:est[aeo]|es[aeo]|el|la|mi) {_ALGO}", t):
            return {"orden": "guardar", "nombre": None}
        if re.search(rf"\b(?:{_HOLO}|figuras?|disenos?|modelos?)\b.*\b(?:guardad[oa]s?|tengo)\b|\btengo guardad[oa]s\b", t):
            return {"orden": "guardados"}
        m = re.fullmatch(rf"{_TRAER} (?:(?:mi|el|la) )(?:{_ALGO} )?(?:de (?:la |el |un |una )?|del )?(.{{2,40}})", t)
        if m and not re.search(rf"{_NO_FIGURA}|\b(?:musica|volumen|modo)\b", m[1]):
            return {"orden": "traer", "nombre": m[1]}
    if not abierto:
        return None
    m = re.fullmatch(r"(?:desarma|despieza|desmonta|explota|desensambla)(?:l[oa]s?|r)?(?: (?:el|la|mi|los|las) (.{2,40}))?|(?:separa|abre|aparta) (?:las|sus) piezas(?: (?:del|de la) (.{2,40}))?", t)
    if m:
        return {"orden": "abrir_piezas", "abrir": True, "que": m[1] or m[2]}
    m = re.fullmatch(r"(?:vuelve a )?(?:arma|rearma|ensambla|monta)(?:l[oa]s?|r(?:l[oa]s?)?)?(?: (?:el|la|mi) (.{2,40}?))?(?: (?:de nuevo|otra vez))?|(?:junta|une) (?:las|sus) piezas", t)
    if m:
        return {"orden": "abrir_piezas", "abrir": False, "que": m[1]}
    if re.match(r"(?:agregale|anadele|ponle|quitale|hazle|cambiale|modificale|alargale|acortale|modifica|cambia)\b (?!el color|de color|color|pausa|play|volumen|musica)", t) \
            and not re.search(_NO_FIGURA, t):
        return {"orden": "cambiar", "que": _con_acentos(original, t)}
    return None


_OTRO = r"(?:(?:mi|el|la|un|una) )?(?:(?:amig[oa]|herman[oa]|prim[oa]|novi[oa]|espos[oa]|hij[oa]|papa|mama|ti[oa]|companer[oa]) )?"


def _permisos(t, original):
    """Quién puede usar las manos."""
    def nombre(m):
        q = re.sub(r"(?: (?:por favor|porfa|tambien|ya|ahora))+$", "", (m or "").strip())
        q = re.sub(rf"^{_OTRO}(?=\w)", "", q) if re.fullmatch(rf"{_OTRO}\w.*", q) else q
        if not q or re.fullmatch(r"(?:el|ella|ellos|ellas|es[ea]|es[oa]s|est[ea]|est[oa]s|todos|esa persona|(?:el|al) que entro|desconocidos?)", q):
            return None
        i = normalizar(re.sub(r"[^\w\s]", " ", original)).find(q)
        limpio = re.sub(r"[^\w\s]", " ", original)
        return " ".join(w[:1].upper() + w[1:] for w in (limpio[i:i + len(q)] if i >= 0 and len(normalizar(limpio)) == len(limpio) else q).split())
    usar = r"(?: (?:usar|mover|tocar|controlar) (?:las manos|los hologramas|mis hologramas|las figuras|todo))?"
    m = re.fullmatch(rf"(?:no|ya no) (?:l[oae]s? )?(?:autorices|des permiso|dejes)(?: a (.{{2,40}}?))?{usar}", t) or \
        re.fullmatch(r"(?:desautoriza|bloquea|ignora)(?:l[oae]s?|(?: a|l) (.{2,40}))", t) or \
        re.fullmatch(r"(?:quita(?:l[ea]s?)?|quitale) (?:el |los )?permisos?(?: a (.{2,40}))?", t)
    if m:
        q = m[1]
        if q and re.fullmatch(r"(?:los |cualquier |las manos de (?:los )?)?(?:demas|desconocidos?|extranos?)", q):
            return {"orden": "filtro", "ver": True}
        return {"orden": "desautorizar", "nombre": nombre(q)}
    m = re.fullmatch(rf"(?:(?:el|ella) es |es |se llama )(?:mi )?(.{{2,40}}?) (?:autorizal[oae]|dal[ea] permiso|dejal[oae]){usar}", t) or \
        re.fullmatch(rf"autoriza(?:l[oae]s?|(?: a|l)? (.{{2,40}}?)){usar}", t) or re.fullmatch(rf"(?:da(?:l[ea]s?)?|dale) permiso(?: a (.{{2,40}}?))?{usar}", t) or \
        re.fullmatch(r"deja(?:l[oae]s?|(?: a|l) (.{2,40}?)) (?:usar|mover|tocar|controlar) (?:las manos|los hologramas|mis hologramas|las figuras|todo)", t)
    if m:
        return {"orden": "autorizar", "nombre": nombre(m[1])}
    if re.fullmatch(r"(?:(?:a )?quien(?:es)? (?:esta|estan|tiene|tienen|tienes|puede|pueden)(?: (?:ahi|en la camara|frente a la camara))?(?: (?:autorizad[oa]s?|con permiso|permisos?|usar (?:las manos|los hologramas)))|"
                    r"quien(?:es)? (?:esta|estan) (?:ahi|en la camara|frente a la camara)|quien es (?:el|la|ese|esa) (?:que entro|de la camara))", t):
        return {"orden": "quienes"}
    if re.fullmatch(r"(?:obedece|hazle caso|hazles caso) a (?:todos|cualquiera)(?: por ahora)?|que cualquiera (?:pueda|use) (?:usar )?(?:las manos|los hologramas)|(?:apaga|desactiva|quita) (?:los permisos|el filtro de (?:personas|manos))", t):
        return {"orden": "filtro", "ver": False}
    if re.fullmatch(r"(?:obedeceme|hazme caso|obedece) (?:solo|solamente|unicamente|nada mas) a (?:mi|mis manos)|solo (?:obedeceme|hazme caso) a mi|(?:activa|prende|pon) (?:los permisos|el filtro de (?:personas|manos))", t):
        return {"orden": "filtro", "ver": True}
    if re.fullmatch(r"registra(?:me| mi (?:cara|rostro|identidad))", t):
        return {"orden": "registrar", "nombre": None}
    return None


_CAMARITA = r"modo (?:de )?(?:la )?(?:camara|camarita|facecam)"
_HACIA = {"izquierda": (-1, 0), "derecha": (1, 0), "arriba": (0, -1), "abajo": (0, 1), "centro": None}


def _camarita(t, abierto):
    """Para grabarte: imagen limpia y sin gestos; y mover las figuras diciéndolo."""
    if re.fullmatch(rf"(?:(?:activa|activar|pon|ponme|abre|inicia|enciende|prende|entra (?:en|al?))(?: el| la| al)? )?{_CAMARITA}", t):
        return {"orden": "camara", "ver": True}
    if re.fullmatch(rf"(?:quita|quitar|desactiva|desactivar|apaga|apagar|cierra|termina|sal|salte|salir)(?: del?)?(?: el)? {_CAMARITA}|{_CAMARITA} (?:apagado|desactivado)", t):
        return {"orden": "camara", "ver": False}
    if not abierto:
        return None
    m = re.fullmatch(r"(?:(activa|activar|prende|enciende|pon|usa|quiero usar)|(?:desactiva|desactivar|apaga|quita|ignora|sin))(?: (?:los|las|mis|tus))? "
                     r"(?:gestos|manos|gestos (?:de|con) (?:las |mis )?manos)", t)
    if m:
        return {"orden": "gestos", "ver": bool(m[1])}
    m = re.fullmatch(r"(?:(?:(?:mueve|corre|pasa|recorre|pon|lleva)(?:te)?(?:l[oa]s?| (?:el|la|los|las|mi|mis) (?P<que>.{2,40}?)))(?= ))?(?P<cuanto>(?: ?un (?:poco|poquito)| ?mucho)?)(?P<mas>(?: ?mas)?)"
                     r"(?: ?(?:a|hacia|para)(?: la| el)?| ?al)? ?(?P<hacia>izquierda|derecha|arriba|abajo|centro)", t)
    if m and (m["mas"] or re.match(r"(?:mueve|corre|pasa|recorre|pon|lleva)", t)):
        return {"orden": "mover", "que": m["que"], "hacia": _HACIA[m["hacia"]],
                "cuanto": 0.4 if "poco" in m["cuanto"] or "poquito" in m["cuanto"] else 2.0 if "mucho" in m["cuanto"] else 1.0}
    return None


def interpretar(texto, abierto):
    """dict con la orden, o None si no es para los hologramas."""
    original = limpiar(texto)
    t = re.sub(r"[^\w\s]", " ", normalizar(original))
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^(?:(?:eter|oye|ahora|y|luego) )+", "", t)
    holo, figura = bool(re.search(rf"\b{_HOLO}\b", t)), _figura(t)

    # «Evetrismo», como lo oiga la voz (b/v). Solo órdenes cortas: preguntar qué significa sigue al chat.
    if re.fullmatch(rf"(?:(?:{_CREAR}|{_QUITAR}|activa|abre|enciende|modo) )?(?:(?:el|mi|un|al) )?(?:{_HOLO} (?:del? )?)?(?:modo )?e[bv]etrismo", t):
        if re.match(_QUITAR, t):
            return {"orden": "quitar", "que": "evetrismo"} if abierto else None
        return {"orden": "evetrismo"}

    if re.fullmatch(rf"(?:(?:cierra|cerrar|apaga|apagar|desactiva|sal de|termina|deten)(?: el| los| la)?"
                    rf"(?: modo| ventana de| camara de)?(?: los)? {_HOLO}|adios {_HOLO})", t):
        return {"orden": "cerrar"} if abierto else None
    if figura is None and re.fullmatch(
            rf"(?:(?:activa|activar|abre|abrir|abreme|enciende|inicia|pon|muestra|muestrame|entra al?|prende)"
            rf"(?: el| los| la| tus| mis)?(?: modo| ventana de| camara de)?(?: los)? {_HOLO}|modo {_HOLO}|{_HOLO})", t):
        return {"orden": "abrir"}

    camarita = _camarita(t, abierto)
    if camarita:
        return camarita

    permiso = _permisos(t, original) if abierto else None
    if permiso:
        return permiso

    puesta = _anclar(t, original, abierto)
    if puesta:
        return puesta

    exacto = _exacto(t, original, abierto, holo)
    if exacto:
        return exacto

    # crear: abierto basta «un cubo»; cerrado hay que decir «holograma»
    if figura and (abierto or holo) and len(t.split()) <= 14:
        m = re.match(rf"(?:(?:me )?(?:puedes )?{_CREAR} )?(?:(\d|{'|'.join(_NUMEROS)}|otro|otra|el|la|unos|unas) )?", t)
        resto = t[m.end():]
        directo = re.match(rf"(?:{_HOLO} (?:de |con forma de )?(?:un |una )?)?(?:gran |mini )?(?:{dict(_FIGURAS)[figura]})\b", resto)
        # «un cubo» sin verbo solo si la frase es eso: «el cubo de agua se cayó» no es una orden
        if directo and (re.match(_CREAR, t) or re.match(r"(?:me puedes|puedes)", t) or len(resto.split()) <= 3):
            n = m.group(1) or "un"
            chico, grande = re.search(r"\b(?:chic[oa]s?|pequen[oa]s?|mini)\b", t), re.search(r"\b(?:grandes?|gran|enormes?)\b", t)
            return {"orden": "crear", "figura": figura, "cuantas": int(n) if n.isdigit() else _NUMEROS.get(n, 1),
                    "color": _color(t), "escala": 60 if chico else 145 if grande else None}
    orden = (_paneles(t) or _fisica(t) or _medidas(t) if abierto else None) or _de_piezas(t, original, abierto, holo)
    if orden:
        return orden
    if holo and not abierto:
        m = re.fullmatch(rf"(?:me )?(?:puedes )?(?:{_DISENAR}|{_CREAR}|crearme|ponerme) (?:un |una |el )?{_HOLO} (?:de |con forma de )?(.{{2,80}})", t)
    else:
        m = re.fullmatch(rf"(?:me )?(?:puedes )?(?:{_DISENAR}|{_CREAR}|crearme|ponerme) (?:un |una |el )?{_HOLO} (?:de |con forma de )?(.{{2,80}})", t) or \
            (re.fullmatch(rf"(?:me )?(?:puedes )?{_DISENAR} ((?:un|una|unos|unas|otro|otra) .{{2,80}})", t) if abierto else None)
    m = m or (re.fullmatch(rf"(?:me )?(?:puedes )?{_DISENAR} ((?:un|una) .{{2,60}}) {_HOLO}", t))
    if m and (holo or (not re.search(_NO_FIGURA, t) and not es_encargo(texto) and len(t.split()) <= 14)):
        que = re.sub(r"^(?:otr[oa]) ", "un ", _con_acentos(original, m[1])) if m[1].startswith("otr") else _con_acentos(original, m[1])
        return {"orden": "inventar", "que": re.sub(rf"\s*\b{_HOLO}$", "", que), "color": _color(t)}
    if not abierto:
        return None

    if re.match(_QUITAR, t):
        if re.search(r"\b(?:flechas?|mirada)\b", t):
            return {"orden": "flechas", "ver": False}
        if re.search(r"\bbarra\b", t):
            return {"orden": "quitar", "que": "barra"}
        if re.search(r"\b(?:dibujos?|lineas?|trazos?|puntos|vertices)\b", t):
            return {"orden": "quitar", "que": "dibujos"}
        if figura:
            return {"orden": "quitar", "que": figura, "todas": bool(re.search(r"\b(?:los|las|todos|todas)\b", t))}
        if re.search(rf"\b(?:todo|todos|todas|pantalla|escena|{_HOLO})\b", t):
            uno = re.search(r"\b(?:el|ese|este) (?:ultimo )?holograma\b|\bultimo\b", t)
            return {"orden": "quitar", "que": "ultimo" if uno else "todo"}
        m = re.fullmatch(rf"{_QUITAR} (?:el|la|los|las|mi) (.{{2,40}})", t)
        if m and not re.match(r"ultim[oa]\b", m[1]):
            return {"orden": "quitar_pieza", "que": m[1]}
        if re.fullmatch(rf"{_QUITAR}(?: (?:ese|esa|este|esta|eso|esto|el ultimo|la ultima))", t) or t in ("quitalo", "borralo"):
            return {"orden": "quitar", "que": "ultimo"}
        return None
    if re.fullmatch(r"(?:quitalo|borralo|eliminalo|desaparecelo)", t):
        return {"orden": "quitar", "que": "ultimo"}
    if re.search(r"\b(?:3d|3 d|tres d|tercera dimension|tridimensional)\b", t) or \
            re.fullmatch(r"(?:conviertelo|convierte (?:el|mi) dibujo|extruye(?:lo)?)(?: en (?:solido|holograma))?", t):
        return {"orden": "dibujo3d", "color": _color(t)}
    if re.search(r"\bcalibra\w*\b.*\b(?:mirada|ojos?|vista)\b|\brecalibra\b", t):
        return {"orden": "calibrar"}
    if re.fullmatch(r"(?:pon|muestra|activa|enciende)(?:me)? (?:las )?flechas(?: (?:en|de) (?:mi|el) (?:ojo|mirada))?", t):
        return {"orden": "flechas", "ver": True}
    m = re.fullmatch(r"(?:hazl[oa]s?|ponl[oa]s?|que (?:sea|este)n?)?\s*(?:un poco |mucho )?(?:mas )(grandes?|chic[oa]s?|pequen[oa]s?)", t) or \
        re.fullmatch(r"(agranda|crece|achica|encoge|reduce)(?:l[oa]s?)?(?: (?:el|la|los) .+)?", t)
    if m:
        crece = bool(re.match(r"grande|agranda|crece", m.group(1)))
        return {"orden": "escala", "factor": 1.4 if crece else 0.7, "que": figura}
    color = _color(t)
    if color and re.fullmatch(r"(?:(?:ponl[oa]s?|hazl[oa]s?|cambial[oa]s?|pinta(?:l[oa]s?)?|cambia(?: el color)?|color|pon|haz)\b.*|\w+)", t) \
            and len(t.split()) <= 7:
        return {"orden": "color", "color": color, "que": figura, "todas": bool(re.search(r"\b(?:los|las|todos|todas|\w+los)\b", t))}
    if re.fullmatch(r"(?:deten|para|deja) (?:el giro|de girar|la rotacion)|(?:que )?no (?:gires?n?|den vueltas)", t):
        return {"orden": "giro", "vel": 0.0}
    if re.fullmatch(r"(?:que )?(?:gira|giral[oa]s?|giren?|rota|rotal[oa]s?|da vueltas)(?: (?:el|la|los|las) .+)?(?: (?:mas )?rapido)?", t):
        return {"orden": "giro", "vel": 1.6 if "rapido" in t else 0.6}
    if re.fullmatch(rf"(?:junta|acomoda|ordena|centra|regresa|trae)(?:l[oa]s)?(?: (?:los|mis|todos los) {_HOLO})?(?: al centro)?", t):
        return {"orden": "juntar"}
    m = re.search(r"(?i)\b(?:(?:reg[ií]stra(?:me)?|recu[eé]rda(?:me)?)\b(?: mi (?:cara|rostro|identidad))?|guarda mi (?:cara|rostro|identidad)) como (?:a )?([\w ]{2,30})$", original)
    if m:
        return {"orden": "registrar", "nombre": m.group(1).strip()}
    if re.fullmatch(rf"(?:ayuda|que puedo hacer)(?: (?:de|con) (?:los )?{_HOLO})", t):
        return {"orden": "ayuda"}
    return None
