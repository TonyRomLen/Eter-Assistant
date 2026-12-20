"""
Caja de texto del chat: varias líneas, para poder pegar código sin perder
la sangría. Enter envía, Shift+Enter baja de línea.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPlainTextEdit


class InputBox(QPlainTextEdit):
    returnPressed = Signal()

    ALTO_MIN = 40
    ALTO_MAX = 160

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)
        self.setFixedHeight(self.ALTO_MIN)
        # Las dos señales: documentSizeChanged no siempre llega al borrar el texto
        self.document().documentLayout().documentSizeChanged.connect(self._ajustar_alto)
        self.textChanged.connect(self._ajustar_alto)

    # Misma interfaz que QLineEdit
    def text(self) -> str:
        return self.toPlainText()

    def setText(self, texto: str):
        self.setPlainText(texto)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            event.accept()
            self.returnPressed.emit()
        else:
            super().keyPressEvent(event)

    def _ajustar_alto(self, *_):
        # En QPlainTextEdit la altura del documento se mide en líneas
        lineas = self.document().documentLayout().documentSize().height()
        alto = int(lineas * self.fontMetrics().lineSpacing()) + 22
        self.setFixedHeight(max(self.ALTO_MIN, min(alto, self.ALTO_MAX)))
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if alto > self.ALTO_MAX
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
