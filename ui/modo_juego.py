"""
MODO JUEGO: Éter encima del juego y dentro de OBS, sin estorbar.

- El recuadro flota sobre el juego: no recibe clics ni quita el foco. Es una ventana normal,
  no toca el juego. Solo se ve si el juego está en ventana o en «ventana sin bordes».
- Para OBS se escribe lo mismo en data/obs/estado.js, y ui/obs/eter.html lo dibuja con fondo
  transparente. Va por archivo y no por red: el navegador de OBS no deja que una página local
  se conecte a la propia PC. Así sirve también con el juego en pantalla completa.
"""

import ctypes
import json
import os
import re
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from core.ollama_service import OllamaMode, ollama_service
from ui.jarvis_widget import ESTADOS, Burbuja
from utils.logger import logger

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGINA_OBS = os.path.join(_RAIZ, "ui", "obs", "eter.html")
ESTADO_OBS = os.path.join(_RAIZ, "data", "obs", "estado.js")

ESPERA_TEXTO = 5.0          # segundos que se queda el texto cuando ya nadie habla
LETRAS = 230                # lo que cabe en el recuadro
ANCHO, ALTO, BURBUJA, MARGEN = 520, 170, 78, 20
ATAJO = "Ctrl+Alt+J"
_TITULOS = {"pensando": "Pensando", "actuando": "Usando el mouse", "hablando": "Éter"}


