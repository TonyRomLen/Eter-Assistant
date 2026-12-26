"""
De «una espada» a un plan de piezas. El modelo solo decide qué piezas lleva, su tamaño y a cuál se pegan;
la geometría la resuelve modelos.py.
"""

import json
import re

from core.intent_router import normalizar
from utils.logger import logger
from .fichas import ALTO, ficha_de
from .modelos import FORMAS, LADOS, MAX_PIEZAS, REPETIR, armar

_PIEZA = {
    "type": "object",
    "required": ["nombre", "forma", "ancho", "alto", "fondo", "pegada_a", "lado", "x", "y", "z", "apunta", "repetir"],
    "properties": {
        "nombre": {"type": "string", "maxLength": 24}, "forma": {"enum": list(FORMAS)},
        "ancho": {"type": "number"}, "alto": {"type": "number"}, "fondo": {"type": "number"},
        "pegada_a": {"type": "string", "maxLength": 24}, "lado": {"enum": [*LADOS, "centro"]},
        "x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"},
        "apunta": {"enum": list(LADOS)}, "repetir": {"enum": list(REPETIR)}, "cantidad": {"type": "integer"}}}


_COMPLETA = {"type": "object", "required": ["idea", "piezas"], "properties": {
    "idea": {"type": "string", "maxLength": 300},
    "piezas": {"type": "array", "minItems": 3, "maxItems": 12, "items": _PIEZA}}}


def _cambios(nombres, quitar):
    """Un cambio se contesta solo con diferencias: así no puede rehacer lo que no le pidieron."""
    return {"type": "object", "required": ["quitar", "piezas"], "properties": {
        "quitar": {"type": "array", "maxItems": 3 if quitar else 0, "items": {"enum": nombres}},
        "piezas": {"type": "array", "minItems": 0 if quitar else 1, "maxItems": 3, "items": _PIEZA}}}


def _aplicar(base, cambios):
    """Quita, reemplaza por nombre y agrega. Lo que colgaba de una pieza quitada pasa a la que la sostenía."""
    padres = {p["nombre"]: p["pegada_a"] for p in base}
    nuevas = {str(p["nombre"]).strip().lower(): p for p in cambios["piezas"]}
    fuera = [n for n in cambios["quitar"] if n not in nuevas]
    plan = [nuevas.pop(p["nombre"], p) for p in base if p["nombre"] not in fuera]
    plan = [dict(p) for p in [*plan, *nuevas.values()]]
    for p in plan:
        while p["pegada_a"] in fuera:
            p["pegada_a"] = padres[p["pegada_a"]]
        if p["pegada_a"] == p["nombre"]:
            p["pegada_a"] = padres.get(p["nombre"], "")
    raices = [p for p in plan if not p["pegada_a"]] or plan[:1]
    for p in raices[1:]:
        p["pegada_a"] = raices[0]["nombre"]
    orden, puestas = [raices[0]], {raices[0]["nombre"]}         # cada una después de la que la sostiene
    resto = [p for p in plan if p is not raices[0]]
    while resto:
        listas = [p for p in resto if p["pegada_a"] in puestas] or resto[:1]
        orden += listas
        puestas |= {p["nombre"] for p in listas}
        resto = [p for p in resto if not any(p is q for q in listas)]
    return orden


SISTEMA = """Diseñas figuras 3D con piezas simples, como un prototipo estilizado que se reconoce de inmediato.
Si te piden "idea", escribe ahí qué partes hacen reconocible al objeto y sus proporciones reales.

Cada pieza:
- forma: caja, cilindro, cono, esfera, cupula (media esfera), piramide, tronco (caja que se angosta hacia su punta: alas, aletas, hojas), techo (prisma triangular con filo arriba), anillo (dona acostada), hexagono, diamante.
- ancho (izquierda-derecha), alto (abajo-arriba), fondo (atrás-frente): tamaño final de la pieza, ya colocada.
- pegada_a: nombre de una pieza ANTERIOR que la sostiene. La primera es el cuerpo principal y lleva "".
- lado: la cara de esa pieza donde se pega (arriba, abajo, derecha, izquierda, frente, atras), o centro para meterla dentro.
- x, y, z: en qué parte de esa cara, de -1 a 1. x: izquierda -1, derecha 1. y: abajo -1, arriba 1. z: atrás -1, frente 1. En medio es 0.
- apunta: hacia dónde va la punta o el eje. Una rueda de coche es un cilindro que apunta a la derecha. Un ala derecha es un tronco que apunta a la derecha.
- repetir: no; par (la misma a la izquierda y a la derecha); esquinas (4 copias: patas, ruedas); alrededor (cantidad copias en círculo: aletas, pétalos). Nunca escribas dos veces la misma pieza: usa repetir.

La figura mira hacia el frente. Un animal, un coche o un avión es largo en el fondo: la cabeza, el cofre o la nariz van al frente. Una pieza plana lleva una medida muy chica.
{tarea}
Nombres cortos en español, sin decir izquierda ni derecha."""

