"""
Widget del modo JARVIS: compacto, siempre visible mientras el modo está activo.

La burbuja cambia de color y de ritmo según lo que hace Éter (escuchar, entender,
pensar, hablar, usar el mouse), y el texto dice lo mismo con palabras y con el
tiempo que lleva, para que nunca parezca que se apagó.
"""

import math
import random
import re
import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

# estado -> (color RGB, texto, velocidad de la animación)
ESTADOS = {
    "apagado":     ((90, 90, 120), "Micrófono apagado", 0.3),
    "escuchando":  ((0, 140, 255), "Escuchando", 1.0),
    "entendiendo": ((150, 110, 255), "Entendiendo lo que dijiste", 1.8),
    "pensando":    ((0, 230, 120), "Pensando", 2.2),
    "hablando":    ((0, 220, 230), "Hablando · «Éter, para» me calla", 1.5),
    "actuando":    ((255, 80, 60), "Usando el mouse", 2.5),
}


class _Particula:
    def __init__(self, radio):
        self.angulo = random.uniform(0, 2 * math.pi)
        self.velocidad = random.uniform(0.01, 0.03)
        self.orbita = random.uniform(0.35, 0.95) * radio
        self.tamano = random.uniform(1, 2.4)
        self.fase = random.uniform(0, 2 * math.pi)

    def avanzar(self, ritmo):
        self.angulo += self.velocidad * ritmo
        self.fase += 0.04 * ritmo


