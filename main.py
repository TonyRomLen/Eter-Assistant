"""
Eter - Asistente Nativo
Version: 0.4.0 - Chat + Presencia + Configuracion
"""

import sys
import os
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ui.chat_window import ChatWindow
from ui.presence_widget import PresenceWidget
from utils.logger import logger


class EterApplication:
    def __init__(self):
        self.app = QApplication(sys.argv)
        self.app.setApplicationName("Eter")
        self.app.setOrganizationName("EterAssistant")

        self.load_styles()

        self.window = ChatWindow()
        self.window.show()

        # Crear PresenceWidget con referencia al window
        self.presence = PresenceWidget(parent_window=self.window)
        self.window.conectar_presence(self.presence)
        self.presence.hide()

        # Conectar callback para invocar la presencia desde el chat
        self.window.chat_engine.presence_callback = self.show_presence

        # Cerrar la ventana de búsqueda al salir
        self.app.aboutToQuit.connect(self.window.chat_engine.smart_responder.cerrar)

        logger.info("=== ETER INICIADO ===")

    def show_presence(self, mensaje="Como puedo ayudarte?"):
        """Muestra el PresenceWidget con un mensaje."""
        self.presence.show_presence(mensaje)

    def load_styles(self):
        try:
            style_path = os.path.join(os.path.dirname(__file__), "ui", "styles.qss")
            if os.path.exists(style_path):
                with open(style_path, "r", encoding="utf-8") as f:
                    self.app.setStyleSheet(f.read())
                    logger.info("Estilos cargados")
        except Exception as e:
            logger.error(f"Error cargando estilos: {e}")

    def run(self):
        sys.exit(self.app.exec())


if __name__ == "__main__":
    app = EterApplication()
    app.run()