NUEVA = """Te dan una figura base ya bien construida. Conviértela en lo que piden: conserva las piezas que también tiene, cambia sus formas y medidas a las proporciones reales del objeto nuevo, quita las que no tiene y agrega las que lo hacen inconfundible.
Usa de 4 a 11 piezas."""

CAMBIO = """Te dan una figura ya hecha y un cambio. Contestas solo con las diferencias:
- quitar: nombres de piezas que piden quitar.
- piezas: la que cambia, con su MISMO nombre y todos sus datos, o la nueva, con un nombre nuevo y pegada a la pieza que digan.
Cambia lo menos posible: lo que no menciones se queda igual. Dos piezas iguales a los lados son una sola con repetir par."""


def _p(nombre, forma, medidas, a="", lado="centro", x=0, y=0, z=0, apunta="arriba", repetir="no", n=0):
    p = dict(zip(("nombre", "forma", "ancho", "alto", "fondo", "pegada_a", "lado", "x", "y", "z", "apunta", "repetir"),
                 (nombre, forma, *medidas, a, lado, x, y, z, apunta, repetir)))
    return {**p, "cantidad": n} if n else p


# Cómo se construye cada familia de cosas. El modelo elige la familia y adapta la suya: no son las figuras que salen.
FAMILIAS = {
    "animal": ("un caballo", "cuerpo largo, cuello y cabeza al frente, hocico, orejas, cuatro patas y cola atrás", [
        _p("cuerpo", "caja", (22, 24, 60)), _p("cuello", "tronco", (14, 32, 16), "cuerpo", "arriba", z=0.75),
        _p("cabeza", "caja", (13, 14, 20), "cuello", "arriba", z=0.4), _p("hocico", "tronco", (10, 9, 14), "cabeza", "frente", y=-0.2, apunta="frente"),
        _p("oreja", "cono", (4, 8, 4), "cabeza", "arriba", x=0.6, z=-0.5, repetir="par"),
        _p("pata", "cilindro", (7, 38, 7), "cuerpo", "abajo", x=0.65, z=0.8, repetir="esquinas"),
        _p("cola", "tronco", (5, 30, 5), "cuerpo", "atras", y=0.2, apunta="abajo")]),
    "persona o robot": ("un robot", "torso, cabeza con ojos, brazos a los lados con manos, dos piernas con pies", [
        _p("torso", "caja", (34, 38, 20)), _p("cabeza", "caja", (22, 20, 18), "torso", "arriba"),
        _p("ojo", "esfera", (5, 5, 4), "cabeza", "frente", x=0.5, y=0.2, repetir="par"), _p("antena", "cono", (3, 12, 3), "cabeza", "arriba"),
        _p("brazo", "caja", (9, 36, 9), "torso", "derecha", y=-0.1, repetir="par"), _p("mano", "esfera", (11, 11, 11), "brazo", "abajo"),
        _p("pierna", "caja", (11, 38, 12), "torso", "abajo", x=0.6, repetir="par"), _p("pie", "caja", (13, 6, 22), "pierna", "abajo", z=0.3)]),
    "vehiculo de cuatro ruedas": ("un coche", "cuerpo largo y bajo, cabina encima, cuatro ruedas a los lados y faros al frente", [
        _p("cuerpo", "caja", (40, 14, 90)), _p("cabina", "tronco", (34, 14, 46), "cuerpo", "arriba", z=-0.1),
        _p("rueda", "cilindro", (7, 20, 20), "cuerpo", "derecha", y=-0.9, z=0.65, apunta="derecha", repetir="esquinas"),
        _p("faro", "esfera", (7, 7, 4), "cuerpo", "frente", x=0.7, y=0.2, repetir="par")]),
    "vehiculo de dos ruedas": ("una motocicleta", "vista de lado: chasis delgado, rueda adelante y rueda atrás, asiento, tanque y manubrio ancho", [
        _p("chasis", "caja", (6, 14, 50)), _p("rueda delantera", "anillo", (7, 34, 34), "chasis", "frente", y=-0.9, apunta="derecha"),
        _p("rueda trasera", "anillo", (7, 34, 34), "chasis", "atras", y=-0.9, apunta="derecha"),
        _p("motor", "cilindro", (14, 14, 14), "chasis", "abajo", apunta="derecha"), _p("tanque", "cupula", (12, 10, 20), "chasis", "arriba", z=0.4),
        _p("asiento", "caja", (10, 4, 26), "chasis", "arriba", z=-0.6), _p("horquilla", "cilindro", (4, 22, 4), "chasis", "arriba", z=0.95),
        _p("manubrio", "cilindro", (36, 3, 3), "horquilla", "arriba", apunta="derecha")]),
    "avion o nave con alas": ("un avión", "fuselaje largo hacia el frente, nariz, alas anchas y planas, alas chicas y timón atrás, motores bajo las alas", [
        _p("fuselaje", "cilindro", (14, 14, 90), apunta="frente"), _p("nariz", "cono", (14, 14, 14), "fuselaje", "frente", apunta="frente"),
        _p("ala", "tronco", (52, 2, 20), "fuselaje", "derecha", z=0.05, apunta="derecha", repetir="par"),
        _p("estabilizador", "tronco", (18, 2, 10), "fuselaje", "derecha", z=-0.9, apunta="derecha", repetir="par"),
        _p("timon", "tronco", (2, 18, 12), "fuselaje", "arriba", z=-0.88), _p("motor", "cilindro", (7, 7, 16), "ala", "abajo", x=-0.3, z=0.4, apunta="frente")]),
    "aparato con helices": ("un dron", "cuerpo chico al centro, cuatro brazos en cruz, un motor y una hélice en cada brazo, cámara", [
        _p("cuerpo", "caja", (26, 10, 26)), _p("brazo", "cilindro", (30, 4, 4), "cuerpo", "derecha", apunta="derecha", repetir="alrededor", n=4),
        _p("motor", "cilindro", (7, 9, 7), "brazo", "arriba", x=0.85), _p("helice", "anillo", (26, 3, 26), "motor", "arriba"),
        _p("camara", "esfera", (9, 9, 9), "cuerpo", "abajo", z=0.6)]),
    "cohete o torre": ("un cohete", "cuerpo cilíndrico alto, punta en cono, cuatro aletas abajo, tobera y ventana", [
        _p("cuerpo", "cilindro", (20, 66, 20)), _p("punta", "cono", (20, 24, 20), "cuerpo", "arriba"),
        _p("aleta", "tronco", (14, 24, 2), "cuerpo", "derecha", y=-0.8, repetir="alrededor", n=4),
        _p("tobera", "tronco", (14, 9, 14), "cuerpo", "abajo"), _p("ventana", "esfera", (8, 8, 4), "cuerpo", "frente", y=0.5)]),
    "edificio": ("un castillo", "muro principal con puerta, cuatro torres en las esquinas con techo en punta, y torre central", [
        _p("muro", "caja", (60, 28, 60)), _p("torre", "cilindro", (16, 46, 16), "muro", "centro", x=0.95, y=0.6, z=0.95, repetir="esquinas"),
        _p("techo torre", "cono", (20, 18, 20), "torre", "arriba"), _p("torre central", "caja", (24, 30, 24), "muro", "arriba"),
        _p("techo central", "piramide", (28, 18, 28), "torre central", "arriba"), _p("puerta", "caja", (14, 18, 3), "muro", "frente", y=-0.35)]),
    "planta": ("una flor", "tallo delgado y alto, hojas a los lados, centro redondo y pétalos en círculo alrededor del centro", [
        _p("tallo", "cilindro", (4, 60, 4)), _p("hoja", "diamante", (20, 3, 9), "tallo", "derecha", y=-0.2, repetir="par"),
        _p("centro", "esfera", (16, 12, 16), "tallo", "arriba"), _p("petalo", "diamante", (24, 4, 15), "centro", "derecha", repetir="alrededor", n=6)]),
    "arma o herramienta": ("una espada", "hoja larga y plana con punta, guarda cruzada, mango delgado y pomo", [
        _p("hoja", "caja", (9, 70, 2)), _p("punta", "piramide", (9, 12, 2), "hoja", "arriba"),
        _p("guarda", "caja", (30, 4, 5), "hoja", "abajo"), _p("mango", "cilindro", (4, 18, 4), "guarda", "abajo"),
        _p("pomo", "esfera", (7, 7, 7), "mango", "abajo")]),
    "herramienta de golpe": ("un hacha", "mango largo y delgado, cabeza maciza arriba y filo plano a un lado", [
        _p("mango", "cilindro", (5, 74, 5)), _p("cabeza", "caja", (14, 14, 8), "mango", "centro", y=0.8),
        _p("filo", "tronco", (16, 28, 2), "cabeza", "derecha", apunta="izquierda"), _p("contrapeso", "piramide", (10, 9, 6), "cabeza", "izquierda", apunta="izquierda"),
        _p("tope", "esfera", (7, 5, 7), "mango", "abajo")]),
    "casco o mascara": ("un casco", "cúpula redonda que cubre la cabeza, cara al frente con visor ancho, mejillas a los lados, cresta arriba", [
        _p("casco", "esfera", (34, 40, 40)), _p("cara", "tronco", (26, 24, 8), "casco", "frente", y=-0.35, apunta="abajo"),
        _p("visor", "caja", (22, 5, 4), "cara", "frente", y=0.5), _p("mejilla", "caja", (4, 18, 20), "casco", "derecha", y=-0.5, z=0.3, repetir="par"),
        _p("cresta", "caja", (3, 7, 32), "casco", "arriba")]),
    "guante": ("un guante", "un solo guante parado, visto por el dorso: palma, cuatro dedos hacia arriba, pulgar a un lado, muñeca ancha abajo", [
        _p("palma", "caja", (22, 25, 9)), _p("muneca", "cilindro", (23, 15, 13), "palma", "abajo"),
        _p("indice", "cilindro", (5, 21, 5), "palma", "arriba", x=-0.78), _p("medio", "cilindro", (5, 23, 5), "palma", "arriba", x=-0.26),
        _p("anular", "cilindro", (5, 21, 5), "palma", "arriba", x=0.26), _p("menique", "cilindro", (5, 17, 5), "palma", "arriba", x=0.78),
        _p("pulgar", "cilindro", (13, 6, 6), "palma", "izquierda", y=0.1, apunta="izquierda"), _p("placa", "caja", (16, 13, 3), "palma", "frente")]),
    "armadura del pecho": ("un peto", "pecho ancho y curvo visto de frente, abdomen más angosto, hombreras redondas a los lados, cuello, emblema al centro", [
        _p("pecho", "tronco", (46, 32, 24), apunta="abajo"), _p("abdomen", "caja", (30, 18, 20), "pecho", "abajo"),
        _p("hombrera", "cupula", (15, 13, 24), "pecho", "derecha", y=0.8, repetir="par"), _p("cuello", "anillo", (22, 6, 20), "pecho", "arriba"),
        _p("placa", "caja", (18, 16, 3), "pecho", "frente", x=0.45, y=0.3, repetir="par"), _p("emblema", "esfera", (8, 8, 4), "pecho", "frente")]),
    "helicoptero": ("un helicóptero", "cabina redonda, cola larga y delgada hacia atrás, aspas largas y planas arriba, rotor chico en la cola, patines", [
        _p("cabina", "esfera", (28, 26, 42)), _p("cola", "tronco", (9, 9, 54), "cabina", "atras", y=0.15, apunta="atras"),
        _p("eje", "cilindro", (4, 9, 4), "cabina", "arriba"), _p("aspa", "caja", (52, 1.5, 6), "eje", "derecha", y=0.7, repetir="alrededor", n=4),
        _p("aleta", "tronco", (2, 18, 9), "cola", "arriba", z=-0.85), _p("rotor de cola", "anillo", (2, 15, 15), "aleta", "derecha", y=0.4, apunta="derecha"),
        _p("soporte", "cilindro", (3, 9, 3), "cabina", "abajo", x=0.5, repetir="par"), _p("patin", "cilindro", (3, 3, 46), "soporte", "abajo", apunta="frente")]),
    "arbol": ("un árbol", "tronco grueso, copa redonda y grande en varias bolas, raíces", [
        _p("tronco", "cilindro", (11, 40, 11)), _p("copa", "esfera", (44, 36, 44), "tronco", "arriba"),
        _p("follaje", "esfera", (28, 24, 28), "copa", "derecha", y=-0.3, repetir="alrededor", n=4), _p("punta", "esfera", (26, 20, 26), "copa", "arriba"),
        _p("raiz", "cono", (14, 7, 6), "tronco", "derecha", y=-0.9, apunta="derecha", repetir="alrededor", n=5)]),
    "instrumento musical": ("una guitarra", "caja ancha y plana en dos partes, boca, mástil largo y delgado, cabeza con clavijas", [
        _p("caja", "cilindro", (36, 32, 9), apunta="frente"), _p("hombros", "cilindro", (28, 24, 9), "caja", "arriba", apunta="frente"),
        _p("boca", "anillo", (13, 13, 2), "caja", "frente", y=0.4, apunta="frente"), _p("puente", "caja", (14, 3, 2), "caja", "frente", y=-0.4),
        _p("mastil", "caja", (6, 46, 3), "hombros", "arriba"), _p("cabeza", "tronco", (10, 13, 3), "mastil", "arriba", apunta="abajo"),
        _p("clavija", "esfera", (3, 3, 3), "cabeza", "derecha", y=0.4, repetir="par")]),
    "barco": ("un velero", "casco largo que se angosta hacia abajo, cabina, mástil alto y velas planas", [
        _p("casco", "tronco", (26, 14, 74), apunta="abajo"), _p("proa", "piramide", (24, 12, 18), "casco", "frente", y=0.2, apunta="frente"),
        _p("cabina", "caja", (14, 9, 20), "casco", "arriba", z=-0.4), _p("mastil", "cilindro", (3, 74, 3), "casco", "arriba", z=0.15),
        _p("vela", "techo", (2, 56, 36), "mastil", "atras", y=0.1), _p("foque", "tronco", (2, 42, 20), "mastil", "frente")]),
    "mueble u objeto": ("una silla", "asiento plano, cuatro patas abajo, respaldo atrás y descansabrazos", [
        _p("asiento", "caja", (40, 5, 40)), _p("pata", "cilindro", (4, 38, 4), "asiento", "abajo", x=0.88, z=0.88, repetir="esquinas"),
        _p("respaldo", "caja", (40, 44, 4), "asiento", "arriba", z=-0.9),
        _p("soporte", "cilindro", (3, 14, 3), "asiento", "arriba", x=0.93, z=0.7, repetir="par"), _p("descansabrazo", "caja", (5, 3, 34), "soporte", "arriba", z=-0.95)]),
}


