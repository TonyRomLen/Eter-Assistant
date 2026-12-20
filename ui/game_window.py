"""
Ventana independiente para abrir juegos en grande.
"""

import os

from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel
from PySide6.QtCore import Qt, QUrl
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings

from utils.logger import logger


class GameWindow(QMainWindow):
    """Ventana independiente con un QWebEngineView para jugar cómodo."""

    def __init__(self, url: str, titulo: str = "Juego", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"🎮 {titulo}")
        self.resize(1100, 800)
        self.setStyleSheet("QMainWindow { background-color: #0A0A0F; }")

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Barra superior
        topbar = QWidget()
        topbar.setFixedHeight(40)
        topbar.setStyleSheet("background: #1a1a2e; border-bottom: 1px solid rgba(108,99,255,0.2);")
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(12, 0, 8, 0)

        label = QLabel(f"🎮  {titulo}")
        label.setStyleSheet("color: #e0e0e0; font-weight: 600; font-size: 13px;")

        btn_fullscreen = QPushButton("⛶ Pantalla completa")
        btn_fullscreen.setFixedHeight(28)
        btn_fullscreen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_fullscreen.setStyleSheet("""
            QPushButton {
                background: rgba(108,99,255,0.15);
                border: 1px solid rgba(108,99,255,0.3);
                border-radius: 6px;
                color: #e0e0e0;
                padding: 0 12px;
                font-size: 12px;
            }
            QPushButton:hover { background: rgba(108,99,255,0.3); }
        """)
        btn_fullscreen.clicked.connect(self._toggle_fullscreen)

        btn_close = QPushButton("✕ Cerrar")
        btn_close.setFixedHeight(28)
        btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_close.setStyleSheet("""
            QPushButton {
                background: rgba(255,50,50,0.15);
                border: 1px solid rgba(255,50,50,0.3);
                border-radius: 6px;
                color: #ff8888;
                padding: 0 12px;
                font-size: 12px;
            }
            QPushButton:hover { background: rgba(255,50,50,0.3); }
        """)
        btn_close.clicked.connect(self.close)

        topbar_layout.addWidget(label)
        topbar_layout.addStretch()
        topbar_layout.addWidget(btn_fullscreen)
        topbar_layout.addWidget(btn_close)

        # QWebEngineView
        self.view = QWebEngineView()
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)

        self.view.setUrl(QUrl(url))

        layout.addWidget(topbar)
        layout.addWidget(self.view, 1)

        logger.info(f"GameWindow creada: {titulo} → {url}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
        else:
            super().keyPressEvent(event)