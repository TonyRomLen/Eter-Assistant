"""
Pulso de color donde Éter hace clic: un destello azul violeta corto que se expande
y se desvanece. No recibe el mouse ni el foco, y no sale en las capturas de Éter.
"""

from PySide6.QtCore import QEasingCurve, QPointF, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

LADO = 140          # px lógicos
DURACION = 450      # ms


class PulsoClic(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setWindowTitle("Éter pulso")       # con título: la captura lo excluye
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.resize(LADO, LADO)
        self._t = 0.0
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=DURACION)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._avanzar)
        self._anim.finished.connect(self.hide)

    def mostrar_en(self, x, y):
        """x, y en píxeles físicos de pantalla (los mismos que usa el mouse)."""
        pantalla = QGuiApplication.screenAt(QPointF(x, y).toPoint()) or QGuiApplication.primaryScreen()
        for s in QGuiApplication.screens():         # físico → lógico, según el monitor
            g, r = s.geometry(), s.devicePixelRatio()
            fisica = QRect(int(g.x() * r), int(g.y() * r), int(g.width() * r), int(g.height() * r))
            if fisica.contains(int(x), int(y)):
                pantalla = s
                break
        g, r = pantalla.geometry(), pantalla.devicePixelRatio()
        lx = g.x() + (x - g.x() * r) / r
        ly = g.y() + (y - g.y() * r) / r
        self.move(int(lx - LADO / 2), int(ly - LADO / 2))
        self._anim.stop()
        self._t = 0.0
        self.show()
        self.raise_()
        self._anim.start()

    def _avanzar(self, t):
        self._t = float(t)
        self.update()

    def paintEvent(self, _):
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(LADO / 2, LADO / 2)
        # Del azul al violeta mientras crece
        color = QColor(int(80 + 120 * t), int(120 - 60 * t), 255)
        alfa = int(255 * (1 - t) ** 0.6)
        # Destello del centro
        brillo = QRadialGradient(c, 10 + 22 * t)
        brillo.setColorAt(0, QColor(color.red(), color.green(), 255, int(alfa * 0.85)))
        brillo.setColorAt(1, QColor(color.red(), color.green(), 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(brillo)
        p.drawEllipse(c, 10 + 22 * t, 10 + 22 * t)
        # Anillo que se expande
        radio = 8 + (LADO / 2 - 12) * t
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(color.red(), color.green(), 255, alfa), 4 * (1 - t) + 1.2))
        p.drawEllipse(c, radio, radio)
        # Segundo anillo, un poco atrás
        if t > 0.15:
            t2 = (t - 0.15) / 0.85
            p.setPen(QPen(QColor(150, 90, 255, int(180 * (1 - t2))), 2))
            p.drawEllipse(c, 6 + (LADO / 2 - 20) * t2, 6 + (LADO / 2 - 20) * t2)
        p.end()