class Burbuja(QWidget):
    """La burbuja animada de Éter."""

    def __init__(self, lado=78, parent=None):
        super().__init__(parent)
        self.setFixedSize(lado, lado)
        self.estado = "escuchando"
        self.t = 0.0
        self.particulas = [_Particula(lado / 2 - 6) for _ in range(22)]
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._animar)
        self._timer.start(33)

    def set_estado(self, estado):
        self.estado = estado

    def _animar(self):
        ritmo = ESTADOS.get(self.estado, ESTADOS["escuchando"])[2]
        self.t += 0.05 * ritmo
        for p in self.particulas:
            p.avanzar(ritmo)
        self.update()

    def paintEvent(self, event):
        (r, g, b), _, ritmo = ESTADOS.get(self.estado, ESTADOS["escuchando"])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        radio = self.width() / 2 - 8
        latido = 1 + 0.06 * math.sin(self.t * 3) if self.estado != "apagado" else 1

        # Halo
        halo = QRadialGradient(c, radio + 8)
        halo.setColorAt(0, QColor(r, g, b, 70))
        halo.setColorAt(1, QColor(r, g, b, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(c, radio + 8, radio + 8)

        # Anillos que se expanden
        for i in range(2):
            fase = (self.t * 0.6 + i * 0.5) % 1
            p.setPen(QPen(QColor(r, g, b, int(120 * (1 - fase))), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, radio * (0.7 + 0.35 * fase), radio * (0.7 + 0.35 * fase))

        # Núcleo
        nucleo = QRadialGradient(c, radio * latido)
        nucleo.setColorAt(0, QColor(min(255, r + 80), min(255, g + 80), min(255, b + 80), 230))
        nucleo.setColorAt(0.55, QColor(r, g, b, 150))
        nucleo.setColorAt(1, QColor(r // 3, g // 3, b // 3, 60))
        p.setBrush(QBrush(nucleo))
        p.setPen(QPen(QColor(r, g, b, 160), 1.5))
        p.drawEllipse(c, radio * 0.62 * latido, radio * 0.62 * latido)

        # Hablando: barras de onda dentro del núcleo
        if self.estado == "hablando":
            p.setPen(QPen(QColor(255, 255, 255, 200), 2))
            for i in range(-2, 3):
                h = radio * 0.3 * (0.4 + 0.6 * abs(math.sin(self.t * 4 + i)))
                x = c.x() + i * 5
                p.drawLine(QPointF(x, c.y() - h), QPointF(x, c.y() + h))

        # Partículas
        for q in self.particulas:
            x = c.x() + q.orbita * math.cos(q.angulo)
            y = c.y() + q.orbita * math.sin(q.angulo)
            alfa = int(90 + 80 * math.sin(q.fase))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(r, g, b, alfa))
            p.drawEllipse(QPointF(x, y), q.tamano, q.tamano)


_BOTON = """
    QPushButton { background: rgba(255,255,255,0.06); border: 1px solid rgba(120,140,255,0.25);
                  border-radius: 8px; color: #c8c8e0; font-size: 12px; padding: 0; }
    QPushButton:hover { background: rgba(0,120,255,0.3); }
"""


class JarvisWidget(QWidget):
    """Burbuja + estado + último mensaje, en una franja pequeña abajo a la derecha."""

    def __init__(self, chat_window=None):
        super().__init__(None)
        self.chat_window = chat_window
        self.setWindowTitle("Éter JARVIS")      # con título: la captura de pantalla lo excluye
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(360, 104)

        self._voz = "apagado"
        self._pensando = False
        self._actuando = False
        self._desde = time.monotonic()
        self._arrastre = None
        self._ultimo = None

        marco = QFrame(self)
        marco.setObjectName("marco")
        marco.setGeometry(4, 4, 352, 96)
        marco.setStyleSheet("""
            QFrame#marco { background: rgba(6, 8, 20, 0.92); border: 1px solid rgba(0,110,255,0.35);
                           border-radius: 22px; }
        """)
        fila = QHBoxLayout(marco)
        fila.setContentsMargins(10, 8, 10, 8)
        fila.setSpacing(10)

        self.burbuja = Burbuja(78)
        fila.addWidget(self.burbuja)

        columna = QVBoxLayout()
        columna.setSpacing(2)
        titulo = QLabel("ÉTER · JARVIS")
        titulo.setStyleSheet("color:#9aa6ff; font-size:10px; font-weight:700; letter-spacing:2px;")
        self.lbl_estado = QLabel()
        self.lbl_estado.setStyleSheet("color:#e6e6f5; font-size:12px; font-weight:600;")
        self.lbl_mensaje = QLabel("")
        self.lbl_mensaje.setWordWrap(True)
        self.lbl_mensaje.setStyleSheet("color:#a0a4c8; font-size:11px;")
        self.lbl_mensaje.setFixedHeight(30)
        columna.addWidget(titulo)
        columna.addWidget(self.lbl_estado)
        columna.addWidget(self.lbl_mensaje)
        fila.addLayout(columna, 1)

        botones = QVBoxLayout()
        botones.setSpacing(4)
        for texto, ayuda, accion in (("💬", "Abrir el chat", self._abrir_chat),
                                     ("🎤", "Encender o apagar el micrófono", self._alternar_microfono),
                                     ("✕", "Salir del modo JARVIS", self._salir)):
            b = QPushButton(texto)
            b.setFixedSize(26, 24)
            b.setToolTip(ayuda)
            b.setStyleSheet(_BOTON)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(accion)
            botones.addWidget(b)
        fila.addLayout(botones)

        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self._refrescar)
        self._reloj.start(250)
        self._refrescar()

    # ---------------- estado ----------------
    def estado_visible(self):
        if self._voz == "hablando":
            return "hablando"
        if self._actuando:
            return "actuando"
        if self._pensando:
            return "pensando"
        return self._voz

    def set_voz(self, estado):
        self._cambiar(lambda: setattr(self, "_voz", estado))

    def set_actuando(self, activo):
        self._cambiar(lambda: setattr(self, "_actuando", activo))

    def _cambiar(self, cambio):
        cambio()
        self._refrescar()

    def mostrar_mensaje(self, texto):
        texto = re.sub(r"<[^>]+>|[*`#_]|\\\\[()\[\]]", "", texto)     # sin markdown ni HTML
        texto = " ".join(texto.split())
        self.lbl_mensaje.setText(texto[:110] + ("…" if len(texto) > 110 else ""))

    def _refrescar(self):
        barra = getattr(self.chat_window, "thinking_bar", None)
        self._pensando = bool(barra is not None and barra.activo)
        estado = self.estado_visible()
        if estado != self._ultimo:
            self._ultimo, self._desde = estado, time.monotonic()
        (r, g, b), texto, _ = ESTADOS.get(estado, ESTADOS["escuchando"])
        segundos = int(time.monotonic() - self._desde)
        if estado in ("pensando", "entendiendo", "actuando") and segundos >= 2:
            texto += f"… {segundos} s"           # se nota que sigue vivo
        self.lbl_estado.setText(f'<span style="color:rgb({r},{g},{b})">●</span> {texto}')
        self.burbuja.set_estado(estado)

    # ---------------- ventana ----------------
    def mostrar(self):
        pantalla = QApplication.primaryScreen().availableGeometry()
        self.move(pantalla.right() - self.width() - 16, pantalla.bottom() - self.height() - 16)
        self.show()
        self.raise_()

    def _abrir_chat(self):
        if self.chat_window:
            self.chat_window.showNormal()
            self.chat_window.raise_()
            self.chat_window.activateWindow()

    def _alternar_microfono(self):
        if self.chat_window:
            self.chat_window._toggle_voz()

    def _salir(self):
        if self.chat_window:
            self.chat_window.add_message(self.chat_window.desactivar_jarvis(), "system")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._arrastre = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._arrastre is not None:
            self.move(e.globalPosition().toPoint() - self._arrastre)

    def mouseReleaseEvent(self, e):
        self._arrastre = None