# Más ejemplos que el nombre de la familia: sin ellos el modelo manda un tanque con los cohetes
_PARECIDOS = {
    "animal": "perro, gato, dragón, dinosaurio, cualquier bicho con patas", "persona o robot": "humano, muñeco, astronauta, androide",
    "vehiculo de cuatro ruedas": "coche, camión, tanque, tren, tractor", "vehiculo de dos ruedas": "bicicleta, moto, patineta",
    "avion o nave con alas": "avión, nave espacial, caza, transbordador, pájaro volando", "aparato con helices": "dron, ventilador", "helicoptero": "helicóptero", "arbol": "árbol, pino, palmera",
    "cohete o torre": "cohete, misil, faro, torre, botella, vela", "edificio": "casa, castillo, templo, puente", "planta": "flor, cactus, hongo",
    "arma o herramienta": "espada, daga, pistola, lanza, llave", "casco o mascara": "casco, yelmo, máscara, lo que cubre la cabeza",
    "guante": "guante, guantelete, manopla", "armadura del pecho": "armadura, peto, chaleco, coraza", "herramienta de golpe": "hacha, martillo, pico, mazo", "instrumento musical": "guitarra, violín, ukulele",
    "barco": "barco, velero, submarino", "mueble u objeto": "silla, mesa, lámpara, taza, computadora, corona, lo demás"}


