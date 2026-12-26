"""
Ventana de Chat de Éter
✅ v2.2: Barra de menús: Modos, Módulos, Sistema, Juegos.
"""

import os
import sys
import re
import glob
import subprocess

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QMenu,
    QFrame, QApplication, QComboBox, QFileDialog
)
from PySide6.QtCore import Qt, QTimer, Slot, QUrl, QPoint
from PySide6.QtGui import (
    QTextCursor, QColor, QPalette, QPainter,
    QLinearGradient, QBrush, QPen, QAction
)

try:
    from core.chat_engine import ChatEngine
    from core.ollama_service import USOS, OllamaMode, ollama_service
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core.chat_engine import ChatEngine
    from core.ollama_service import USOS, OllamaMode, ollama_service

from core.voice_engine import VoiceEngine
from ui.formato import texto_a_html, texto_para_voz, usuario_a_html
from ui.input_box import InputBox
from ui.math_chat_area import MathChatArea
from ui.game_window import GameWindow
from ui.vision_window_selector import VisionWindowSelector
from ui.jarvis_widget import JarvisWidget
from ui.modo_juego import PAGINA_OBS, ModoJuego
from ui.pulso_clic import PulsoClic
from ui.hologramas_window import HologramasWindow
from utils.logger import logger


# ============================================================
# ESTILOS DE BOTONES
# ============================================================
BTN_MENU_STYLE = """
    QPushButton {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 8px;
        color: #e0e0e0;
        font-size: 12px;
        padding: 0 10px;
        text-align: left;
    }
    QPushButton:hover { background: rgba(108,99,255,0.15); }
    QPushButton::menu-indicator { image: none; width: 0px; }
"""

BTN_GAMES_STYLE = """
    QPushButton {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 8px;
        color: #e0e0e0;
        font-size: 16px;
    }
    QPushButton:hover {
        background: rgba(57,255,20,0.15);
        border: 1px solid rgba(57,255,20,0.3);
    }
    QPushButton::menu-indicator { image: none; width: 0px; }
"""

MENU_STYLE = """
    QMenu {
        background-color: #1a1a2e;
        color: #e0e0e0;
        border: 1px solid rgba(108,99,255,0.3);
        border-radius: 8px;
        padding: 6px;
    }
    QMenu::item {
        padding: 8px 24px 8px 16px;
        border-radius: 6px;
        font-size: 13px;
    }
    QMenu::item:selected {
        background-color: rgba(108,99,255,0.25);
    }
    QMenu::separator {
        height: 1px;
        background: rgba(255,255,255,0.08);
        margin: 4px 8px;
    }
    QMenu::indicator {
        width: 16px;
        height: 16px;
        margin-left: 8px;
    }
"""


class ThinkingBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(6)
        self.progress = 0
        self.direction = 1
        self.activo = False

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_animation)
        self.timer.start(30)

    def paintEvent(self, event):
        painter = QPainter(self)
        width = self.width()
        height = self.height()

        gradient = QLinearGradient(0, 0, width, 0)
        gradient.setColorAt(0.0, QColor(255, 50, 50))
        gradient.setColorAt(0.1, QColor(255, 120, 50))
        gradient.setColorAt(0.2, QColor(50, 255, 50))
        gradient.setColorAt(0.4, QColor(50, 255, 50))
        gradient.setColorAt(0.5, QColor(108, 99, 255))
        gradient.setColorAt(0.6, QColor(108, 99, 255))
        gradient.setColorAt(0.8, QColor(50, 255, 50))
        gradient.setColorAt(0.9, QColor(255, 120, 50))
        gradient.setColorAt(1.0, QColor(255, 50, 50))

        if self.activo:
            pos = int(self.progress * width / 100)
            highlight_gradient = QLinearGradient(pos - 50, 0, pos + 50, 0)
            highlight_gradient.setColorAt(0, QColor(255, 255, 255, 0))
            highlight_gradient.setColorAt(0.5, QColor(255, 255, 255, 120))
            highlight_gradient.setColorAt(1, QColor(255, 255, 255, 0))
            painter.fillRect(0, 0, width, height, gradient)
            painter.fillRect(0, 0, width, height, highlight_gradient)
        else:
            gradient.setColorAt(0.0, QColor(100, 30, 30))
            gradient.setColorAt(0.2, QColor(30, 100, 30))
            gradient.setColorAt(0.5, QColor(60, 50, 120))
            gradient.setColorAt(0.8, QColor(30, 100, 30))
            gradient.setColorAt(1.0, QColor(100, 30, 30))
            painter.fillRect(0, 0, width, height, gradient)

    def update_animation(self):
        if self.activo:
            self.progress += self.direction * 1
            if self.progress >= 100 or self.progress <= 0:
                self.direction *= -1
        self.update()

    @Slot()
    def activar(self):
        self.activo = True
        self.progress = 0
        self.show()

    @Slot()
    def desactivar(self):
        self.activo = False
        self.hide()


