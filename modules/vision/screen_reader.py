"""
Lector de pantalla de Éter.

Captura la pantalla o una ventana, la analiza por zonas (formas, colores y OCR)
y entrega una `Captura` con la imagen y esa descripción. Interpretarla es
trabajo de ChatEngine, que se la pasa al modelo de visión.
"""

import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np

from utils.logger import logger
from . import comun

FILAS = ("arriba", "en medio", "abajo")
COLUMNAS = ("izquierda", "centro", "derecha")

INTERVALO = 1.0                     # segundos entre vistazos
MIN_ENTRE_DESCRIPCIONES = 5.0
UMBRAL_CAMBIO = 0.08                # parte de la imagen que debe cambiar


@dataclass
class Captura:
    imagen: np.ndarray
    descripcion: str                # evidencia matemática + OCR


# ============================================================
# ANÁLISIS POR ZONAS
# ============================================================
def _clasificar_forma(num_esquinas, aspecto, compacidad):
    if compacidad < 0.01:
        return "línea"
    if num_esquinas == 3:
        return "triángulo"
    if num_esquinas == 4:
        return "cuadrado" if 0.85 < aspecto < 1.15 else "rectángulo"
    if num_esquinas > 6 and compacidad > 0.07:
        return "círculo"
    return "figura"


def _figuras(frame):
    """Figuras grandes con su nivel: el árbol dice qué está dentro de qué."""
    alto, ancho = frame.shape[:2]
    bordes = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 30, 90)
    bordes = cv2.dilate(bordes, np.ones((3, 3), np.uint8))
    figuras = comun.arbol_figuras(bordes, alto * ancho * 0.002, 40)
    for f, mascara in zip(figuras, comun.mascaras_propias(figuras, (alto, ancho))):
        cnt = f["contorno"]
        x, y, w, h = cv2.boundingRect(cnt)
        perimetro = cv2.arcLength(cnt, True)
        esquinas = len(cv2.approxPolyDP(cnt, 0.02 * perimetro, True))
        f["forma"] = _clasificar_forma(esquinas, w / h, f["area"] / perimetro ** 2)
        f["color"] = comun.nombre_color(*comun.hsl_de_pixeles(frame[mascara > 0]))
        f["zona"] = _zona(x + w // 2, y + h // 2, ancho, alto)
    return figuras


def _zona(cx, cy, ancho, alto):
    return min(2, cy * 3 // alto), min(2, cx * 3 // ancho)


def describir(frame) -> str:
    """Jerarquía de figuras con su profundidad, y texto por zonas de 3x3."""
    alto, ancho = frame.shape[:2]
    partes = []

    figuras = _figuras(frame)
    if figuras:
        partes.append("FIGURAS (la sangría indica que está dentro de la anterior; "
                      "nivel 0 = base, más nivel = más al frente):")

        def _rama(padre):
            for i, f in enumerate(figuras):
                if f["padre"] == padre:
                    fila, col = f["zona"]
                    partes.append(
                        f"{'  ' * f['nivel']}- nivel {f['nivel']}: {f['forma']} {f['color']}, "
                        f"{f['area'] * 100 / (alto * ancho):.1f}% de la imagen, {FILAS[fila]} {COLUMNAS[col]}")
                    _rama(i)

        _rama(None)

    zonas = {}
    for texto, cx, cy in comun.leer_texto(frame):
        zonas.setdefault(_zona(cx, cy, ancho, alto), []).append(texto[:160])
    if zonas:
        partes.append("TEXTO:")
        for (fila, col), textos in sorted(zonas.items()):
            partes.append(f"[{FILAS[fila]}, {COLUMNAS[col]}] " + " | ".join(textos[:20]))
    return "\n".join(partes)[:5000] or "No se detectan formas grandes ni texto."


# ============================================================
# LECTOR
# ============================================================
class ScreenReader:
    def __init__(self):
        self.corriendo = False
        self.hwnd = None
        self.nombre_region = "Pantalla completa"
        self.ocupado = threading.Event()    # ChatEngine sigue con la anterior
        self._parar = threading.Event()
        self._hilo = None
        logger.info("ScreenReader (v5 - modelo de visión) inicializado")

    def listar_ventanas(self):
        return comun.listar_ventanas()

    def seleccionar_ventana(self, titulo):
        self.hwnd = comun.buscar_ventana(titulo)
        self.nombre_region = titulo
        return self.hwnd is not None

    def usar_pantalla_completa(self):
        self.hwnd = None
        self.nombre_region = "Pantalla completa"

    def capturar_una_vez(self):
        """Pantalla completa, aunque el lector estuviera siguiendo una ventana."""
        frame = comun.capturar_pantalla()
        return None if frame is None else Captura(frame, describir(frame))

    def iniciar(self, callback):
        if self.corriendo or not comun.HAS_MSS:
            return False
        self.corriendo = True
        self._parar = threading.Event()
        self.ocupado.clear()
        self._hilo = threading.Thread(
            target=self._bucle, args=(callback, self._parar), daemon=True, name="LectorPantalla")
        self._hilo.start()
        return True

    def detener(self):
        self.corriendo = False
        self._parar.set()

    def _bucle(self, callback, parar):
        """Describe al empezar y después solo cuando la imagen cambia."""
        descrita, ultima = None, 0.0
        while not parar.is_set():
            try:
                if not self.ocupado.is_set() and time.monotonic() - ultima >= MIN_ENTRE_DESCRIPCIONES:
                    frame = (comun.capturar_ventana(self.hwnd) if self.hwnd
                             else comun.capturar_pantalla())
                    if frame is None:
                        logger.warning("ScreenReader: la ventana ya no está disponible")
                        callback(None)
                        break
                    mini = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36),
                                      interpolation=cv2.INTER_AREA).astype(np.int16)
                    # Contra lo último descrito, para notar también los cambios lentos
                    if descrita is None or np.mean(np.abs(mini - descrita) > 8) > UMBRAL_CAMBIO:
                        descrita, ultima = mini, time.monotonic()
                        self.ocupado.set()
                        callback(Captura(frame, describir(frame)))
            except Exception as e:
                logger.error(f"ScreenReader: {type(e).__name__}: {e}")
                self.ocupado.clear()
            parar.wait(INTERVALO)
        if parar is self._parar:
            self.corriendo = False
        logger.info("ScreenReader: detenido")
