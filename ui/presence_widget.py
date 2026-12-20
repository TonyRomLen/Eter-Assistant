"""
Widget de Presencia de Éter - Estilo JARVIS
Con efecto holográfico, partículas y transiciones de color.
Funcional: botones conectados al ChatWindow.
"""

import sys
import os
import math
import random
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QApplication
)
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont,
    QLinearGradient, QRadialGradient
)

from utils.logger import logger

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False
    print("NumPy no instalado. Las partículas serán limitadas.")


class Particle:
    def __init__(self, x, y, radius):
        self.x = x
        self.y = y
        self.radius = radius
        self.angle = random.uniform(0, 2 * math.pi)
        self.speed = random.uniform(0.01, 0.03)
        self.orbit_radius = random.uniform(20, 60)
        self.alpha = random.uniform(50, 200)
        self.size = random.uniform(1, 3)
        self.pulse = random.uniform(0, 2 * math.pi)
        self.pulse_speed = random.uniform(0.02, 0.05)

    def update(self):
        self.angle += self.speed
        self.pulse += self.pulse_speed
        self.alpha = 100 + 80 * math.sin(self.pulse)

    def get_position(self, center_x, center_y):
        x = center_x + self.orbit_radius * math.cos(self.angle)
        y = center_y + self.orbit_radius * math.sin(self.angle)
        return (x, y)


