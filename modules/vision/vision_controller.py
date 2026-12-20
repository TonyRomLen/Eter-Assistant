"""
Controlador de Visión de Éter.
API unificada para ChatEngine.
"""

import os
import threading

from utils.logger import logger
from .xray_engine import XRayEngine
from .video_analyzer import VideoAnalyzer
from .screen_reader import ScreenReader


class VisionController:
    """Fachada de visión: X-Ray, video y pantalla en tiempo real."""

    def __init__(self, parent_window=None):
        self.parent_window = parent_window
        self.xray = XRayEngine()
        self.video = VideoAnalyzer()
        self.screen = ScreenReader()
        self._hilo_video = None
        self._hilo_xray = None

        logger.info("VisionController inicializado")

    # ============================================================
    # X-RAY
    # ============================================================
    def analizar_imagen(self, ruta_imagen, callback=None):
        def _run():
            try:
                informe = self.xray.analizar(ruta_imagen)
                if informe is None:
                    if callback:
                        callback("❌ No se pudo analizar la imagen.", None, None)
                    return

                nombre_base = os.path.splitext(os.path.basename(ruta_imagen))[0]
                txt = self.xray.guardar_informe(f"xray_{nombre_base}.txt")
                png = self.xray.visualizar_y_guardar(f"xray_{nombre_base}.png")

                if callback:
                    callback(informe, txt, png)
            except Exception as e:
                logger.error(f"VisionController X-Ray: {e}")
                if callback:
                    callback(f"❌ Error en X-Ray: {e}", None, None)

        self._hilo_xray = threading.Thread(target=_run, daemon=True)
        self._hilo_xray.start()

    # ============================================================
    # VIDEO
    # ============================================================
    def analizar_video(self, ruta_video, callback=None, progreso_callback=None):
        def _run():
            try:
                self.video = VideoAnalyzer()
                informe = self.video.procesar(ruta_video, frame_callback=progreso_callback)
                if informe is None:
                    if callback:
                        callback("❌ No se pudo analizar el video.", None, None)
                    return
                txt = self.video.guardar_informe()
                mp4 = self.video.nombre_video_salida
                if callback:
                    callback(informe, txt, mp4)
            except Exception as e:
                logger.error(f"VisionController video: {e}")
                if callback:
                    callback(f"❌ Error analizando video: {e}", None, None)

        self._hilo_video = threading.Thread(target=_run, daemon=True)
        self._hilo_video.start()

    def video_en_proceso(self):
        return self._hilo_video is not None and self._hilo_video.is_alive()

    # ============================================================
    # LECTOR DE PANTALLA
    # ============================================================
    def iniciar_lector_pantalla(self, titulo_ventana=None, callback_descripcion=None):
        logger.info(
            f"VisionController.iniciar_lector_pantalla: "
            f"titulo='{titulo_ventana}', callback={'SÍ' if callback_descripcion else 'NO'}"
        )

        if titulo_ventana:
            if not self.screen.seleccionar_ventana(titulo_ventana):
                return f"❌ No encontré la ventana: {titulo_ventana}"
        else:
            self.screen.usar_pantalla_completa()

        if self.screen.iniciar(callback_descripcion=callback_descripcion):
            logger.info("VisionController: ScreenReader arrancado OK")
            return f"🎥 Lector de pantalla **iniciado** ({self.screen.nombre_region}).\nTe iré describiendo lo que veo."
        logger.error("VisionController: ScreenReader NO se pudo arrancar")
        return "❌ No se pudo iniciar el lector de pantalla."

    def detener_lector_pantalla(self):
        if not self.screen.corriendo:
            return "⚠️ El lector de pantalla no estaba corriendo."
        self.screen.detener()
        return "🎥 Lector de pantalla **detenido**."

    def lector_activo(self):
        try:
            return self.screen.corriendo
        except Exception:
            return False

    def detener_lector_pantalla_si_activo(self):
        try:
            if self.screen.corriendo:
                logger.info("VisionController: deteniendo lector activo antes de reiniciar")
                self.screen.detener()
                # Esperar un momento para que los hilos se cierren
                import time
                time.sleep(0.3)
                return True
        except Exception as e:
            logger.warning(f"Error deteniendo lector: {e}")
        return False

    def describir_pantalla_una_vez(self):
        return self.screen.capturar_una_vez()

    def ventanas_disponibles(self):
        return self.screen.listar_ventanas()

    # ============================================================
    # INFO
    # ============================================================
    def carpeta_salida(self):
        return self.xray.carpeta_salida