def _familia(consultar, que, rol):
    """La familia a la que más se parece lo que pidieron: de ahí se parte."""
    esquema = {"type": "object", "required": ["familia"], "properties": {"familia": {"enum": list(FAMILIAS)}}}
    lista = "\n".join(f"- {f}: {_PARECIDOS[f]}" for f in FAMILIAS)
    try:
        r = json.loads(consultar(f"Familias:\n{lista}\n\n¿En cuál familia va: {que}?",
                                 "Clasificas objetos según qué son y qué partes tienen. Contestas con el nombre exacto de la familia.",
                                 rol, esquema=esquema, largo=40))
        return FAMILIAS[r["familia"]]
    except (ValueError, KeyError, TypeError):
        return FAMILIAS["mueble u objeto"]


def _guante(consultar, que, rol):
    """
    La mano ya está hecha, porque tiene que quedarle a la tuya; el modelo solo la adorna. Si la diseña entera,
    «guantes de Iron Man» le sale con casco y ojos.
    """
    base = armar(FAMILIAS["guante"][2])[0]
    try:
        return disenar(consultar, f"agrega de 2 a 4 adornos chicos pegados a la palma o a la muñeca, para que sea {que}. "
                                  "Nada de dedos, cabeza, ojos ni cuerpo", base, rol)
    except ValueError:
        return armar(base)