class ChatWindow(QMainWindow):
    THEMES = {
        "dark": {
            "name": "Oscuro",
            "bg": "#0A0A0F",
            "bg_header": "rgba(20, 20, 30, 0.95)",
            "bg_input": "rgba(20, 20, 30, 0.95)",
            "text": "#e0e0e0",
            "text_secondary": "#888",
            "accent": "#6c63ff",
            "border_color1": "#6c63ff",
            "border_color2": "#00ff88",
            "border": "rgba(108, 99, 255, 0.15)",
            "input_bg": "rgba(255, 255, 255, 0.05)",
            "input_border": "rgba(255, 255, 255, 0.06)",
            "user_bg": "rgba(108, 99, 255, 0.12)",
            "eter_bg": "rgba(255, 255, 255, 0.04)",
            "system_bg": "rgba(255, 200, 0, 0.06)",
            "system_border": "rgba(255, 200, 0, 0.12)",
            "error_bg": "rgba(255, 50, 50, 0.08)",
            "error_border": "rgba(255, 50, 50, 0.15)",
            "scrollbar": "rgba(108, 99, 255, 0.3)",
            "button_bg": "#6c63ff",
            "button_hover": "#5a52d5",
            "button_pressed": "#4a42b5"
        },
        "eter": {
            "name": "Éter",
            "bg": "#050508",
            "bg_header": "rgba(10, 10, 20, 0.95)",
            "bg_input": "rgba(10, 10, 20, 0.95)",
            "text": "#d0d0e0",
            "text_secondary": "#8888aa",
            "accent": "#0066FF",
            "border_color1": "#0066FF",
            "border_color2": "#39FF14",
            "border": "rgba(0, 102, 255, 0.2)",
            "input_bg": "rgba(0, 102, 255, 0.05)",
            "input_border": "rgba(0, 102, 255, 0.1)",
            "user_bg": "rgba(0, 102, 255, 0.12)",
            "eter_bg": "rgba(0, 255, 100, 0.04)",
            "system_bg": "rgba(255, 200, 0, 0.06)",
            "system_border": "rgba(255, 200, 0, 0.15)",
            "error_bg": "rgba(255, 50, 50, 0.10)",
            "error_border": "rgba(255, 50, 50, 0.2)",
            "scrollbar": "rgba(0, 102, 255, 0.3)",
            "button_bg": "#0066FF",
            "button_hover": "#0055dd",
            "button_pressed": "#0044bb"
        }
    }

    def __init__(self):
        super().__init__()

        self.current_theme = "dark"

        self.setWindowTitle("Éter - Asistente")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(760, 700)
        self.center_window()

        self.chat_engine = ChatEngine(parent_window=self)
        self.voice_engine = VoiceEngine(chat_engine=self.chat_engine, chat_window=self)
        self.chat_engine.voice_engine = self.voice_engine
        self.voice_engine.texto_reconocido.connect(self._procesar_texto_de_voz)

        self.jarvis_widget = JarvisWidget(chat_window=self)
        self.voice_engine.estado.connect(self.jarvis_widget.set_voz)
        self.voice_engine.interrumpido.connect(lambda: self.jarvis_widget.mostrar_mensaje("🔇 Me callo."))
        self.voice_engine.interrumpido.connect(self._parar_encargo)
        self.chat_engine.signal_estado.connect(
            lambda estado: self.jarvis_widget.set_actuando(estado == "actuando"))
        self.juego = ModoJuego(self)
        self.voice_engine.estado.connect(self.juego.set_voz)
        self.voice_engine.frase.connect(self.juego.frase)
        self.chat_engine.signal_estado.connect(lambda estado: self.juego.set_actuando(estado == "actuando"))
        self.pulso_clic = PulsoClic()
        self.chat_engine.signal_pulso.connect(self.pulso_clic.mostrar_en)
        self.hologramas = HologramasWindow()
        self.hologramas.aviso.connect(lambda texto: self.add_message(texto, "system"))
        self.btn_modos = None
        self.btn_modulos = None
        self.btn_sistema = None
        self.btn_juegos = None

        self.setup_ui()
        self.setup_connections()

        self.apply_theme("dark")

        self.add_message(
            "¡Hola! Soy **Éter**, tu asistente personal.\n\n"
            "💬 **Modo Charla:**\n"
            "• Pulsa 💬 para conversar libremente (Ollama)\n\n"
            "💻 **Modo Código:**\n"
            "• Escribe `modo código` para programar con Qwen Coder\n\n"
            "🔮 **Modo JARVIS:**\n"
            "• Escribe o di `modo jarvis`: te escucho, platicamos y te ayudo con la pantalla\n\n"
            "🔷 **Hologramas:**\n"
            "• `abre los hologramas` y luego `crea un cubo dorado`, `hazlo 3D`…\n\n"
            "🎮 **Minijuego:**\n"
            "• Pulsa 🎮 o escribe `jugar mario`\n\n"
            "🔬 **Visión Computacional:**\n"
            "• Pulsa 🔬 o escribe `elegir ventana` para elegir con **botones**\n"
            "• `analiza imagen ruta.jpg` — Análisis X-Ray\n"
            "• `analiza video ruta.mp4` — Análisis de video\n"
            "• `lector de pantalla` — Describe y **procesa** lo que ves\n"
            "• `describe mi pantalla` — Descripción puntual\n\n"
            "🔊 **Volumen:**\n"
            "• `subir volumen` / `bajar volumen` / `silenciar`\n\n"
            "▶️ **YouTube:**\n"
            "• `pon [canción]` / `reproduce una playlist de [algo]` (Opera)\n\n"
            "🎭 **Ventanas:**\n"
            "• `ventanas` / `plantillas`\n\n"
            "🌐 **Búsqueda web:**\n"
            "• `Busca [término]`\n\n"
            "⚙️ **Configuración:**\n"
            "• Pulsa el engranaje arriba\n\n"
            "Escribe **'ayuda'** para ver todos los comandos.",
            "eter"
        )

        logger.info("ChatWindow (v2.2 - menús) inicializada")

    def center_window(self):
        screen = QApplication.primaryScreen().geometry()
        x = (screen.width() - 760) // 2
        y = (screen.height() - 700) // 3
        self.move(x, y)

    def setup_ui(self):
        self.central = QWidget()
        self.central.setObjectName("chatWindow")
        self.setCentralWidget(self.central)

        main_layout = QVBoxLayout(self.central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ==================== HEADER ====================
        self.header = QFrame()
        self.header.setObjectName("header")
        self.header.setFixedHeight(52)

        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(16, 8, 12, 8)

        self.title = QLabel('🔮 <span style="font-weight: 600;">ÉTER</span>')
        self.title.setObjectName("headerTitle")
        self.title.setStyleSheet("font-size: 18px;")

        self.status_label = QLabel("● Conectado")
        self.status_label.setObjectName("headerStatus")
        self.status_label.setStyleSheet("font-size: 12px;")

        btn_minimize = QPushButton("─")
        btn_minimize.setFixedSize(28, 28)
        btn_minimize.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_minimize.setStyleSheet("""
            QPushButton { background: transparent; color: #666; border: none;
                font-size: 18px; font-weight: 300; border-radius: 6px; }
            QPushButton:hover { color: #fff; background: rgba(255,255,255,0.05); }
        """)
        btn_minimize.clicked.connect(self.showMinimized)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(28, 28)
        btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_close.setStyleSheet("""
            QPushButton { background: transparent; color: #666; border: none;
                font-size: 16px; border-radius: 6px; }
            QPushButton:hover { color: #ff4444; background: rgba(255,50,50,0.1); }
        """)
        btn_close.clicked.connect(self.close)

        header_layout.addWidget(self.title)
        header_layout.addStretch()
        header_layout.addWidget(self.status_label)
        header_layout.addWidget(btn_minimize)
        header_layout.addWidget(btn_close)

        main_layout.addWidget(self.header)

        # ==================== CHAT ====================
        self.chat_area = MathChatArea(theme_data=self.THEMES["dark"])
        self.chat_area.set_on_game_large(self._abrir_juego_en_ventana)
        main_layout.addWidget(self.chat_area, 1)

        # ==================== THINKING BAR ====================
        self.thinking_bar = ThinkingBar(self)
        self.thinking_bar.hide()
        main_layout.addWidget(self.thinking_bar)

        # ==================== INPUT ====================
        self.input_frame = QFrame()
        self.input_frame.setObjectName("inputArea")
        self.input_frame.setMinimumHeight(64)

        input_layout = QHBoxLayout(self.input_frame)
        input_layout.setContentsMargins(12, 8, 12, 8)
        input_layout.setSpacing(6)

        # --- Botón Modos ---
        self.btn_modos = QPushButton("🔮 Modos ▾")
        self.btn_modos.setFixedHeight(40)
        self.btn_modos.setMinimumWidth(105)
        self.btn_modos.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_modos.setStyleSheet(BTN_MENU_STYLE)
        self.btn_modos.setToolTip("Modo de pensamiento")
        self._crear_menu_modos()

        # --- Botón Módulos ---
        self.btn_modulos = QPushButton("🧩 Módulos ▾")
        self.btn_modulos.setFixedHeight(40)
        self.btn_modulos.setMinimumWidth(115)
        self.btn_modulos.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_modulos.setStyleSheet(BTN_MENU_STYLE)
        self.btn_modulos.setToolTip("Módulos de Éter")
        self._crear_menu_modulos()

        # --- Botón Sistema ---
        self.btn_sistema = QPushButton("⚙️ Sistema ▾")
        self.btn_sistema.setFixedHeight(40)
        self.btn_sistema.setMinimumWidth(115)
        self.btn_sistema.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sistema.setStyleSheet(BTN_MENU_STYLE)
        self.btn_sistema.setToolTip("Sistema y configuración")
        self._crear_menu_sistema()

        # --- Input ---
        self.input_field = InputBox()
        self.input_field.setObjectName("inputField")
        self.input_field.setPlaceholderText("Escribe tu mensaje...")
        self.input_field.setStyleSheet("""
            QPlainTextEdit#inputField { border-radius: 10px; padding: 10px 14px; font-size: 14px; }
        """)

        # --- Botón Juegos ---
        self.btn_juegos = QPushButton("🎮")
        self.btn_juegos.setFixedSize(40, 40)
        self.btn_juegos.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_juegos.setStyleSheet(BTN_GAMES_STYLE)
        self.btn_juegos.setToolTip("Juegos")
        self._crear_menu_juegos()

        # --- Botón Enviar ---
        self.send_button = QPushButton("Enviar")
        self.send_button.setObjectName("sendButton")
        self.send_button.setFixedHeight(40)
        self.send_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.send_button.setStyleSheet("""
            QPushButton#sendButton { border: none; border-radius: 10px;
                padding: 0 20px; color: white; font-size: 14px; font-weight: 600; }
        """)

        input_layout.addWidget(self.btn_modos)
        input_layout.addWidget(self.btn_modulos)
        input_layout.addWidget(self.btn_sistema)
        input_layout.addWidget(self.input_field, 1)
        input_layout.addWidget(self.btn_juegos)
        input_layout.addWidget(self.send_button)

        main_layout.addWidget(self.input_frame)

        self.input_field.setFocus()

    # ============================================================
    # MENÚS
    # ============================================================
    def _crear_menu_modos(self):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)

        self.act_rapido = QAction("🟢  Rápido", self)
        self.act_rapido.setCheckable(True)
        self.act_rapido.triggered.connect(lambda: self._cambiar_modo(OllamaMode.RAPIDO))

        self.act_inteligente = QAction("🟡  Inteligente", self)
        self.act_inteligente.setCheckable(True)
        self.act_inteligente.setChecked(True)
        self.act_inteligente.triggered.connect(lambda: self._cambiar_modo(OllamaMode.INTELIGENTE))

        self.act_profundo = QAction("🔴  Profundo", self)
        self.act_profundo.setCheckable(True)
        self.act_profundo.triggered.connect(lambda: self._cambiar_modo(OllamaMode.PROFUNDO))

        self.act_codigo = QAction("💻  Código (Qwen)", self)
        self.act_codigo.setCheckable(True)
        self.act_codigo.triggered.connect(lambda: self._cambiar_modo(OllamaMode.CODIGO))

        menu.addAction(self.act_rapido)
        menu.addAction(self.act_inteligente)
        menu.addAction(self.act_profundo)
        menu.addSeparator()
        menu.addAction(self.act_codigo)

        menu.addSeparator()
        self.menu_modelos = menu.addMenu("🧠  Modelos")
        self.menu_modelos.setStyleSheet(MENU_STYLE)
        self.menu_modelos.aboutToShow.connect(self._llenar_menu_modelos)

        self.btn_modos.setMenu(menu)

    def _llenar_menu_modelos(self):
        self.menu_modelos.clear()
        modelos = ollama_service.listar_modelos()
        if not modelos:
            self.menu_modelos.addAction("(Ollama no responde)").setEnabled(False)
            return
        for rol, uso in USOS.items():
            actual = ollama_service.modelos[rol]
            sub = self.menu_modelos.addMenu(f"{uso.capitalize()}: {actual or 'apagado'}")
            sub.setStyleSheet(MENU_STYLE)
            for m in modelos:
                if rol in ("vision", "musica") and "vision" not in ollama_service.capacidades(m):
                    continue
                act = sub.addAction(m)
                act.setCheckable(True)
                act.setChecked(m == actual)
                act.triggered.connect(lambda checked=False, m=m, rol=rol: self.add_message(
                    self.chat_engine._cambiar_modelo(m.lower(), rol), "system"))

    def closeEvent(self, event):
        self.juego.desactivar(cerrando=True)
        self.hologramas.close()         # que la cámara no se quede encendida
        super().closeEvent(event)

    def _crear_menu_modulos(self):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)

        act_jarvis = QAction("🔮  Modo JARVIS", self)
        act_jarvis.setCheckable(True)
        act_jarvis.triggered.connect(lambda checked: self.add_message(
            self.activar_jarvis() if checked else self.desactivar_jarvis(), "system"))
        menu.addAction(act_jarvis)

        act_juego = QAction("🎮  Modo juego (y OBS)", self)
        act_juego.setCheckable(True)
        act_juego.triggered.connect(lambda checked: self.add_message(
            self.juego.activar({}) if checked else self.juego.desactivar(), "system"))
        menu.addAction(act_juego)
        act_obs = QAction("📹  Ver el archivo para OBS", self)
        act_obs.triggered.connect(lambda: subprocess.Popen(f'explorer /select,"{PAGINA_OBS}"'))
        menu.addAction(act_obs)

        act_holo = QAction("🔷  Hologramas (cámara)", self)
        act_holo.setCheckable(True)
        act_holo.triggered.connect(lambda checked: self.add_message(self.chat_engine._comando_holograma(
            "abre los hologramas" if checked else "cierra los hologramas") or "🔷 Ya estaban cerrados.", "system"))
        menu.addAction(act_holo)
        act_camara = QAction("📷  Modo cámara (hologramas para tu video)", self)
        act_camara.setCheckable(True)
        act_camara.triggered.connect(lambda checked: self.add_message(self.chat_engine._comando_holograma(
            "modo cámara" if checked else "quita el modo cámara"), "system"))
        menu.addAction(act_camara)

        menu.addSeparator()
        for texto, accion in (
            ("👁️  Describir mi pantalla", self.chat_engine._describir_pantalla_una_vez),
            ("🔬  Vigilar una ventana...", self.open_vision_selector),
            ("⏹️  Detener el lector", lambda: self.add_message(
                self.chat_engine._detener_lector_pantalla(), "system")),
            ("🖼️  Analizar imagen...", self._elegir_imagen),
            ("🎬  Analizar video...", self._elegir_video),
        ):
            act = QAction(texto, self)
            act.triggered.connect(lambda checked=False, f=accion: f())
            menu.addAction(act)
        act_contexto = QAction("🧠  Contexto en imágenes (modelo)", self)
        act_contexto.setCheckable(True)
        act_contexto.triggered.connect(lambda checked: self.add_message(
            self.chat_engine._set_contexto_vision(checked), "system"))
        menu.aboutToShow.connect(lambda: (
            act_contexto.setChecked(self.chat_engine.contexto_vision_activo()),
            act_jarvis.setChecked(self.jarvis_activo),
            act_juego.setChecked(self.juego.activo),
            act_holo.setChecked(self.hologramas.activo()),
            act_camara.setChecked(self.hologramas.activo() and self.hologramas.camara),
            self.act_voz_menu.setChecked(self.voice_engine.is_listening())))
        menu.addAction(act_contexto)
        menu.addSeparator()

        act_voz = QAction("🎤  Escucha por voz", self)
        act_voz.setCheckable(True)
        act_voz.triggered.connect(self._toggle_voz)
        self.act_voz_menu = act_voz
        menu.addAction(act_voz)

        self.btn_modulos.setMenu(menu)

    def _crear_menu_sistema(self):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)

        act_charla = QAction("💬  Modo charla (Ollama)", self)
        act_charla.setCheckable(True)
        act_charla.triggered.connect(self._toggle_modo_charla)
        self.act_charla_menu = act_charla
        menu.addAction(act_charla)

        menu.addSeparator()

        # Submenú de tema
        submenu_tema = menu.addMenu("🎨  Cambiar tema")
        submenu_tema.setStyleSheet(MENU_STYLE)
        act_tema_dark = QAction("🌙  Oscuro", self)
        act_tema_dark.triggered.connect(lambda: self.apply_theme("dark"))
        act_tema_eter = QAction("🔮  Éter", self)
        act_tema_eter.triggered.connect(lambda: self.apply_theme("eter"))
        submenu_tema.addAction(act_tema_dark)
        submenu_tema.addAction(act_tema_eter)

        act_config = QAction("⚙️  Configuración", self)
        act_config.triggered.connect(self.open_settings)
        menu.addAction(act_config)

        menu.addSeparator()

        act_limpiar = QAction("🔄  Limpiar chat", self)
        act_limpiar.triggered.connect(self._limpiar_chat)
        menu.addAction(act_limpiar)

        self.btn_sistema.setMenu(menu)

    def _crear_menu_juegos(self):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_STYLE)
        menu.aboutToShow.connect(lambda: self._llenar_menu_juegos(menu))    # así aparecen los que haga Éter
        self._llenar_menu_juegos(menu)
        self.btn_juegos.setMenu(menu)

    def _llenar_menu_juegos(self, menu):
        menu.clear()
        juegos = self._escanear_juegos()

        if not juegos:
            act_vacio = QAction("(No hay juegos en ui/games/)", self)
            act_vacio.setEnabled(False)
            menu.addAction(act_vacio)
        else:
            for nombre, ruta in juegos:
                act = QAction(nombre, self)
                act.triggered.connect(lambda checked=False, r=ruta: self._abrir_juego(r))
                menu.addAction(act)

    def _escanear_juegos(self):
        """
        Busca archivos .html en ui/games/ y extrae su <title>.
        Devuelve lista de (nombre_mostrado, ruta_absoluta).
        """
        resultado = []
        try:
            base_dir = os.path.dirname(os.path.abspath(__file__))
            games_dir = os.path.join(base_dir, "games")
            if not os.path.isdir(games_dir):
                logger.warning(f"No existe la carpeta: {games_dir}")
                return resultado

            for ruta in sorted(glob.glob(os.path.join(games_dir, "*.html"))):
                nombre_archivo = os.path.basename(ruta)
                titulo = self._leer_titulo_html(ruta)

                if titulo:
                    emoji = "🎮"
                    tl = titulo.lower()
                    if "ajedrez" in tl or "chess" in tl: emoji = "♟️"
                    elif "mario" in tl or "bros" in tl: emoji = "🎮"
                    elif "tetris" in tl: emoji = "🧱"
                    elif "pong" in tl: emoji = "🏓"
                    elif "snake" in tl or "serpiente" in tl: emoji = "🐍"
                    elif "pacman" in tl: emoji = "👾"
                    nombre = f"{emoji}  {titulo}"
                else:
                    nombre_base = os.path.splitext(nombre_archivo)[0]
                    nombre = f"👾  {nombre_base.replace('_',' ').title()}"

                resultado.append((nombre, ruta))
        except Exception as e:
            logger.error(f"Error escaneando juegos: {e}")
        return resultado

    def _leer_titulo_html(self, ruta):
        try:
            with open(ruta, "r", encoding="utf-8", errors="ignore") as f:
                contenido = f.read(2000)
            m = re.search(r"<title[^>]*>(.*?)</title>", contenido,
                          re.IGNORECASE | re.DOTALL)
            if m:
                return m.group(1).strip()
        except Exception as e:
            logger.debug(f"No pude leer título de {ruta}: {e}")
        return None

    def _abrir_juego(self, ruta):
        if not os.path.exists(ruta):
            self.add_message(f"❌ No encontré: `{ruta}`", "system")
            return
        url = QUrl.fromLocalFile(ruta).toString()
        titulo = self._leer_titulo_html(ruta) or os.path.basename(ruta)
        self.chat_area.add_game_iframe(url, height=460, titulo=titulo)
        self.add_message(f"🎮 **Abriendo:** {titulo}", "system")

    def _abrir_juego_en_ventana(self, url, titulo):
        """Abre el juego en una ventana Qt independiente."""
        try:
            ventana = GameWindow(url=url, titulo=titulo, parent=None)
            ventana.show()
            # Guardar referencia para que no se cierre sola por garbage collection
            if not hasattr(self, "_ventanas_juegos"):
                self._ventanas_juegos = []
            self._ventanas_juegos.append(ventana)
            logger.info(f"🎮 Ventana grande abierta: {titulo}")
        except Exception as e:
            logger.error(f"Error abriendo ventana grande: {e}")
            self.add_message(f"❌ Error abriendo ventana: {e}", "system")

    # ============================================================
    # ACCIONES DE MENÚ
    # ============================================================
    def _cambiar_modo(self, modo: OllamaMode):
        self.chat_engine.set_modo(modo)
        self._sincronizar_modo()

        # Avisar en el chat
        nombres = {
            OllamaMode.RAPIDO: ("Rápido", "3 páginas, respuesta corta"),
            OllamaMode.INTELIGENTE: ("Inteligente", "6 páginas"),
            OllamaMode.PROFUNDO: ("Profundo", "mínimo 15 páginas"),
            OllamaMode.CODIGO: ("Código", "responde Qwen Coder, sin buscar en la web"),
        }
        nombre, desc = nombres.get(modo, ("Desconocido", ""))
        self.add_message(f"🎛️ Modo cambiado a: **{nombre}** ({desc})", "system")

    @Slot()
    def _sincronizar_modo(self):
        """Refleja en los menús el modo actual, venga de un clic o de un comando."""
        modo = self.chat_engine.get_modo()
        self.act_rapido.setChecked(modo == OllamaMode.RAPIDO)
        self.act_inteligente.setChecked(modo == OllamaMode.INTELIGENTE)
        self.act_profundo.setChecked(modo == OllamaMode.PROFUNDO)
        self.act_codigo.setChecked(modo == OllamaMode.CODIGO)
        self.act_charla_menu.setChecked(self.chat_engine.modo_charla)

        # Actualizar texto del botón
        iconos = {
            OllamaMode.RAPIDO: "🟢",
            OllamaMode.INTELIGENTE: "🟡",
            OllamaMode.PROFUNDO: "🔴",
            OllamaMode.CODIGO: "💻",
        }
        icono = iconos.get(modo, "🔮")
        self.btn_modos.setText(f"{icono} Modos ▾")

    def _elegir_imagen(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Elige una imagen", "", "Imágenes (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)")
        if ruta:
            self.chat_engine._handle_xray(os.path.normpath(ruta))

    def _elegir_video(self):
        ruta, _ = QFileDialog.getOpenFileName(
            self, "Elige un video", "", "Videos (*.mp4 *.avi *.mov *.mkv *.webm)")
        if ruta:
            aviso = self.chat_engine._handle_video(os.path.normpath(ruta))
            if aviso:
                self.add_message(aviso, "system")

    # ============================================================
    # MODO JARVIS: chat minimizado, escucha + charla + vigilancia de pantalla
    # ============================================================
    jarvis_activo = False

    def activar_jarvis(self):
        if self.jarvis_activo:
            return "🔮 El modo JARVIS ya está activo."
        if self.juego.activo:
            self.juego.desactivar()
        ce = self.chat_engine
        self._antes_de_jarvis = {"voz": self.voice_engine.is_listening(), "charla": ce.modo_charla}
        partes = []
        if not ce.modo_charla:
            msg = ce.toggle_modo_charla(True)
            if not ce.modo_charla:
                partes.append(msg)          # Ollama apagado: sigue sin charla
            self.act_charla_menu.setChecked(ce.modo_charla)
        if not self.voice_engine.is_listening():
            self.voice_engine.start()
        self.voice_engine.reanudar_escucha()
        vigilancia = ce.vigilar_cambios_grandes()
        if vigilancia is not True:
            partes.append(vigilancia)
        self.jarvis_activo = True
        self.jarvis_widget.set_voz(self.voice_engine.estado_actual())
        self.jarvis_widget.mostrar_mensaje("Te escucho. «Éter ayudante» para comandos, «adiós jarvis» para salir.")
        self.jarvis_widget.mostrar()
        QTimer.singleShot(400, self.showMinimized)
        return "\n\n".join(["🔮 **Modo JARVIS activado.** Te escucho y platicamos; di «Éter ayudante» para que solo haga lo que le pides. Veo la pantalla solo si me lo "
                             "pides (`describe mi pantalla`) o si cambia más del 95 %. Para salir: `adiós jarvis`."]
                            + partes)

    def desactivar_jarvis(self):
        if not self.jarvis_activo:
            return "🔮 El modo JARVIS no estaba activo."
        self.jarvis_activo = False
        ce, antes = self.chat_engine, self._antes_de_jarvis
        ce._detener_lector_pantalla()
        if not antes["charla"] and ce.modo_charla:
            ce.toggle_modo_charla(False)
            self.act_charla_menu.setChecked(False)
        if not antes["voz"]:
            self.voice_engine.stop()
        self.jarvis_widget.hide()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        return "🔮 **Modo JARVIS desactivado.** Todo vuelve a como estaba."

    def _toggle_voz(self):
        if self.voice_engine.is_listening():
            self.voice_engine.stop()
            self.add_message("🎤 Escucha por voz **desactivada**", "system")
            self.act_voz_menu.setChecked(False)
        else:
            self.voice_engine.start()
            self.add_message("🎤 Escucha por voz **activada**", "system")
            self.act_voz_menu.setChecked(True)

    def _toggle_modo_charla(self):
        if self.act_charla_menu.isChecked():
            msg = self.chat_engine.toggle_modo_charla(True)
            self.add_message(msg, "system")
        else:
            msg = self.chat_engine.toggle_modo_charla(False)
            self.add_message(msg, "system")

    def _olvidar_conversacion(self):
        self.chat_engine.conversation.limpiar_historial_codigo()
        self.chat_engine.contexto.olvidar()

    def _limpiar_chat(self):
        self.chat_area.clear_chat()
        self._olvidar_conversacion()
        self.add_message("🔄 Chat limpiado.", "system")

    # ============================================================
    # RESTO (idéntico a v2.1 pero ajustado)
    # ============================================================
    def setup_connections(self):
        self.send_button.clicked.connect(self.send_message)
        self.input_field.returnPressed.connect(self.send_message)
        # La barra se crea después que ChatEngine, por eso se conecta aquí
        self.chat_engine.signal_thinking_on.connect(self.thinking_bar.activar)
        self.chat_engine.signal_thinking_off.connect(self.thinking_bar.desactivar)
        self.chat_engine.signal_modo.connect(self._sincronizar_modo)

    def apply_theme(self, theme_key):
        if theme_key not in self.THEMES:
            return
        self.current_theme = theme_key
        theme = self.THEMES[theme_key]

        self.central.setStyleSheet(f"""
            QWidget#chatWindow {{
                background: {theme["bg"]};
                border-radius: 16px;
                border: 1px solid {theme["border"]};
            }}
        """)
        self.header.setStyleSheet(f"""
            QFrame#header {{
                background-color: {theme["bg_header"]};
                border-bottom: 1px solid {theme["border"]};
                border-radius: 16px 16px 0 0;
            }}
        """)
        self.title.setStyleSheet(f"color: {theme['text']}; font-size: 18px;")
        self.title.setText(f'🔮 <span style="color: {theme["accent"]}; font-weight: 600;">ÉTER</span>')
        self.status_label.setStyleSheet(f"color: {theme['accent']}; font-size: 12px;")

        self.input_frame.setStyleSheet(f"""
            QFrame#inputArea {{
                background-color: {theme["bg_input"]};
                border-top: 1px solid {theme["border"]};
                border-radius: 0 0 16px 16px;
            }}
        """)
        self.input_field.setStyleSheet(f"""
            QPlainTextEdit#inputField {{
                background-color: {theme["input_bg"]};
                border: 1px solid {theme["input_border"]};
                border-radius: 10px;
                padding: 10px 14px;
                color: {theme["text"]};
                font-size: 14px;
            }}
            QPlainTextEdit#inputField:focus {{ border-color: {theme["accent"]}; }}
            QPlainTextEdit#inputField::placeholder {{
                color: {theme["text_secondary"]};
                font-style: italic;
            }}
        """)
        self.send_button.setStyleSheet(f"""
            QPushButton#sendButton {{
                background-color: {theme["button_bg"]};
                border: none; border-radius: 10px; padding: 0 20px;
                color: white; font-size: 14px; font-weight: 600;
            }}
            QPushButton#sendButton:hover {{ background-color: {theme["button_hover"]}; }}
            QPushButton#sendButton:pressed {{ background-color: {theme["button_pressed"]}; }}
        """)

        self.current_theme_data = theme

        if hasattr(self, "chat_area"):
            theme_math = {
                "bg": theme["bg"], "text": theme["text"],
                "user_bg": theme["user_bg"], "eter_bg": theme["eter_bg"],
                "system_bg": theme["system_bg"], "system_border": theme["system_border"],
                "error_bg": theme["error_bg"], "error_border": theme["error_border"],
                "border_color1": theme["border_color1"],
                "border_color2": theme["border_color2"],
                "scrollbar": theme["scrollbar"],
            }
            self.chat_area.actualizar_tema(theme_math)

        logger.info(f"Tema aplicado: {theme['name']}")

    @Slot(str, str)
    def add_message(self, text, sender):
        html = usuario_a_html(text) if sender == "user" else texto_a_html(text)
        self.chat_area.add_message(html, sender)
        self.chat_engine.add_to_history(text, sender)
        self.juego.mensaje(texto_para_voz(text) if sender == "eter" else text, sender)

        if sender == "eter" and "Déjame pensar" not in text and "Estoy pensando" not in text:
            self.hologramas.decir(texto_para_voz(text))
            if self.voice_engine.is_listening():
                self.voice_engine.leer_respuesta(texto_para_voz(text))
                logger.info("🔊 [TTS] Leyendo respuesta de Éter en voz alta.")
                # Mientras habla no escucha; al terminar vuelve sola
                self.voice_engine.reanudar_escucha()
            if self.jarvis_activo:
                self.jarvis_widget.mostrar_mensaje(texto_para_voz(text))

    @Slot()
    def _parar_encargo(self):
        """«Éter, para» a mitad de un encargo. Si solo estaba leyendo una pregunta suya, nada más se calla."""
        agente = self.chat_engine.agente
        if agente.activo and not agente.esperando:
            agente.cancelar()
            self.add_message("🛑 Va, paro en cuanto acabe este paso.", "system")

    @Slot(str)
    def _procesar_texto_de_voz(self, text):
        logger.info(f"🎤 [VOZ → Input] '{text}'")
        if self.jarvis_activo:
            self.jarvis_widget.mostrar_mensaje(f"🎤 {text}")
        self.input_field.setText(text)
        QTimer.singleShot(120, self.send_message)

    def launch_mario(self):
        """Compatibilidad con la firma vieja."""
        self._abrir_juego_por_nombre("super_juego_bros.html")

    def _abrir_juego_por_nombre(self, nombre):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        ruta = os.path.join(base_dir, "games", nombre)
        if os.path.exists(ruta):
            self._abrir_juego(ruta)
        else:
            self.add_message(f"❌ No encontré `{nombre}` en ui/games/", "system")

    def open_vision_selector(self):
        logger.info("ChatWindow: abriendo selector de ventanas...")
        try:
            ventanas = self.chat_engine.vision.ventanas_disponibles()
        except Exception as e:
            logger.error(f"Error obteniendo ventanas: {e}")
            ventanas = []

        if not ventanas:
            self.add_message("⚠️ No detecté ventanas. Uso pantalla completa.", "system")
            self.chat_engine.iniciar_lector_con_ventana(None)
            return

        dialog = VisionWindowSelector(ventanas, parent=self)
        dialog.ventana_elegida.connect(self._on_ventana_vision_elegida)
        dialog.exec()

    def _on_ventana_vision_elegida(self, titulo):
        if not titulo:
            self.add_message("🖥️ **Pantalla completa** seleccionada.", "system")
        else:
            self.add_message(f"🪟 Ventana seleccionada: **{titulo}**", "system")
        self.chat_engine.iniciar_lector_con_ventana(titulo)

    def open_settings(self):
        from ui.settings_dialog import SettingsDialog
        dialog = SettingsDialog(voice_engine=self.voice_engine, parent=self)
        dialog.exec()

    def _check_thinking_timeout(self):
        if self.thinking_bar.activo:
            logger.warning("Timeout de pensamiento: desactivando barra de seguridad.")
            self.thinking_bar.desactivar()
            self.set_status("conectado")

    def send_message(self):
        text = self.input_field.text().strip()
        if not text:
            return

        if self.voice_engine.is_listening():
            self.voice_engine.detener_lectura()
            self.voice_engine.pausar_escucha()

        self.input_field.clear()
        self.add_message(text, "user")
        self.set_status("procesando")
        self.thinking_bar.activar()


        response = self.chat_engine.process_command(text)

        if response is not None:    # ya respondió: la escucha vuelve (mientras habla sigue en pausa)
            self.voice_engine.reanudar_escucha()

        if response in ("__JARVIS_ON__", "__JARVIS_OFF__"):
            self.thinking_bar.desactivar()
            self.set_status("conectado")
            self.add_message(self.activar_jarvis() if response == "__JARVIS_ON__"
                             else self.desactivar_jarvis(), "eter")
            return

        if response == "__OPEN_VISION_SELECTOR__":
            self.thinking_bar.desactivar()
            self.set_status("conectado")
            self.open_vision_selector()
            self.input_field.setFocus()
            return

        if response is None:
            # La respuesta llegará después; si solo llegan avisos, la pausa se suelta en 2 min
            QTimer.singleShot(600000, self._check_thinking_timeout)
            self.input_field.setFocus()
            return

        if response == "__CLEAR__":
            self.chat_area.clear_chat()
            self._olvidar_conversacion()
            self.set_status("conectado")
            self.thinking_bar.desactivar()
            self.input_field.setFocus()
            return
        elif response == "THEME_DARK":
            self.apply_theme("dark")
            self.add_message("🎨 Tema cambiado a **Oscuro**", "system")
            self.set_status("conectado")
            self.thinking_bar.desactivar()
            self.input_field.setFocus()
            return
        elif response == "THEME_ETER":
            self.apply_theme("eter")
            self.add_message("🎨 Tema cambiado a **Éter**", "system")
            self.set_status("conectado")
            self.thinking_bar.desactivar()
            self.input_field.setFocus()
            return

        self.thinking_bar.desactivar()
        self.add_message(response, "eter")
        self.set_status("conectado")
        self.input_field.setFocus()

    @Slot(str)
    def set_status(self, status):
        theme = self.current_theme_data if hasattr(self, 'current_theme_data') else self.THEMES["dark"]
        accent = theme["accent"]
        status_map = {
            "conectado": {"text": "● Conectado", "color": accent},
            "procesando": {"text": "◉ Procesando...", "color": "#ffaa00"},
            "buscando": {"text": "◉ Buscando...", "color": "#00ccff"},
            "error": {"text": "● Error", "color": "#ff4444"}
        }
        if status.startswith("◉"):      # progreso: se muestra tal cual
            info = {"text": status, "color": "#ffaa00"}
        else:
            info = status_map.get(status, status_map["conectado"])
        self.status_label.setText(info["text"])
        self.status_label.setStyleSheet(f"color: {info['color']}; font-size: 12px;")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        elif event.key() == Qt.Key.Key_Return and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.send_message()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_pos = event.globalPosition().toPoint()
            self.dragging = True
            event.accept()

    def mouseMoveEvent(self, event):
        if hasattr(self, 'dragging') and self.dragging:
            delta = event.globalPosition().toPoint() - self.drag_pos
            self.move(self.pos() + delta)
            self.drag_pos = event.globalPosition().toPoint()
            event.accept()

    def mouseReleaseEvent(self, event):
        if hasattr(self, 'dragging'):
            self.dragging = False
            event.accept()