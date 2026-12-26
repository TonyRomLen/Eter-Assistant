"""
Ventana de los hologramas: muestra la cámara ya compuesta. La cámara solo está encendida
mientras esta ventana está abierta.


Mientras juegas se queda siempre detrás de todo: nunca salta encima del juego ni le quita el
teclado, y OBS la graba igual con «Captura de ventana».
"""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from utils.logger import logger

PASOS_OBS = ("📷 **Tu camarita en OBS** (una sola vez):\n"
             "1. Quita tu cámara de las fuentes: solo un programa puede usarla, y ahora la tengo yo.\n"
             "2. *Fuentes* → **+** → *Captura de ventana* → elige **Éter - Hologramas** y ponla en tu esquina.\n"
             "3. Si sale negra, cambia el *Método de captura* a *Windows 10*.\n\n"
             "Las manos no mandan hasta que digas «Éter, activa los gestos».")
_NO_TOCAR = 0x13                    # SetWindowPos: sin mover, sin cambiar tamaño y sin activar


class _Posicion(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("tras", wintypes.HWND), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]


class HologramasWindow(QWidget):
    _cuadro = Signal(QImage)
    _fin = Signal(object)
    aviso = Signal(str)             # mensajes para el chat

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle("Éter - Hologramas")
        self.setMinimumSize(480, 270)
        self.resize(1120, 630)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)     # cerrarla no cierra Éter
        self.sistema, self._imagen, self._pendiente = None, None, False
        self.consultar = None           # pregunta al modelo local, para inventar figuras
        self.prestar_gpu = None         # para el modo exacto: ver core/ollama_service.py
        self._dicho = ""
        self._anterior = None           # el que se está apagando
        self.camara, self.atras, self._pasos_dichos = False, False, False
        self._mensaje = "Encendiendo la cámara…"
        self._cuadro.connect(self._mostrar)
        self._fin.connect(self._terminado)

    def activo(self):
        return self.sistema is not None

    def abrir(self):
        if self.sistema is None:
            from modules.hologramas.sistema import SistemaHologramas       # carga mediapipe: solo si se usa
            if self._anterior is not None:
                self._anterior.hilo.join(3)         # que suelte la cámara antes de volver a pedirla
            self._imagen, self._pendiente, self._mensaje = None, False, "Encendiendo la cámara…"
            s = SistemaHologramas(self._recibir, self.aviso.emit)
            s.al_terminar = lambda error: self._fin.emit((s, error))
            s.consultar = self.consultar
            s.prestar_gpu = self.prestar_gpu or s.prestar_gpu
            s.escena.paneles.decir(self._dicho)
            s.jugando = self.atras
            s.poner_camara(self.camara)
            self.sistema = s
            s.iniciar()
            logger.info(f"Hologramas: abiertos (modo cámara={self.camara}, detrás={self.atras})")
            self._explicar()
        if self.atras:
            self._al_fondo()
        else:
            self.showNormal()
            self.raise_()

    # ---------------- para grabarte mientras juegas ----------------
    def set_camara(self, si):
        """Imagen limpia, sin gestos y ligera. Con la cámara apagada queda listo para cuando la abras."""
        self.camara = si
        if self.sistema is not None:
            self.sistema.poner_camara(si)
            self._explicar()

    def _explicar(self):
        if self.camara and not self._pasos_dichos:
            self._pasos_dichos = True
            self.aviso.emit(PASOS_OBS)

    def set_atras(self, si):
        """Lo pone el modo juego: detrás de todas las ventanas y sin tomar el foco, aunque se abra a media partida."""
        self.atras = si
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, si)
        if self.sistema is not None:
            self.sistema.jugando = si
            if si:
                self._al_fondo()

    def _al_fondo(self):
        if self.isFullScreen():
            self.setWindowState(Qt.WindowState.WindowNoState)
        if QApplication.platformName() != "windows":
            self.show()
            return
        user, h = ctypes.windll.user32, wintypes.HWND(int(self.winId()))
        self.show()
        if self.isMinimized():                      # minimizada no se dibuja, y OBS grabaría una foto fija
            user.ShowWindow(h, 4)                   # SW_SHOWNOACTIVATE
        user.SetWindowPos(h, wintypes.HWND(1), 0, 0, 0, 0, _NO_TOCAR)       # 1 = HWND_BOTTOM

    def nativeEvent(self, tipo, mensaje):
        if self.atras and tipo == b"windows_generic_MSG":
            m = wintypes.MSG.from_address(int(mensaje))
            if m.message == 0x0046:                 # WM_WINDOWPOSCHANGING: si va a cambiar de lugar en la pila, al fondo
                _Posicion.from_address(m.lParam).tras = 1
        return False, 0

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and self.atras and self.isMinimized():
            QTimer.singleShot(0, lambda: self._al_fondo() if self.atras and self.isVisible() else None)

    def ordenar(self, orden):
        return self.sistema.ordenar(orden)

    def decir(self, texto):
        """Lo que Éter acaba de contestar, para su panel."""
        self._dicho = texto
        if self.sistema is not None:
            self.sistema.escena.paneles.decir(texto)

    def _recibir(self, img):
        """Desde el hilo de la cámara. Si la interfaz va atrasada, se salta el cuadro."""
        if not self._pendiente:
            self._pendiente = True
            h, w = img.shape[:2]
            self._cuadro.emit(QImage(img.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy())

    @Slot(QImage)
    def _mostrar(self, imagen):
        nueva = self._imagen is None or self._imagen.size() != imagen.size()
        self._imagen, self._pendiente = imagen, False
        if self.camara and nueva and not self.isFullScreen() and not self.isMaximized():
            alto = round(self.width() * imagen.height() / imagen.width())       # sin franjas negras en tu video
            if abs(alto - self.height()) > 1:
                self.resize(self.width(), alto)
        self.update()

    @Slot(object)
    def _terminado(self, fin):
        sistema, error = fin
        if sistema is not self.sistema:
            return                              # era uno que ya cerraste
        self.sistema = None
        if error:
            self.aviso.emit(f"❌ {error}")
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(4, 8, 14))
        if self._imagen is None:
            p.setPen(QColor(90, 200, 255))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._mensaje)
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        k = min(self.width() / self._imagen.width(), self.height() / self._imagen.height())
        w, h = self._imagen.width() * k, self._imagen.height() * k
        p.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), self._imagen)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        elif e.key() == Qt.Key.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def closeEvent(self, e):
        if self.sistema is not None:
            self.sistema.detener()          # apaga la cámara
            self._anterior, self.sistema = self.sistema, None
        e.accept()