class Recuadro(QWidget):
    """Burbuja y subtítulo. Los clics lo atraviesan."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle("Éter juego")           # con título: las capturas de Éter lo excluyen
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.resize(ANCHO, ALTO)
        self.burbuja = Burbuja(BURBUJA, self)
        self.vista, self.derecha, self.abajo = None, True, True

    def colocar(self, derecha, abajo):
        self.derecha, self.abajo = derecha, abajo
        g = QApplication.primaryScreen().availableGeometry()
        self.move(g.right() - ANCHO - MARGEN if derecha else g.left() + MARGEN,
                  g.bottom() - ALTO - MARGEN if abajo else g.top() + MARGEN)
        self.burbuja.move(ANCHO - BURBUJA if derecha else 0, ALTO - BURBUJA if abajo else 0)

    def mostrar_vista(self, vista):
        if vista == self.vista:
            return
        self.vista = vista
        self.burbuja.set_estado(vista["estado"])
        self.burbuja._timer.setInterval(33 if vista["activo"] else 90)      # quieta, casi no gasta
        self.update()

    def al_frente(self):
        """Algunos juegos se ponen encima de todo: se vuelve a subir, sin tomar el foco."""
        # -1 = HWND_TOPMOST; 0x13 = sin mover, sin cambiar tamaño y sin activar
        ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(self.winId())), wintypes.HWND(-1), 0, 0, 0, 0, 0x13)

    def paintEvent(self, _):
        v = self.vista
        if not v or not (v["titulo"] or v["texto"]):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fuente, chica = QFont("Segoe UI", 0, QFont.Weight.DemiBold), QFont("Segoe UI", 0, QFont.Weight.Bold)
        fuente.setPixelSize(18)
        chica.setPixelSize(12)
        modo = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        libre = ANCHO - BURBUJA - 10 - 32
        texto = QFontMetrics(fuente).boundingRect(0, 0, libre, 1000, modo, v["texto"]) if v["texto"] else None
        encabezado = QFontMetrics(chica).horizontalAdvance(v["titulo"])
        w = min(libre, max(texto.width() + 2 if texto else 0, encabezado + 2)) + 32
        h = min(ALTO, 20 + (18 if v["titulo"] else 0) + (texto.height() if texto else 0))
        x = ANCHO - BURBUJA - 10 - w if self.derecha else BURBUJA + 10
        y = (ALTO - max(h, BURBUJA) + (max(h, BURBUJA) - h) / 2) if self.abajo else (max(h, BURBUJA) - h) / 2
        r, g, b = v["color"]
        p.setPen(QPen(QColor(r, g, b, 150), 1.5))
        p.setBrush(QColor(6, 8, 20, 225))
        p.drawRoundedRect(QRectF(x + 1, y + 1, w - 2, h - 2), 16, 16)
        y += 10
        if v["titulo"]:
            p.setFont(chica)
            p.setPen(QColor(min(255, r + 60), min(255, g + 60), min(255, b + 60)))
            p.drawText(QRectF(x + 16, y, w - 32, 16), Qt.AlignmentFlag.AlignLeft, v["titulo"])
            y += 18
        if texto:
            p.setFont(fuente)
            p.setPen(QColor(240, 242, 255))
            p.drawText(QRectF(x + 16, y, w - 30, h), modo, v["texto"])


class PuenteOBS:
    """Escribe el estado para la página de OBS, solo cuando cambia (y un latido cada 2 s)."""

    def __init__(self, ruta=ESTADO_OBS):
        self.ruta, self._ultimo, self._cuando = ruta, None, 0.0

    def escribir(self, vista, ya=False):
        ahora = time.monotonic()
        if not ya and vista == self._ultimo and ahora - self._cuando < 2:
            return
        try:
            os.makedirs(os.path.dirname(self.ruta), exist_ok=True)
            with open(self.ruta + ".tmp", "w", encoding="utf-8") as f:
                f.write(f"eterEstado({json.dumps({**vista, 't': int(time.time() * 1000)})});")
            for intento in range(5 if ya else 1):
                try:
                    os.replace(self.ruta + ".tmp", self.ruta)       # la página nunca lee un archivo a medias
                    break
                except PermissionError:
                    if intento == (4 if ya else 0):
                        raise
                    time.sleep(0.02)
            self._ultimo, self._cuando = vista, ahora
        except OSError as e:                                # justo lo estaba leyendo OBS: al siguiente
            logger.debug(f"Modo juego: OBS tenía abierto el estado ({e})")


class _Atajo(QAbstractNativeEventFilter):
    """Ctrl+Alt+J funciona aunque el juego tenga el teclado: es la salida si no te oye."""
    ID = 0xE7E

    def __init__(self, accion):
        super().__init__()
        self.accion, self.puesto = accion, False

    def poner(self):
        # 0x4003 = Ctrl + Alt, sin repetir mientras se mantiene
        self.puesto = bool(ctypes.windll.user32.RegisterHotKey(None, self.ID, 0x4003, ord("J")))
        QApplication.instance().installNativeEventFilter(self)
        return self.puesto

    def quitar(self):
        if self.puesto:
            ctypes.windll.user32.UnregisterHotKey(None, self.ID)
        self.puesto = False
        QApplication.instance().removeNativeEventFilter(self)

    def nativeEventFilter(self, _tipo, mensaje):
        m = wintypes.MSG.from_address(int(mensaje))
        if m.message == 0x0312 and m.wParam == self.ID:     # WM_HOTKEY
            QTimer.singleShot(0, self.accion)
            return True, 0
        return False, 0


class ModoJuego(QObject):
    """Enciende y apaga el modo, y decide qué se ve en cada momento."""

    def __init__(self, ventana):
        super().__init__(ventana)
        self.ventana, self.activo = ventana, False
        self.recuadro = Recuadro()
        self.obs = PuenteOBS()
        self._atajo = _Atajo(self._por_atajo)
        self._voz, self._actuando, self._buscando = "apagado", False, False
        self._texto, self._titulo, self._hasta, self._pensando_desde = "", "", 0.0, None
        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self._refrescar)
        self._vueltas = 0

    # ---------------- encender y apagar ----------------
    def activar(self, orden):
        derecha, abajo = orden.get("derecha", self.recuadro.derecha), orden.get("abajo", self.recuadro.abajo)
        self.recuadro.colocar(derecha, abajo)
        tarjeta = bool(orden.get("tarjeta"))
        if self.activo:
            if "tarjeta" in orden:
                ollama_service.iniciar_juego(tarjeta, self.ventana.chat_engine.conversation.system_juego())
            return "🎮 Listo, me acomodé."
        v, ce, voz = self.ventana, self.ventana.chat_engine, self.ventana.voice_engine
        if v.jarvis_activo:
            v.desactivar_jarvis()
        self._antes = {"voz": voz.is_listening(), "charla": ce.modo_charla, "modo": ce.get_modo(), "camara": v.hologramas.camara}
        partes = []
        if ce.get_modo() in (OllamaMode.PROFUNDO, OllamaMode.CODIGO):
            ce.set_modo(OllamaMode.INTELIGENTE)         # los otros usan modelos pesados
        if not ce.modo_charla:
            aviso = ce.toggle_modo_charla(True)
            if not ce.modo_charla:
                partes.append(aviso)                    # Ollama apagado
        ce.set_juego(True)
        ollama_service.iniciar_juego(tarjeta, ce.conversation.system_juego())
        v.hologramas.set_atras(True)                    # tu camarita: limpia, por voz y sin saltar encima del juego
        v.hologramas.set_camara(True)
        voz.solo_por_nombre = True
        if not voz.is_listening():
            voz.start()
        voz.reanudar_escucha()
        self.activo = True
        self._voz, self._texto, self._titulo, self._hasta = voz.estado_actual(), "", "", 0.0
        self._refrescar()
        self.recuadro.show()
        self._reloj.start(150)
        if not self._atajo.poner():
            partes.append(f"⚠️ Otro programa usa {ATAJO}: para salir, dime «Éter, quita el modo juego».")
        QTimer.singleShot(400, lambda: v.showMinimized() if self.activo else None)
        logger.info(f"🎮 Modo juego activado (tarjeta={tarjeta})")
        v.add_message(
            "🎮 **Modo juego.** Llámame siempre por mi nombre: «Éter, …». Así puedes narrar sin que te conteste.\n"
            "• Pon el juego en **ventana sin bordes** para verme encima.\n"
            f"• Para salir: «Éter, quita el modo juego» o **{ATAJO}**.\n\n"
            "📹 **En OBS** (una sola vez): *Fuentes* → **+** → *Navegador* → marca *Archivo local* y elige:\n"
            f"`{PAGINA_OBS}`\n"
            "Si grabas con *Captura de pantalla* no la agregues: ahí ya salgo, y me verías doble.\n\n"
            "📷 **¿Hologramas en tu camarita?** Di «Éter, abre los hologramas» y luego «Éter, ponme el casco»."
            + "".join(f"\n\n{x}" for x in partes), "system")
        return "🎮 Modo juego listo. Llámame por mi nombre."

    def desactivar(self, cerrando=False):
        if not self.activo:
            return "🎮 El modo juego no estaba activo."
        self.activo = False
        v, ce, voz = self.ventana, self.ventana.chat_engine, self.ventana.voice_engine
        self._reloj.stop()
        self._atajo.quitar()
        self.recuadro.hide()
        self.obs.escribir({"visible": False}, ya=True)
        voz.solo_por_nombre = False
        ce.set_juego(False)
        v.hologramas.set_atras(False)
        v.hologramas.set_camara(self._antes["camara"])
        ollama_service.terminar_juego(esperar=cerrando)
        if cerrando:
            return ""
        if not self._antes["charla"] and ce.modo_charla:
            ce.toggle_modo_charla(False)
        ce.set_modo(self._antes["modo"])
        if not self._antes["voz"]:
            voz.stop()
        v.showNormal()
        v.raise_()
        v.activateWindow()
        logger.info("🎮 Modo juego desactivado")
        return "🎮 Modo juego apagado. Todo vuelve a como estaba."

    def _por_atajo(self):
        if self.activo:
            self.ventana.add_message(self.desactivar(), "system")

    # ---------------- lo que va pasando ----------------
    def set_voz(self, estado):
        self._voz = estado

    def set_actuando(self, activo):
        self._actuando = activo

    def frase(self, texto):
        """La frase que Éter empieza a decir en este momento."""
        self._poner("", texto)

    def mensaje(self, texto, sender):
        """Todo lo que entra al chat; aquí se escoge lo que vale la pena enseñar en el video."""
        if not self.activo:
            return
        if sender == "user":
            self._buscando = False
            self._poner("Tú", re.sub(r"^(?:oye )?[ée]ter\b[\s,.:]*", "", texto, flags=re.IGNORECASE) or texto)
        elif sender == "eter":
            self._buscando = False
            self._poner("Éter", texto)
        elif texto.startswith("🔍"):
            self._buscando = True
        elif texto.startswith(("❌", "🛑")):
            self._poner("", texto)

    def _poner(self, titulo, texto):
        texto = " ".join(re.sub(r"<[^>]+>|[*`#_]", "", texto).split())
        if len(texto) > LETRAS:
            texto = texto[:LETRAS].rsplit(" ", 1)[0] + "…"
        self._titulo, self._texto, self._hasta = titulo, texto, time.monotonic() + ESPERA_TEXTO

    # ---------------- lo que se ve ----------------
    def calcular_vista(self):
        ahora = time.monotonic()
        barra = getattr(self.ventana, "thinking_bar", None)
        estado = ("hablando" if self._voz == "hablando" else "actuando" if self._actuando
                  else "pensando" if barra is not None and barra.activo else self._voz)
        if estado == "entendiendo":
            estado = "escuchando"               # aquí oye todo lo que narras: no debe parpadear por eso
        if estado == "pensando":
            self._pensando_desde = self._pensando_desde or ahora
        else:
            self._pensando_desde = None
        if estado in _TITULOS:
            self._hasta = max(self._hasta, ahora + (ESPERA_TEXTO if estado == "hablando" else 0.5))
        vigente = ahora < self._hasta
        titulo = _TITULOS.get(estado) or (self._titulo if vigente else "")
        if estado == "pensando":
            titulo = "Buscando en la web" if self._buscando else titulo
            if ahora - self._pensando_desde >= 2:
                titulo += f"… {int(ahora - self._pensando_desde)} s"
        return {"visible": True, "estado": estado, "activo": bool(estado in _TITULOS or vigente),
                "color": list(ESTADOS.get(estado, ESTADOS["escuchando"])[0]), "titulo": titulo,
                "texto": self._texto if vigente else "",
                "derecha": self.recuadro.derecha, "abajo": self.recuadro.abajo}

    def _refrescar(self):
        vista = self.calcular_vista()
        self.recuadro.mostrar_vista(vista)
        self.obs.escribir(vista)
        self._vueltas += 1
        if self._vueltas % 12 == 0 and self.recuadro.isVisible():       # cada ~2 s
            self.recuadro.al_frente()


# Programas que ocupan toda la pantalla y no son juegos
_NO_JUEGOS = {"explorer.exe", "opera.exe", "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "obs64.exe", "code.exe",
              "python.exe", "pythonw.exe", "vlc.exe", "claude.exe", "applicationframehost.exe", "searchhost.exe"}


def juego_en_pantalla():
    """Nombre del juego que tienes enfrente («Minecraft»), o "". Solo si llena la pantalla."""
    try:
        import psutil
        import win32api
        import win32con
        import win32gui
        import win32process
        h = win32gui.GetForegroundWindow()
        pantalla = win32api.GetMonitorInfo(win32api.MonitorFromWindow(h, 2))["Monitor"]
        i, a, d, b = win32gui.GetWindowRect(h)
        if i > pantalla[0] or a > pantalla[1] or d < pantalla[2] or b < pantalla[3]:
            return ""
        if win32gui.GetWindowLong(h, win32con.GWL_STYLE) & win32con.WS_CAPTION == win32con.WS_CAPTION:
            return ""                           # con barra de título es un programa maximizado
        if psutil.Process(win32process.GetWindowThreadProcessId(h)[1]).name().lower() in _NO_JUEGOS:
            return ""
        return nombre_de_titulo(win32gui.GetWindowText(h))
    except Exception as e:
        logger.debug(f"Modo juego: no supe qué juego es ({e})")
        return ""


def nombre_de_titulo(titulo):
    """'Minecraft* 1.21.4 - Un jugador' -> 'Minecraft'."""
    titulo = re.split(r"\s[-–—|:(\[]", titulo)[0]
    return re.sub(r"\s*v?\d+(?:\.\d+)+.*$|[*™®©]", "", titulo).strip()[:40]