def disenar(consultar, que, anterior=None, rol="planes"):
    """
    consultar(prompt, sistema, rol, esquema=…) → texto. Devuelve (plan limpio, piezas).
    anterior: plan de la figura que ya está; `que` es entonces el cambio que pidieron.
    """
    puesta = None if anterior else ficha_de(que)
    if puesta is not None and puesta.parte == "mano" and puesta.eje == ALTO:
        return _guante(consultar, que, rol)
    if anterior:
        pide = normalizar(que)
        agrega = bool(re.match(r"(?:agrega|anade|ponle)", pide))
        quita = not agrega and bool(re.search(r"\b(?:quita|sin|cambia|modifica|reemplaza|en vez|en lugar)", pide))
        sistema, esquema = SISTEMA.format(tarea=CAMBIO), _cambios([p["nombre"] for p in anterior], quita)
        pedido = f"Figura actual:\n{json.dumps(anterior, ensure_ascii=False)}\n\nCambio: {que}"
    else:
        nombre, idea, base = _familia(consultar, que, rol)
        sistema, esquema = SISTEMA.format(tarea=NUEVA), _COMPLETA
        pedido = (f"Figura base, {nombre}:\n{json.dumps({'idea': idea, 'piezas': base}, ensure_ascii=False)}\n\n"
                  f"Conviértela en: {que}")
    error = ""
    for intento in range(3):
        aviso = f"\n\nTu respuesta anterior no sirvió: {error}. Corrígelo." if error else ""
        texto = consultar(pedido + aviso, sistema, rol, esquema=esquema, largo=2600)
        try:
            datos = json.loads(texto)
            if anterior and agrega:                     # agregar no toca lo que ya estaba
                ya = {p["nombre"] for p in anterior}
                datos["piezas"] = [p for p in datos["piezas"] if str(p["nombre"]).strip().lower() not in ya]
            plan, piezas = armar(_aplicar(anterior, datos) if anterior else datos["piezas"])
            if anterior and plan == anterior:
                raise ValueError("devolviste la misma figura, sin el cambio")
            if len(plan) < 2:
                raise ValueError("quitaste casi todo")
            return plan, piezas
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            error = str(e)[:150]
            logger.warning(f"Hologramas: diseño {intento + 1} de «{que}» no sirvió: {error}")
    raise ValueError(error or "no salió un diseño que sirva")
