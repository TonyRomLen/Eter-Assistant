"""
Diálogo con botones para elegir qué ventana leer con el lector de pantalla.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QFrame, QLineEdit, QGraphicsDropShadowEffect
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from utils.logger import logger


class VisionWindowSelector(QDialog):
    """
    Diálogo que muestra una lista de ventanas como botones.
    El usuario elige una y se emite la señal `ventana_elegida(titulo)`.
    """

    ventana_elegida = Signal(str)  # título de la ventana elegida o "" para pantalla completa

    def __init__(self, ventanas, parent=None):
        super().__init__(parent)
        self.ventanas = ventanas
        self.setWindowTitle("🔬 Elegir ventana para analizar")
        self.setFixedSize(560, 600)
        self.setStyleSheet("""
            QDialog {
                background-color: #0A0A0F;
                color: #e0e0e0;
            }
            QLabel#titulo {
                color: #e0e0e0;
                font-size: 16px;
                font-weight: 600;
                padding: 4px;
            }
            QLabel#subtitulo {
                color: #888;
                font-size: 12px;
                padding: 2px 4px 8px 4px;
            }
            QLineEdit#buscar {
                background: rgba(255,255,255,0.05);
                border: 1px solid rgba(255,255,255,0.1);
                border-radius: 8px;
                padding: 8px 12px;
                color: #e0e0e0;
                font-size: 13px;
            }
            QLineEdit#buscar:focus {
                border-color: #6c63ff;
            }
            QScrollArea {
                background: transparent;
                border: none;
            }
            QWidget#contenedor {
                background: transparent;
            }
            QPushButton#ventanaBtn {
                background: rgba(108, 99, 255, 0.12);
                border: 1px solid rgba(108, 99, 255, 0.25);
                border-radius: 10px;
                padding: 10px 14px;
                color: #e0e0e0;
                font-size: 12px;
                text-align: left;
            }
            QPushButton#ventanaBtn:hover {
                background: rgba(108, 99, 255, 0.28);
                border-color: rgba(108, 99, 255, 0.5);
            }
            QPushButton#ventanaBtn:pressed {
                background: rgba(108, 99, 255, 0.4);
            }
            QPushButton#pantallaCompletaBtn {
                background: rgba(0, 200, 255, 0.15);
                border: 1px solid rgba(0, 200, 255, 0.35);
                border-radius: 10px;
                padding: 12px 16px;
                color: #66ddff;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton#pantallaCompletaBtn:hover {
                background: rgba(0, 200, 255, 0.3);
                border-color: rgba(0, 200, 255, 0.6);
            }
            QPushButton#cancelarBtn {
                background: rgba(255, 255, 255, 0.05);
                border: 1px solid rgba(255, 255, 255, 0.1);
                border-radius: 10px;
                padding: 10px 16px;
                color: #aaa;
                font-size: 12px;
            }
            QPushButton#cancelarBtn:hover {
                background: rgba(255, 50, 50, 0.15);
                border-color: rgba(255, 50, 50, 0.3);
                color: #ff6666;
            }
            QScrollBar:vertical {
                background: rgba(255,255,255,0.03);
                width: 8px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: rgba(108, 99, 255, 0.4);
                border-radius: 4px;
                min-height: 30px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(108, 99, 255, 0.6);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self._construir_ui()
        self._filtrar("")

    def _construir_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        # Título
        titulo = QLabel("🔬 ¿Qué ventana quieres analizar?")
        titulo.setObjectName("titulo")
        layout.addWidget(titulo)

        # Subtítulo
        sub = QLabel(f"Detecté {len(self.ventanas)} ventana(s). Elige una o analiza toda la pantalla.")
        sub.setObjectName("subtitulo")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        # Botón pantalla completa
        btn_full = QPushButton("🖥️  Pantalla completa")
        btn_full.setObjectName("pantallaCompletaBtn")
        btn_full.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_full.clicked.connect(self._on_pantalla_completa)
        layout.addWidget(btn_full)

        # Separador
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(255,255,255,0.08);")
        layout.addWidget(sep)

        # Buscador
        self.input_buscar = QLineEdit()
        self.input_buscar.setObjectName("buscar")
        self.input_buscar.setPlaceholderText("🔍 Buscar ventana por nombre...")
        self.input_buscar.textChanged.connect(self._filtrar)
        layout.addWidget(self.input_buscar)

        # Contenedor scrollable de ventanas
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.contenedor = QWidget()
        self.contenedor.setObjectName("contenedor")
        self.contenedor_layout = QVBoxLayout(self.contenedor)
        self.contenedor_layout.setContentsMargins(0, 0, 0, 0)
        self.contenedor_layout.setSpacing(6)
        self.contenedor_layout.addStretch()

        self.scroll.setWidget(self.contenedor)
        layout.addWidget(self.scroll, 1)

        # Botón cancelar
        btn_cancelar = QPushButton("✕ Cancelar")
        btn_cancelar.setObjectName("cancelarBtn")
        btn_cancelar.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancelar.clicked.connect(self.reject)
        layout.addWidget(btn_cancelar)

    def _limpiar_botones(self):
        """Elimina los botones existentes del layout (excepto el stretch final)."""
        while self.contenedor_layout.count() > 1:
            item = self.contenedor_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _filtrar(self, texto):
        """Filtra las ventanas según el texto de búsqueda."""
        self._limpiar_botones()

        texto = texto.lower().strip()
        ventanas_filtradas = [
            v for v in self.ventanas
            if not texto or texto in v.lower()
        ]

        if not ventanas_filtradas:
            label = QLabel("No hay ventanas que coincidan.")
            label.setStyleSheet("color: #666; font-size: 12px; padding: 12px;")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.contenedor_layout.insertWidget(0, label)
            return

        # Insertar botones ANTES del stretch
        for i, titulo in enumerate(ventanas_filtradas):
            btn = QPushButton(self._formatear_titulo(titulo))
            btn.setObjectName("ventanaBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(titulo)
            btn.clicked.connect(lambda checked=False, t=titulo: self._on_ventana_elegida(t))
            self.contenedor_layout.insertWidget(i, btn)

    def _formatear_titulo(self, titulo):
        """Formatea el título para que se vea bonito en el botón."""
        titulo_mostrar = titulo.strip()

        # Emojis según contenido
        emoji = "🪟"
        tl = titulo_mostrar.lower()
        if "chrome" in tl or "edge" in tl or "firefox" in tl or "brave" in tl:
            emoji = "🌐"
        elif "code" in tl or "vscode" in tl or "pycharm" in tl or "sublime" in tl:
            emoji = "💻"
        elif "terminal" in tl or "cmd" in tl or "powershell" in tl:
            emoji = "⌨️"
        elif "explorer" in tl or "carpeta" in tl or "archivos" in tl:
            emoji = "📁"
        elif "youtube" in tl or "video" in tl:
            emoji = "🎬"
        elif "musica" in tl or "spotify" in tl:
            emoji = "🎵"
        elif "word" in tl or "docs" in tl or "notepad" in tl:
            emoji = "📝"
        elif "excel" in tl or "sheet" in tl:
            emoji = "📊"
        elif "eter" in tl or "éter" in tl:
            emoji = "🔮"
        elif "deepseek" in tl or "chatgpt" in tl or "claude" in tl or "gemini" in tl:
            emoji = "🤖"

        # Acortar si es muy largo
        max_len = 60
        if len(titulo_mostrar) > max_len:
            titulo_mostrar = titulo_mostrar[:max_len - 3] + "..."

        return f"{emoji}  {titulo_mostrar}"

    def _on_ventana_elegida(self, titulo):
        logger.info(f"Selector de visión: ventana elegida → '{titulo}'")
        self.ventana_elegida.emit(titulo)
        self.accept()

    def _on_pantalla_completa(self):
        logger.info("Selector de visión: pantalla completa")
        self.ventana_elegida.emit("")  # cadena vacía = pantalla completa
        self.accept()