class EterCore(QWidget):
    """Núcleo de procesamiento animado estilo JARVIS."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(120, 120)

        self.progress = 0
        self.state = "idle"
        self.scan_offset = 0
        self.glow_intensity = 0
        self.pulse_radius = 0
        self.pulse_alpha = 0

        self.particles = []
        for _ in range(30):
            self.particles.append(Particle(0, 0, 0))

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_animation)
        self.timer.start(30)

    def set_state(self, state):
        self.state = state
        self.progress = 0
        self.pulse_radius = 0
        self.pulse_alpha = 255

    def update_animation(self):
        self.progress += 1
        if self.progress > 100:
            self.progress = 0

        self.scan_offset += 2
        if self.scan_offset > 100:
            self.scan_offset = 0

        for p in self.particles:
            p.update()

        if self.pulse_alpha > 0:
            self.pulse_alpha -= 3
            self.pulse_radius += 2

        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        center = self.rect().center()
        radius = min(self.width(), self.height()) // 2 - 8

        bg_radius = radius + 10
        bg_gradient = QRadialGradient(center, bg_radius)
        bg_gradient.setColorAt(0, QColor(10, 10, 30, 50))
        bg_gradient.setColorAt(1, QColor(0, 0, 10, 20))
        painter.setBrush(QBrush(bg_gradient))
        painter.setPen(QPen(QColor(0, 102, 255, 30), 1))
        painter.drawEllipse(center, bg_radius, bg_radius)

        for i in range(3):
            ring_radius = radius - 5 + i * 10 + (self.progress % 20) * 0.5
            alpha = 60 - i * 15
            color = QColor(0, 102, 255, alpha)
            painter.setPen(QPen(color, 1.5))
            painter.drawEllipse(center, ring_radius, ring_radius)

        colors = {
            "idle": (0, 80, 200, 40),
            "listening": (0, 102, 255, 180),
            "thinking": (0, 255, 100, 200),
            "processing": (0, 200, 150, 200),
            "executing": (255, 50, 50, 220)
        }

        base_color = colors.get(self.state, colors["idle"])
        r, g, b, a = base_color

        glow = 80 + 40 * math.sin(self.progress * 0.05)

        gradient = QRadialGradient(center, radius)

        if self.state == "idle":
            gradient.setColorAt(0, QColor(0, 80, 200, 30))
            gradient.setColorAt(1, QColor(0, 50, 150, 10))
        elif self.state == "listening":
            gradient.setColorAt(0, QColor(0, 150, 255, 200))
            gradient.setColorAt(0.5, QColor(0, 100, 255, 120))
            gradient.setColorAt(1, QColor(0, 50, 200, 50))
        elif self.state == "thinking":
            gradient.setColorAt(0, QColor(0, 255, 100, 200))
            gradient.setColorAt(0.5, QColor(0, 200, 150, 120))
            gradient.setColorAt(1, QColor(0, 100, 200, 50))
        elif self.state == "processing":
            gradient.setColorAt(0, QColor(0, 220, 180, 200))
            gradient.setColorAt(0.5, QColor(0, 180, 200, 120))
            gradient.setColorAt(1, QColor(0, 100, 220, 50))
        elif self.state == "executing":
            gradient.setColorAt(0, QColor(255, 50, 50, 220))
            gradient.setColorAt(0.5, QColor(200, 30, 30, 140))
            gradient.setColorAt(1, QColor(150, 20, 20, 60))

        painter.setBrush(QBrush(gradient))
        painter.setPen(QPen(QColor(r, g, b, 80), 2))
        painter.drawEllipse(center, radius, radius)

        if self.state != "idle":
            scan_y = self.scan_offset / 100.0 * 2 * radius - radius
            for i in range(3):
                y_pos = scan_y + i * 25
                if -radius < y_pos < radius:
                    alpha = 60 - i * 15
                    color = QColor(r, g, b, alpha)
                    painter.setPen(QPen(color, 1))
                    x_offset = math.sqrt(radius**2 - y_pos**2)
                    painter.drawLine(
                        int(center.x() - x_offset),
                        int(center.y() + y_pos),
                        int(center.x() + x_offset),
                        int(center.y() + y_pos)
                    )

        for p in self.particles:
            x, y = p.get_position(center.x(), center.y())
            color = QColor(r, g, b, int(p.alpha * 0.6))
            painter.setPen(QPen(color, 1))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(x, y), p.size, p.size)

        if self.state == "executing" and self.pulse_alpha > 0:
            pulse_gradient = QRadialGradient(center, self.pulse_radius)
            pulse_gradient.setColorAt(0, QColor(255, 50, 50, int(self.pulse_alpha * 0.3)))
            pulse_gradient.setColorAt(1, QColor(255, 50, 50, 0))
            painter.setBrush(QBrush(pulse_gradient))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, self.pulse_radius, self.pulse_radius)

        painter.setPen(QColor(255, 255, 255, 200))
        font = QFont("Segoe UI", 9)
        font.setBold(True)
        painter.setFont(font)

        status_texts = {
            "idle": "●",
            "listening": "ESCUCHANDO",
            "thinking": "PENSANDO",
            "processing": "PROCESANDO",
            "executing": "⚡"
        }
        text = status_texts.get(self.state, "●")
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)

        painter.setPen(QColor(200, 200, 200, 180))
        font = QFont("Segoe UI", 7)
        painter.setFont(font)

        state_texts = {
            "idle": "Esperando",
            "listening": "🎤 Escuchando",
            "thinking": "🧠 Procesando...",
            "processing": "⚙️ Calculando",
            "executing": "⚡ Ejecutando"
        }
        subtext = state_texts.get(self.state, "")
        painter.drawText(
            self.rect().adjusted(0, 22, 0, 0),
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom,
            subtext
        )

        if self.state != "idle":
            glow_gradient = QRadialGradient(center, radius + 20)
            glow_gradient.setColorAt(0, QColor(r, g, b, int(glow * 0.1)))
            glow_gradient.setColorAt(1, QColor(r, g, b, 0))
            painter.setBrush(QBrush(glow_gradient))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, radius + 20, radius + 20)


class PresenceWidget(QWidget):
    """Widget de presencia completa de Éter - Estilo JARVIS funcional."""

    def __init__(self, parent_window=None):
        super().__init__(parent_window)

        self.parent_window = parent_window

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(460, 260)

        screen = QApplication.primaryScreen().geometry()
        x = (screen.width() - 460) // 2
        y = int(screen.height() * 0.22)
        self.move(x, y)

        self.is_visible = False
        self.auto_hide_timer = QTimer()
        self.auto_hide_timer.setSingleShot(True)
        self.auto_hide_timer.timeout.connect(self.hide_presence)

        self.setup_ui()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(30, 25, 30, 25)
        main_layout.setSpacing(14)

        self.frame = QFrame()
        self.frame.setObjectName("presenceFrame")
        self.frame.setStyleSheet("""
            QFrame#presenceFrame {
                background-color: rgba(5, 5, 15, 0.85);
                border: 1px solid rgba(0, 102, 255, 0.25);
                border-radius: 24px;
            }
        """)

        frame_layout = QVBoxLayout(self.frame)
        frame_layout.setContentsMargins(28, 22, 28, 22)
        frame_layout.setSpacing(12)

        header_layout = QHBoxLayout()

        title = QLabel("🔮 ÉTER")
        title.setStyleSheet("""
            font-size: 22px;
            font-weight: 700;
            color: #d0d0e0;
            letter-spacing: 2px;
        """)

        self.status_badge = QLabel("● Conectado")
        self.status_badge.setStyleSheet("""
            font-size: 11px;
            color: #0066FF;
            background-color: rgba(0, 102, 255, 0.15);
            padding: 4px 14px;
            border-radius: 14px;
            border: 1px solid rgba(0, 102, 255, 0.15);
        """)

        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self.status_badge)

        self.core = EterCore(self)

        self.message_label = QLabel("¿Cómo puedo ayudarte?")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setStyleSheet("""
            font-size: 17px;
            color: #a0a0c0;
            font-weight: 300;
            letter-spacing: 0.5px;
        """)

        status_line = QFrame()
        status_line.setFixedHeight(2)
        status_line.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(0,102,255,0),
                    stop:0.5 rgba(0,102,255,0.5),
                    stop:1 rgba(0,102,255,0)
                );
                border-radius: 1px;
            }
        """)

        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(12)

        btn_chat = QPushButton("💬 Chat")
        btn_chat.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 102, 255, 0.12);
                border: 1px solid rgba(0, 102, 255, 0.2);
                border-radius: 10px;
                padding: 7px 18px;
                color: #a0a0c0;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: rgba(0, 102, 255, 0.25);
                border-color: rgba(0, 102, 255, 0.4);
            }
        """)
        btn_chat.clicked.connect(self.open_chat)

        btn_voice = QPushButton("🎤 Voz")
        btn_voice.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 102, 255, 0.12);
                border: 1px solid rgba(0, 102, 255, 0.2);
                border-radius: 10px;
                padding: 7px 18px;
                color: #a0a0c0;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: rgba(0, 102, 255, 0.25);
                border-color: rgba(0, 102, 255, 0.4);
            }
        """)
        btn_voice.clicked.connect(self.toggle_voice)

        btn_config = QPushButton("⚙️ Config")
        btn_config.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 102, 255, 0.12);
                border: 1px solid rgba(0, 102, 255, 0.2);
                border-radius: 10px;
                padding: 7px 18px;
                color: #a0a0c0;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: rgba(0, 102, 255, 0.25);
                border-color: rgba(0, 102, 255, 0.4);
            }
        """)
        btn_config.clicked.connect(self.open_config)

        buttons_layout.addStretch()
        buttons_layout.addWidget(btn_chat)
        buttons_layout.addWidget(btn_voice)
        buttons_layout.addWidget(btn_config)
        buttons_layout.addStretch()

        frame_layout.addLayout(header_layout)
        frame_layout.addWidget(self.core, alignment=Qt.AlignmentFlag.AlignCenter)
        frame_layout.addWidget(self.message_label)
        frame_layout.addWidget(status_line)
        frame_layout.addLayout(buttons_layout)

        main_layout.addWidget(self.frame)

        self.setWindowOpacity(0)

    def show_presence(self, message="¿Cómo puedo ayudarte?"):
        self.message_label.setText(message)
        self.core.set_state("listening")
        self.status_badge.setText("● Atento")

        self.show()
        self.is_visible = True

        self.anim = QPropertyAnimation(self, b"windowOpacity")
        self.anim.setDuration(400)
        self.anim.setStartValue(0)
        self.anim.setEndValue(0.95)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.start()

        self.auto_hide_timer.start(10000)

    def hide_presence(self):
        if not self.is_visible:
            return

        self.anim = QPropertyAnimation(self, b"windowOpacity")
        self.anim.setDuration(300)
        self.anim.setStartValue(self.windowOpacity())
        self.anim.setEndValue(0)
        self.anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self.anim.finished.connect(lambda: self.hide())
        self.anim.start()

        self.is_visible = False
        self.core.set_state("idle")
        self.status_badge.setText("● Inactivo")

    def actualizar_estado(self, estado: str, mensaje: str = None):
        if hasattr(self, 'core'):
            self.core.set_state(estado)
        if mensaje and hasattr(self, 'message_label'):
            self.message_label.setText(mensaje)
        if hasattr(self, 'auto_hide_timer'):
            self.auto_hide_timer.start(10000)

    def open_chat(self):
        self.hide_presence()
        if self.parent_window:
            self.parent_window.showNormal()
            self.parent_window.raise_()
            self.parent_window.activateWindow()
            if hasattr(self.parent_window, 'input_field'):
                self.parent_window.input_field.setFocus()

    def toggle_voice(self):
        if not self.parent_window:
            return
        if not hasattr(self.parent_window, 'voice_engine'):
            return

        ve = self.parent_window.voice_engine
        if ve.is_listening():
            ve.stop()
            if hasattr(self.parent_window, 'add_message'):
                self.parent_window.add_message("🎤 Escucha por voz **desactivada**", "system")
            self.status_badge.setText("● Voz OFF")
        else:
            ve.start()
            if hasattr(self.parent_window, 'add_message'):
                self.parent_window.add_message("🎤 Escucha por voz **activada**", "system")
            self.status_badge.setText("● Escuchando")

    def open_config(self):
        if not self.parent_window:
            return
        from ui.settings_dialog import SettingsDialog
        dialog = SettingsDialog(
            voice_engine=getattr(self.parent_window, 'voice_engine', None),
            parent=self.parent_window
        )
        dialog.exec()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide_presence()
        elif event.key() == Qt.Key.Key_Return:
            self.hide_presence()
            if self.parent_window:
                self.parent_window.show()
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