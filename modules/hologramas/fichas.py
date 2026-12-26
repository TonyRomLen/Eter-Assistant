"""
Qué va en qué parte del cuerpo y de qué tamaño. Solo texto y números: comandos.py lo lee al arrancar Éter,
así que aquí no se importa nada pesado.
"""

import re

from core.intent_router import normalizar


def _clave(nombre):
    return re.sub(r"[^a-z0-9]+", "_", normalizar(str(nombre))).strip("_")


class Ficha:
    """
    Cómo se pone una cosa. eje/mm: qué lado se ajusta y a cuánto. alto: qué parte de la figura va en `lugar`
    (−1 su tope, 0 el centro, 1 su base). fondo: −1 su frente, 0 el centro.
    """

    def __init__(self, patron, parte, eje, mm, lugar, alto=0, fondo=0, par=False):
        self.patron, self.parte, self.eje, self.mm, self.lugar = re.compile(rf"(?:^|_)(?:{patron})s?(?:_|$)"), parte, eje, mm, lugar
        self.alto, self.fondo, self.par = alto, fondo, par


ANCHO, ALTO = 0, 1
FICHAS = [                          # cabeza: desde los ojos · pecho: desde la base del cuello · mano: desde la muñeca
    Ficha("casco|yelmo|helmet|escafandra|capucha|cabeza", "cabeza", ANCHO, 200, (0, 0, 85)),
    Ficha("lente|gafa|anteojo|goggle|visor", "cabeza", ANCHO, 150, (0, 3, -22), fondo=-1),
    Ficha("mascara|antifaz|careta|cubreboca|mascarilla", "cabeza", ANCHO, 170, (0, 12, -38), fondo=-1),
    Ficha("sombrero", "cabeza", ANCHO, 300, (0, -45, 85), alto=1),
    Ficha("corona|tiara|turbante", "cabeza", ANCHO, 180, (0, -55, 85), alto=1),
    Ficha("gorr[ao]|boina|cachucha", "cabeza", ANCHO, 200, (0, -42, 60), alto=1),
    Ficha("cuerno", "cabeza", ANCHO, 210, (0, -85, 70), alto=1),
    Ficha("oreja(?:_de_\\w+)?", "cabeza", ANCHO, 190, (0, -92, 85), alto=1),
    Ficha("aureola", "cabeza", ANCHO, 190, (0, -170, 85)),
    Ficha("audifono|auricular(?:e)?|diadema", "cabeza", ANCHO, 200, (0, -25, 85)),
    Ficha("bigote", "cabeza", ANCHO, 85, (0, 54, -38), fondo=-1),
    Ficha("barba", "cabeza", ANCHO, 145, (0, 48, -25), alto=-1, fondo=-1),
    Ficha("guante|guantelete|manopla|garra", "mano", ALTO, 245, (0, 50, 0), alto=1, par=True),
    Ficha("pulsera|brazalete|munequera", "mano", ANCHO, 85, (0, 25, 0), par=True),
    Ficha("escudo|rodela|broquel", "mano", ANCHO, 430, (0, -30, -25)),
    Ficha("armadura|peto|coraza|pechera|chaleco|chamarra|chaqueta|camisa|playera|traje|abrigo", "pecho", ANCHO, 450, (0, -35, 40), alto=-1),
    Ficha("collar|cadena|bufanda|gargantilla", "pecho", ANCHO, 190, (0, -15, -20), alto=-1),
    Ficha("corbata", "pecho", ALTO, 430, (0, 25, -60), alto=-1),
    Ficha("reactor|emblema|insignia|medalla|escudo_de_armas|corazon", "pecho", ANCHO, 95, (0, 150, -90), fondo=-1),
]
# Lo que no está en la lista también se puede anclar si dices dónde: conserva su tamaño
LIBRES = {"cabeza": Ficha("", "cabeza", None, 0, (0, -108, 85), alto=1),
          "pecho": Ficha("", "pecho", None, 0, (0, 190, -90)),
          "mano": Ficha("", "mano", None, 0, (0, -80, -20))}


def ficha_de(*nombres):
    """La ficha de lo primero que se reconozca en esos nombres, o None."""
    for n in nombres:
        c = _clave(n or "")
        # gana la palabra que va antes: «casco con cuernos» es un casco
        halladas = [(m.start(), i) for i, f in enumerate(FICHAS) for m in [f.patron.search(c)] if m]
        if halladas:
            return FICHAS[min(halladas)[1]]
    return None


def plantilla_de(que):
    """(silueta de la que parte el dibujo exacto, lo que se le agrega en inglés): sin ella las manos salen torcidas y el peto, hueco."""
    f = ficha_de(que)
    if f is not None and f.parte == "mano" and f.eje == ALTO:
        return "guante", ", open hand, back of the hand"
    if f is not None and f.parte == "pecho" and f.mm == 450:
        return "peto", ", headless torso"
    return None, ""


def para_dibujar(que, exacto=False):
    """Lo que se le pide al modelo cuando la cosa es para ponérsela: un guante y no el par, el peto y no el traje con piernas."""
    f = ficha_de(que)
    if f is None:
        return que
    if f.par:
        c = re.sub(r"(?i)^(?:un|una|unos|unas|el|la|los|las|mi|mis|dos) ", "", que)
        solo = re.sub(r"(?i)\b(guante|guantelete|manopla|garra|pulsera|brazalete|muñequera|munequera)s\b", r"\1", c)
        como = ", parado, con los dedos hacia arriba, visto por el dorso" if f.eje == ALTO and not exacto else ""
        return f"un solo {solo} (uno, no el par){como}"
    if f.parte == "pecho" and re.search(r"(?i)\barmaduras?\b", que):
        return f"{que}, solo la pieza del pecho con hombreras" + ("" if exacto else ", vista de frente, sin persona ni cabeza ni piernas")
    return que
