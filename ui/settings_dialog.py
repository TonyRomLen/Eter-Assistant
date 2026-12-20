"""
Diálogo de configuración de Éter.
Permite cambiar voz TTS, velocidad y otras opciones.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSlider, QGroupBox, QFormLayout, QSpinBox,
    QDialogButtonBox
)
from PySide6.QtCore import Qt, QTimer

from modules.memory_db import MemoryDB
from utils.logger import logger


# Voces disponibles de edge-tts (español)
VOCES_EDGE = [
    ("es-MX-DaliaNeural", "🇲🇽 Dalia (México, femenina)"),
    ("es-MX-JorgeNeural", "🇲🇽 Jorge (México, masculina)"),
    ("es-ES-ElviraNeural", "🇪🇸 Elvira (España, femenina)"),
    ("es-ES-AlvaroNeural", "🇪🇸 Álvaro (España, masculina)"),
    ("es-AR-ElenaNeural", "🇦🇷 Elena (Argentina, femenina)"),
    ("es-AR-TomasNeural", "🇦🇷 Tomás (Argentina, masculina)"),
    ("es-CO-SalomeNeural", "🇨🇴 Salomé (Colombia, femenina)"),
    ("es-CO-GonzaloNeural", "🇨🇴 Gonzalo (Colombia, masculina)"),
    ("es-CL-CatalinaNeural", "🇨🇱 Catalina (Chile, femenina)"),
    ("es-CL-LorenzoNeural", "🇨🇱 Lorenzo (Chile, masculina)"),
    ("es-PE-CamilaNeural", "🇵🇪 Camila (Perú, femenina)"),
    ("es-PE-AlexNeural", "🇵🇪 Alex (Perú, masculina)"),
    ("es-US-PalomaNeural", "🇺🇸 Paloma (USA, español, femenina)"),
    ("es-US-AlonsoNeural", "🇺🇸 Alonso (USA, español, masculina)"),
]


class SettingsDialog(QDialog):
    """Diálogo de configuración con selector de voz."""

    def __init__(self, voice_engine=None, parent=None):
        super().__init__(parent)
        self.voice_engine = voice_engine
        self.db = MemoryDB()

        self.setWindowTitle("Configuración de Éter")
        self.setFixedSize(480, 400)
        self.setStyleSheet("""
            QDialog {
                background-color: #0A0A0F;
                color: #e0e0e0;
            }
            QLabel {
                color: #e0e0e0;
                font-size: 13px;
            }
            QGroupBox {
                color: #6c63ff;
                border: 1px solid rgba(108,99,255,0.2);
                border-radius: 10px;
                margin-top: 12px;
                padding-top: 12px;
                font-size: 13px;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
            }
            QComboBox {
                background: rgba(255,255,255,0.05);
                border: 1px solid rgba(255,255,255,0.1);
                border-radius: 8px;
                padding: 6px 10px;
                color: #e0e0e0;
                font-size: 12px;
                min-height: 22px;
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView {
                background: #1a1a2e;
                color: #e0e0e0;
                border: 1px solid rgba(108,99,255,0.3);
                selection-background-color: rgba(108,99,255,0.3);
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: rgba(255,255,255,0.1);
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #6c63ff;
                width: 16px;
                margin: -5px 0;
                border-radius: 8px;
            }
            QSlider::sub-page:horizontal {
                background: #6c63ff;
                border-radius: 3px;
            }
            QPushButton {
                background-color: #6c63ff;
                border: none;
                border-radius: 8px;
                padding: 8px 16px;
                color: white;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #5a52d5;
            }
            QPushButton#testBtn {
                background-color: rgba(108,99,255,0.2);
                border: 1px solid rgba(108,99,255,0.4);
            }
            QPushButton#testBtn:hover {
                background-color: rgba(108,99,255,0.35);
            }
        """)

        self.setup_ui()
        self.cargar_preferencias()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        # --- Grupo: Voz TTS ---
        voice_group = QGroupBox("Voz (TTS)")
        voice_layout = QFormLayout(voice_group)
        voice_layout.setSpacing(10)

        self.voice_combo = QComboBox()
        for code, label in VOCES_EDGE:
            self.voice_combo.addItem(label, code)
        voice_layout.addRow("Voz:", self.voice_combo)

        # Velocidad
        speed_layout = QHBoxLayout()
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(-50, 50)
        self.speed_slider.setValue(15)
        self.speed_label = QLabel("+15%")
        self.speed_label.setFixedWidth(50)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)

        speed_layout.addWidget(self.speed_slider, 1)
        speed_layout.addWidget(self.speed_label)
        voice_layout.addRow("Velocidad:", speed_layout)

        # Botón de prueba
        self.test_btn = QPushButton("🔊 Probar voz")
        self.test_btn.setObjectName("testBtn")
        self.test_btn.clicked.connect(self._probar_voz)
        voice_layout.addRow("", self.test_btn)

        layout.addWidget(voice_group)

        # --- Espacio ---
        layout.addStretch()

        # --- Botones de acción ---
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Guardar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._guardar)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_speed_changed(self, value):
        signo = "+" if value >= 0 else ""
        self.speed_label.setText(f"{signo}{value}%")

    def _probar_voz(self):
        """Reproduce una frase de prueba con la voz seleccionada."""
        if not self.voice_engine:
            return

        voz_code = self.voice_combo.currentData()
        velocidad = self.speed_slider.value()

        # Guardar temporalmente y reproducir
        voz_original = self.voice_engine.VOZ_EDGE
        vel_original = self.voice_engine.VELOCIDAD_EDGE

        self.voice_engine.VOZ_EDGE = voz_code
        signo = "+" if velocidad >= 0 else ""
        self.voice_engine.VELOCIDAD_EDGE = f"{signo}{velocidad}%"

        self.voice_engine.leer_respuesta(
            "Mira bro, así suena mi voz con esta configuración. ¿Te gusta o qué?"
        )

        # Restaurar después de 5 segundos (por si el usuario cancela)
        QTimer.singleShot(5000, lambda: self._restaurar_voz(voz_original, vel_original))

    def _restaurar_voz(self, voz, velocidad):
        if self.voice_engine:
            self.voice_engine.VOZ_EDGE = voz
            self.voice_engine.VELOCIDAD_EDGE = velocidad

    def cargar_preferencias(self):
        """Carga la voz y velocidad guardadas en SQLite."""
        voz_guardada = self.db.obtener_contexto("tts_voz") or "es-MX-DaliaNeural"
        vel_guardada = self.db.obtener_contexto("tts_velocidad") or "+15%"

        # Buscar índice de voz
        for i in range(self.voice_combo.count()):
            if self.voice_combo.itemData(i) == voz_guardada:
                self.voice_combo.setCurrentIndex(i)
                break

        # Velocidad
        try:
            valor = int(vel_guardada.replace("%", "").replace("+", ""))
            self.speed_slider.setValue(valor)
        except:
            self.speed_slider.setValue(15)

    def _guardar(self):
        """Guarda las preferencias en SQLite y las aplica al VoiceEngine."""
        voz = self.voice_combo.currentData()
        velocidad = self.speed_slider.value()
        signo = "+" if velocidad >= 0 else ""
        vel_str = f"{signo}{velocidad}%"

        self.db.guardar_contexto("tts_voz", voz)
        self.db.guardar_contexto("tts_velocidad", vel_str)

        if self.voice_engine:
            self.voice_engine.VOZ_EDGE = voz
            self.voice_engine.VELOCIDAD_EDGE = vel_str

        logger.info(f"⚙️ Configuración guardada: voz={voz}, velocidad={vel_str}")
        self.accept()