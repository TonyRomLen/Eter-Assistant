"""
Lector de pantalla de Éter (basado en el lector v3).

Captura la pantalla o una ventana y, cuando cambia de escena, la analiza con el
motor X-Ray (bordes, figuras, profundidad, luz) y OCR.
"""

import threading
import time

import cv2

from utils.logger import logger
from . import comun, contexto
from .xray_engine import XRayEngine

INTERVALO = 1.0                     # segundos entre vistazos
MIN_ENTRE_DESCRIPCIONES = 5.0
UMBRAL_GRIS = 5
UMBRAL_CAMBIO_ESCENA = 0.20         # parte de la imagen que debe cambiar
AREA_MINIMA = 200


def describir(frame) -> contexto.Analisis:
    """Figuras y texto de una captura."""
    motor = XRayEngine()
    motor.area_minima = AREA_MINIMA
    motor.analizar_captura(frame)
    return contexto.Analisis(informe_para_chat(motor), [contexto.jpeg(frame, 1280)])


def informe_para_chat(motor) -> str:
    partes = []
    figuras, texto = motor.describir(), motor.leer_texto()
    if figuras:
        partes.append("FIGURAS (la sangría indica que está dentro de la anterior; "
                      "profundidad = con cuántas figuras se encima):\n" + figuras)
    if texto:
        partes.append("TEXTO LEÍDO:\n" + texto)
    return "\n".join(partes) or "No se detectan figuras grandes ni texto."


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
        self.umbral, self.describir_al_empezar = UMBRAL_CAMBIO_ESCENA, True
        logger.info("ScreenReader (v6) inicializado")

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
        return None if frame is None else describir(frame)

    def iniciar(self, callback, umbral=UMBRAL_CAMBIO_ESCENA, describir_al_empezar=True):
        """umbral: parte de la imagen que debe cambiar para volver a describir."""
        if self.corriendo or not comun.HAS_MSS:
            return False
        self.umbral, self.describir_al_empezar = umbral, describir_al_empezar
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
        if not self.describir_al_empezar:       # la primera captura solo sirve de referencia
            frame = comun.capturar_ventana(self.hwnd) if self.hwnd else comun.capturar_pantalla()
            if frame is not None:
                descrita = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        while not parar.is_set():
            try:
                if not self.ocupado.is_set() and time.monotonic() - ultima >= MIN_ENTRE_DESCRIPCIONES:
                    frame = (comun.capturar_ventana(self.hwnd) if self.hwnd
                             else comun.capturar_pantalla())
                    if frame is None:
                        logger.warning("ScreenReader: la ventana ya no está disponible")
                        callback(None)
                        break
                    grises = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    # Contra lo último descrito, para notar también los cambios lentos
                    if descrita is None or comun.porcentaje_cambio(
                            descrita, grises, UMBRAL_GRIS) > self.umbral:
                        descrita, ultima = grises, time.monotonic()
                        self.ocupado.set()
                        callback(describir(frame))
            except Exception as e:
                logger.error(f"ScreenReader: {type(e).__name__}: {e}")
                self.ocupado.clear()
            parar.wait(INTERVALO)
        if parar is self._parar:
            self.corriendo = False
        logger.info("ScreenReader: detenido")
