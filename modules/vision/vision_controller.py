"""
Controlador de Visión de Éter.
API unificada para ChatEngine. Los callbacks se llaman desde hilos de trabajo.
"""

import os
import threading

from utils.logger import logger
from .screen_reader import ScreenReader, informe_para_chat
from .video_analyzer import VideoAnalyzer
from .xray_engine import XRayEngine


class VisionController:
    """Fachada de visión: imagen, video y pantalla."""

    def __init__(self, parent_window=None):
        self.parent_window = parent_window
        self.xray = XRayEngine()
        self.video = VideoAnalyzer()
        self.screen = ScreenReader()
        self._hilo_video = None
        logger.info("VisionController inicializado")

    # ============================================================
    # IMAGEN (X-RAY)
    # ============================================================
    def analizar_imagen(self, ruta, callback):
        """callback(descripcion, ruta_txt, ruta_png), o callback(None, error, None)."""
        def _run():
            try:
                if self.xray.analizar(ruta) is None:
                    callback(None, "No pude abrir la imagen. Puede estar dañada o tener un formato raro.", None)
                    return
                nombre = os.path.splitext(os.path.basename(ruta))[0]
                callback(informe_para_chat(self.xray),
                         self.xray.guardar_informe(f"xray_{nombre}.txt"),
                         self.xray.visualizar_y_guardar(f"xray_{nombre}.png"))
            except Exception as e:
                logger.error(f"VisionController X-Ray: {type(e).__name__}: {e}")
                callback(None, "Algo falló al analizar la imagen.", None)

        threading.Thread(target=_run, daemon=True).start()

    # ============================================================
    # VIDEO
    # ============================================================
    def analizar_video(self, ruta, callback, progreso_callback=None):
        """callback(descripcion, ruta_txt, ruta_mp4), o callback(None, error, None)."""
        def _run():
            try:
                self.video = VideoAnalyzer()
                if self.video.procesar(ruta, frame_callback=progreso_callback) is None:
                    callback(None, "No pude abrir el video.", None)
                    return
                callback(self.video.resumen() or "No se detectaron objetos en el video.",
                         self.video.guardar_informe(), self.video.nombre_video_salida)
            except Exception as e:
                logger.error(f"VisionController video: {type(e).__name__}: {e}")
                callback(None, "Algo falló al analizar el video.", None)

        self._hilo_video = threading.Thread(target=_run, daemon=True)
        self._hilo_video.start()

    def video_en_proceso(self):
        return self._hilo_video is not None and self._hilo_video.is_alive()

    # ============================================================
    # PANTALLA
    # ============================================================
    def iniciar_lector_pantalla(self, titulo_ventana, callback):
        """callback(descripcion), o callback(None) si la ventana se cerró."""
        if titulo_ventana:
            if not self.screen.seleccionar_ventana(titulo_ventana):
                return f"❌ No encontré la ventana: {titulo_ventana}"
        else:
            self.screen.usar_pantalla_completa()
        if not self.screen.iniciar(callback):
            return "❌ No se pudo iniciar el lector de pantalla."
        return (f"🎥 Lector de pantalla **iniciado** ({self.screen.nombre_region}).\n"
                "Te aviso cuando algo cambie. Para parar: `detén el lector de pantalla`.")

    def detener_lector_pantalla(self):
        if not self.screen.corriendo:
            return "⚠️ El lector de pantalla no estaba corriendo."
        self.screen.detener()
        return "🎥 Lector de pantalla **detenido**."

    def lector_activo(self):
        return self.screen.corriendo

    def lector_listo(self):
        """Ya se respondió la captura anterior: puede mandar otra."""
        self.screen.ocupado.clear()

    def describir_pantalla_una_vez(self):
        return self.screen.capturar_una_vez()

    def ventanas_disponibles(self):
        return self.screen.listar_ventanas()

    def carpeta_salida(self):
        return self.xray.carpeta_salida
