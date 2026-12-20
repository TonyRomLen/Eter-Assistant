"""
Lector de pantalla DESCRIPTIVO de Éter (v4 - con logs de diagnóstico).
Divide la pantalla en zonas (grid), describe qué hay en CADA zona
y arma una narrativa completa.
"""

import os
import sys
import queue
import threading
import time
from datetime import datetime

import numpy as np
import cv2

from utils.logger import logger

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False
    logger.warning("mss no instalado. El lector de pantalla no funcionará.")

try:
    import pytesseract
    HAS_TESSERACT = True
except ImportError:
    HAS_TESSERACT = False
    logger.warning("pytesseract no instalado. El OCR no funcionará.")

try:
    import pygetwindow as gw
    HAS_PYGETWINDOW = True
except ImportError:
    HAS_PYGETWINDOW = False


RUTA_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if HAS_TESSERACT and os.path.exists(RUTA_TESSERACT):
    pytesseract.pytesseract.tesseract_cmd = RUTA_TESSERACT


# ============================================================
# GRID DE ZONAS
# ============================================================
NOMBRES_ZONAS_3x3 = {
    (0, 0): "esquina superior izquierda",
    (1, 0): "borde superior centro",
    (2, 0): "esquina superior derecha",
    (0, 1): "borde izquierdo centro",
    (1, 1): "centro de la pantalla",
    (2, 1): "borde derecho centro",
    (0, 2): "esquina inferior izquierda",
    (1, 2): "borde inferior centro",
    (2, 2): "esquina inferior derecha",
}

NOMBRES_ZONAS_4x4 = {
    (0, 0): "esquina superior izquierda",
    (1, 0): "arriba izquierda",
    (2, 0): "arriba derecha",
    (3, 0): "esquina superior derecha",
    (0, 1): "izquierda alta",
    (1, 1): "cuadrante superior izquierdo",
    (2, 1): "cuadrante superior derecho",
    (3, 1): "derecha alta",
    (0, 2): "izquierda baja",
    (1, 2): "cuadrante inferior izquierdo",
    (2, 2): "cuadrante inferior derecho",
    (3, 2): "derecha baja",
    (0, 3): "esquina inferior izquierda",
    (1, 3): "abajo izquierda",
    (2, 3): "abajo derecha",
    (3, 3): "esquina inferior derecha",
}


def _clasificar_forma(num_esquinas, aspecto, compacidad, area, perimetro):
    if perimetro > 0 and area / (perimetro ** 2) < 0.01:
        return "una línea"
    if num_esquinas == 3:
        return "un triángulo"
    if num_esquinas == 4:
        if 0.85 < aspecto < 1.15:
            return "un cuadrado"
        return "un rectángulo"
    if num_esquinas == 5:
        return "un pentágono"
    if num_esquinas == 6:
        return "un hexágono"
    if num_esquinas > 6:
        if compacidad > 0.07:
            return "un círculo"
        return "un polígono"
    return "una figura"


def _nombre_color(h, s, l):
    if s < 20:
        if l > 80: return "blanco"
        if l < 20: return "negro"
        return "gris"
    if h < 15 or h > 345: return "rojo"
    if h < 45: return "naranja"
    if h < 80: return "amarillo"
    if h < 160: return "verde"
    if h < 210: return "cian"
    if h < 260: return "azul"
    if h < 320: return "violeta"
    return "rosa"


def _zona_de_punto(cx, cy, ancho, alto, grid=3):
    col = min(grid - 1, int(cx / (ancho / grid)))
    row = min(grid - 1, int(cy / (alto / grid)))
    return (col, row)


def _nombre_zona(col, row, grid):
    if grid == 3:
        return NOMBRES_ZONAS_3x3.get((col, row), f"zona ({col},{row})")
    elif grid == 4:
        return NOMBRES_ZONAS_4x4.get((col, row), f"zona ({col},{row})")
    return f"zona ({col},{row})"


# ============================================================
# ANALIZADOR
# ============================================================
class _AnalizadorFrame:
    def __init__(self):
        self.umbral_gris = 5
        self.umbral_hsl = 10
        self.area_minima = 300
        self.frame_anterior_gris = None
        self.umbral_cambio_escena = 0.20

    def detectar_bordes(self, frame):
        grises = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        hsl = cv2.cvtColor(frame, cv2.COLOR_BGR2HLS)

        h = hsl[:, :, 0].astype(np.int16)
        s = hsl[:, :, 1].astype(np.int16)
        l = hsl[:, :, 2].astype(np.int16)
        g = grises.astype(np.int16)

        height, width = grises.shape
        eg = np.zeros((height, width), dtype=bool)

        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0: continue
                y1, y2 = max(0, dy), height + min(0, dy)
                x1, x2 = max(0, dx), width + min(0, dx)
                y1o, y2o = max(0, -dy), height + min(0, -dy)
                x1o, x2o = max(0, -dx), width + min(0, -dx)
                diff = np.abs(g[y1o:y2o, x1o:x2o] - g[y1:y2, x1:x2])
                eg[y1:y2, x1:x2] |= (diff > self.umbral_gris)

        eh = np.zeros((height, width), dtype=bool)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0: continue
                y1, y2 = max(0, dy), height + min(0, dy)
                x1, x2 = max(0, dx), width + min(0, dx)
                y1o, y2o = max(0, -dy), height + min(0, -dy)
                x1o, x2o = max(0, -dx), width + min(0, -dx)
                dh = np.abs(h[y1o:y2o, x1o:x2o] - h[y1:y2, x1:x2])
                ds = np.abs(s[y1o:y2o, x1o:x2o] - s[y1:y2, x1:x2])
                dl = np.abs(l[y1o:y2o, x1o:x2o] - l[y1:y2, x1:x2])
                eh[y1:y2, x1:x2] |= ((dh > self.umbral_hsl) |
                                     (ds > self.umbral_hsl) |
                                     (dl > self.umbral_hsl))

        return ((eg & eh) * 255).astype(np.uint8), grises

    def analizar(self, frame):
        alto, ancho = frame.shape[:2]
        bordes, grises = self.detectar_bordes(frame)
        contornos, _ = cv2.findContours(bordes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        hsl = cv2.cvtColor(frame, cv2.COLOR_BGR2HLS)
        objetos = []

        for i, cnt in enumerate(contornos):
            area = cv2.contourArea(cnt)
            if area < self.area_minima:
                continue

            x, y, w, h = cv2.boundingRect(cnt)
            M = cv2.moments(cnt)
            if M['m00'] == 0:
                continue
            cx = int(M['m10'] / M['m00'])
            cy = int(M['m01'] / M['m00'])

            mascara = np.zeros(grises.shape, dtype=np.uint8)
            cv2.drawContours(mascara, [cnt], -1, 255, -1)
            coords = np.where(mascara == 255)
            if len(coords[0]) == 0:
                continue

            h_prom = float(np.mean(hsl[coords[0], coords[1], 0]))
            s_prom = float(np.mean(hsl[coords[0], coords[1], 1]))
            l_prom = float(np.mean(hsl[coords[0], coords[1], 2]))

            perimetro = cv2.arcLength(cnt, True)
            aspecto = w / h if h > 0 else 0
            compacidad = area / (perimetro ** 2) if perimetro > 0 else 0
            epsilon = 0.02 * perimetro
            approx = cv2.approxPolyDP(cnt, epsilon, True)
            num_esquinas = len(approx)

            forma = _clasificar_forma(num_esquinas, aspecto, compacidad, area, perimetro)
            color = _nombre_color(h_prom, s_prom, l_prom)

            objetos.append({
                'id': i,
                'bbox': (x, y, w, h),
                'centro': (cx, cy),
                'area': int(area),
                'forma': forma,
                'color': color,
                'contorno': cnt,
            })

        objetos.sort(key=lambda o: -o['area'])

        cambio = False
        if self.frame_anterior_gris is not None:
            diff = np.abs(grises.astype(np.int16) - self.frame_anterior_gris.astype(np.int16))
            porc = np.sum(diff > self.umbral_gris) / diff.size
            if porc > self.umbral_cambio_escena:
                cambio = True

        self.frame_anterior_gris = grises
        return objetos, cambio


# ============================================================
# OCR
# ============================================================
class _HiloOCR(threading.Thread):
    def __init__(self, cola_in, cola_out):
        super().__init__(daemon=True)
        self.cola_in = cola_in
        self.cola_out = cola_out
        self.corriendo = True

    def run(self):
        logger.info("HiloOCR: iniciado")
        while self.corriendo:
            try:
                datos = self.cola_in.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                frame = datos['frame']
                objetos = datos['objetos']
                alto, ancho = frame.shape[:2]

                grid = 4 if len(objetos) > 12 else 3
                logger.info(f"HiloOCR: procesando frame {datos['frame_num']} con {len(objetos)} objetos (grid={grid})")

                zonas = {}
                for obj in objetos:
                    cx, cy = obj['centro']
                    col, row = _zona_de_punto(cx, cy, ancho, alto, grid)
                    zonas.setdefault((col, row), []).append(obj)

                logger.info(f"HiloOCR: objetos distribuidos en {len(zonas)} zonas")

                zonas_con_texto = {}
                for (col, row), objs in zonas.items():
                    textos_zona = []
                    for obj in objs[:3]:
                        x, y, w, h = obj['bbox']
                        if w < 40 or h < 15:
                            continue
                        recorte = frame[y:y+h, x:x+w]
                        if recorte.size == 0:
                            continue
                        gris = cv2.cvtColor(recorte, cv2.COLOR_BGR2GRAY)
                        _, binario = cv2.threshold(gris, 0, 255,
                                                   cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                        try:
                            texto = pytesseract.image_to_string(binario, lang='spa+eng').strip()
                            texto = " ".join(texto.split())
                            if texto and len(texto) > 2:
                                textos_zona.append(texto[:200])
                        except Exception as e:
                            logger.debug(f"OCR falló en zona ({col},{row}): {e}")
                    if textos_zona:
                        zonas_con_texto[(col, row)] = textos_zona

                logger.info(f"HiloOCR: enviando {len(zonas_con_texto)} zonas con texto")

                self.cola_out.put({
                    'frame_num': datos['frame_num'],
                    'objetos': objetos,
                    'zonas': zonas,
                    'zonas_con_texto': zonas_con_texto,
                    'grid': grid,
                    'cambio_escena': datos['cambio_escena'],
                    'timestamp': datos['timestamp'],
                    'resolucion': (ancho, alto),
                })
            except Exception as e:
                logger.error(f"OCR: {e}")

        logger.info("HiloOCR: detenido")

    def detener(self):
        self.corriendo = False


# ============================================================
# CONSTRUCTOR DE DESCRIPCIÓN POR ZONAS
# ============================================================
def _construir_descripcion_por_zonas(datos):
    objetos = datos['objetos']
    zonas = datos['zonas']
    zonas_con_texto = datos['zonas_con_texto']
    grid = datos['grid']
    ancho, alto = datos['resolucion']
    frame_num = datos['frame_num']
    cambio = datos['cambio_escena']
    ts = datos['timestamp']

    partes = []

    if cambio:
        partes.append(f"🔄 **Cambio de escena detectado** (frame {frame_num})")
    else:
        partes.append(f"👁️ **Frame {frame_num}** — {ts}")

    n = len(objetos)
    if n == 0:
        partes.append("No detecto objetos claros en pantalla.")
        return "\n".join(partes)

    partes.append(f"Analizando la pantalla en **{grid}x{grid} zonas**:")
    partes.append("")

    for row in range(grid):
        if grid == 3:
            nombre_fila = {
                0: "━━━ **FILA SUPERIOR** ━━━",
                1: "━━━ **FILA CENTRAL** ━━━",
                2: "━━━ **FILA INFERIOR** ━━━",
            }.get(row, "")
        else:
            nombre_fila = {
                0: "━━━ **FILA SUPERIOR** ━━━",
                1: "━━━ **FILA MEDIA ALTA** ━━━",
                2: "━━━ **FILA MEDIA BAJA** ━━━",
                3: "━━━ **FILA INFERIOR** ━━━",
            }.get(row, "")

        if nombre_fila:
            partes.append(nombre_fila)

        for col in range(grid):
            nombre = _nombre_zona(col, row, grid)
            objs_zona = zonas.get((col, row), [])
            textos_zona = zonas_con_texto.get((col, row), [])

            if not objs_zona and not textos_zona:
                partes.append(f"📍 **{nombre.capitalize()}:** vacío / sin elementos claros")
                continue

            partes.append(f"📍 **{nombre.capitalize()}:**")

            for obj in objs_zona[:3]:
                area = obj['area']
                forma = obj['forma']
                color = obj['color']
                partes.append(f"   • {forma.capitalize()} {color} ({area} px)")

            for texto in textos_zona:
                texto_corto = texto[:180] + ("..." if len(texto) > 180 else "")
                partes.append(f"   💬 \"{texto_corto}\"")

        partes.append("")

    partes.append("━━━ **RESUMEN GLOBAL** ━━━")
    partes.append(_inferir_contexto(objetos, zonas_con_texto, ancho, alto))

    return "\n".join(partes)


def _inferir_contexto(objetos, zonas_con_texto, ancho, alto):
    texto_total = " ".join(
        t for textos in zonas_con_texto.values() for t in textos
    ).lower()

    if len(objetos) > 15:
        return "💻 Parece una **interfaz con muchos elementos** (app, web o escritorio)."
    if len(texto_total) > 200:
        if any(p in texto_total for p in ["http", "www", ".com", "buscar", "search"]):
            return "🌐 Parece una **página web** o navegador."
        if any(p in texto_total for p in ["def ", "import ", "class ", "function", "var ", "const "]):
            return "💻 Parece **código fuente** en el editor."
        if any(p in texto_total for p in ["capítulo", "chapter", "prólogo"]):
            return "📖 Parece un **documento de lectura**."
        return "📄 Parece un **documento** con bastante texto."
    if len(objetos) <= 4 and all(o['area'] > 8000 for o in objetos):
        return "🖼️ Parece una **imagen o video** con elementos grandes."
    if len(objetos) <= 2 and len(texto_total) < 30:
        return "🌑 La pantalla parece **mayormente vacía**."
    return "🔍 No puedo clasificar con certeza qué hay en pantalla."


def describir_frame_por_zonas(frame):
    """Analiza un frame suelto y devuelve la descripción por zonas (síncrono)."""
    analizador = _AnalizadorFrame()
    objetos, cambio = analizador.analizar(frame)
    alto, ancho = frame.shape[:2]

    grid = 4 if len(objetos) > 12 else 3

    zonas = {}
    for obj in objetos:
        cx, cy = obj['centro']
        col, row = _zona_de_punto(cx, cy, ancho, alto, grid)
        zonas.setdefault((col, row), []).append(obj)

    zonas_con_texto = {}
    if HAS_TESSERACT:
        for (col, row), objs in zonas.items():
            textos_zona = []
            for obj in objs[:3]:
                x, y, w, h = obj['bbox']
                if w < 40 or h < 15:
                    continue
                recorte = frame[y:y+h, x:x+w]
                if recorte.size == 0:
                    continue
                gris = cv2.cvtColor(recorte, cv2.COLOR_BGR2GRAY)
                _, binario = cv2.threshold(gris, 0, 255,
                                           cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                try:
                    texto = pytesseract.image_to_string(binario, lang='spa+eng').strip()
                    texto = " ".join(texto.split())
                    if texto and len(texto) > 2:
                        textos_zona.append(texto[:200])
                except Exception:
                    pass
            if textos_zona:
                zonas_con_texto[(col, row)] = textos_zona

    datos = {
        'objetos': objetos,
        'zonas': zonas,
        'zonas_con_texto': zonas_con_texto,
        'grid': grid,
        'resolucion': (ancho, alto),
        'frame_num': 0,
        'cambio_escena': False,
        'timestamp': datetime.now().strftime("%H:%M:%S"),
    }
    return _construir_descripcion_por_zonas(datos)


def _traer_ventana_al_frente(titulo):
    """Trae la ventana al frente para que mss la capture correctamente."""
    if not HAS_PYGETWINDOW:
        return False
    try:
        wins = gw.getWindowsWithTitle(titulo)
        if not wins:
            logger.warning(f"ScreenReader: no encontré ventana '{titulo}'")
            return False
        w = wins[0]
        try:
            if w.isMinimized:
                w.restore()
            w.activate()
            time.sleep(0.4)
        except Exception as e:
            logger.warning(f"ScreenReader: no pude activar '{titulo}': {e}")
        return True
    except Exception as e:
        logger.error(f"ScreenReader: error activando ventana: {e}")
        return False


# ============================================================
# LECTOR PRINCIPAL
# ============================================================
class ScreenReader:
    """Lector de pantalla DESCRIPTIVO por zonas."""

    def __init__(self):
        self.corriendo = False
        self.fps = 2
        self.intervalo = 1.0 / self.fps
        self.analizador = _AnalizadorFrame()

        self.cola_ocr = queue.Queue()
        self.cola_desc = queue.Queue()

        self.hilo_ocr = None
        self.hilo_desc = None
        self.hilo_lectura = None

        self.region = None
        self.titulo_ventana = None
        self.nombre_region = "Pantalla completa"
        self.frame_actual = 0

        self.callback_descripcion = None

        self.ultimo_hash = None
        self.umbral_cambio_descripcion = 0.08
        self.ultimo_tiempo_descripcion = 0
        self.min_segundos_entre_descripciones = 3.0
        self.max_segundos_sin_describir = 6.0

        self._primer_frame = True

        logger.info("ScreenReader (por zonas v4) inicializado")

    def listar_ventanas(self):
        if not HAS_PYGETWINDOW:
            return []
        try:
            return [v for v in gw.getAllTitles() if v.strip()]
        except Exception:
            return []

    def seleccionar_ventana(self, titulo):
        if not HAS_PYGETWINDOW:
            return False
        try:
            wins = gw.getWindowsWithTitle(titulo)
            if not wins:
                logger.warning(f"ScreenReader: ventana '{titulo}' no encontrada")
                return False
            w = wins[0]

            self.region = {
                'left': int(w.left), 'top': int(w.top),
                'width': int(w.width), 'height': int(w.height)
            }
            self.titulo_ventana = titulo
            self.nombre_region = titulo

            logger.info(
                f"ScreenReader: ventana seleccionada '{titulo}' "
                f"región={self.region}"
            )

            _traer_ventana_al_frente(titulo)
            return True
        except Exception as e:
            logger.error(f"ScreenReader: error seleccionando ventana: {e}")
            return False

    def usar_pantalla_completa(self):
        self.region = None
        self.titulo_ventana = None
        self.nombre_region = "Pantalla completa"

    def _hilo_descripcion_run(self):
        logger.info("HiloDescripcion: iniciado")
        while self.corriendo:
            try:
                datos = self.cola_desc.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                logger.info(f"HiloDescripcion: construyendo descripción del frame {datos['frame_num']}")
                descripcion = _construir_descripcion_por_zonas(datos)
                logger.info(f"HiloDescripcion: descripción construida ({len(descripcion)} chars)")

                if self.callback_descripcion:
                    logger.info("HiloDescripcion: llamando al callback...")
                    try:
                        self.callback_descripcion(descripcion)
                        logger.info("HiloDescripcion: callback ejecutado OK")
                    except Exception as e:
                        logger.error(f"Error en callback de descripción: {e}")
                else:
                    logger.warning("HiloDescripcion: NO hay callback configurado")
            except Exception as e:
                logger.error(f"Error construyendo descripción: {e}")

        logger.info("HiloDescripcion: detenido")

    def _bucle_lectura(self):
        logger.info(f"ScreenReader: bucle de lectura iniciado ({self.nombre_region})")

        with mss.mss() as sct:
            while self.corriendo:
                t_ini = time.perf_counter()

                if self.titulo_ventana and self.frame_actual > 0 and self.frame_actual % 20 == 0:
                    _traer_ventana_al_frente(self.titulo_ventana)
                    try:
                        if HAS_PYGETWINDOW:
                            wins = gw.getWindowsWithTitle(self.titulo_ventana)
                            if wins:
                                w = wins[0]
                                self.region = {
                                    'left': int(w.left), 'top': int(w.top),
                                    'width': int(w.width), 'height': int(w.height)
                                }
                    except Exception:
                        pass

                try:
                    if self.region is None:
                        monitor = sct.monitors[1]
                    else:
                        monitor = self.region
                    shot = sct.grab(monitor)
                except Exception as e:
                    logger.error(f"ScreenReader: error capturando: {e}")
                    time.sleep(1)
                    continue

                frame = np.array(shot)
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
                self.frame_actual += 1

                if self.frame_actual == 1:
                    logger.info(
                        f"ScreenReader: primer frame capturado "
                        f"({frame.shape[1]}x{frame.shape[0]})"
                    )

                objetos, cambio = self.analizador.analizar(frame)

                ahora = time.time()
                seg_desde_ultima = ahora - self.ultimo_tiempo_descripcion
                tiempo_suficiente = seg_desde_ultima >= self.min_segundos_entre_descripciones
                forzar_por_tiempo = seg_desde_ultima >= self.max_segundos_sin_describir

                try:
                    gris_small = cv2.resize(
                        cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36)
                    )
                    hash_actual = gris_small.astype(np.int16)
                except Exception:
                    hash_actual = None

                hubo_cambio = False
                if self.ultimo_hash is not None and hash_actual is not None:
                    diff = np.abs(hash_actual - self.ultimo_hash)
                    porc = np.sum(diff > 8) / diff.size
                    hubo_cambio = porc > self.umbral_cambio_descripcion
                self.ultimo_hash = hash_actual

                debe_describir = (
                    self._primer_frame or
                    cambio or
                    forzar_por_tiempo or
                    (hubo_cambio and tiempo_suficiente)
                )

                if debe_describir:
                    logger.info(
                        f"ScreenReader: enviando frame {self.frame_actual} a OCR "
                        f"(primer={self._primer_frame}, cambio={cambio}, "
                        f"forzado={forzar_por_tiempo}, hubo_cambio={hubo_cambio}, "
                        f"objetos={len(objetos)})"
                    )
                    self.cola_ocr.put({
                        'frame': frame,
                        'objetos': objetos,
                        'frame_num': self.frame_actual,
                        'cambio_escena': cambio,
                        'timestamp': datetime.now().strftime("%H:%M:%S"),
                    })
                    self.ultimo_tiempo_descripcion = ahora
                    self._primer_frame = False

                t_fin = time.perf_counter()
                espera = self.intervalo - (t_fin - t_ini)
                if espera > 0:
                    time.sleep(espera)

        logger.info("ScreenReader: bucle de lectura terminado")

    def capturar_una_vez(self):
        if not HAS_MSS:
            return "❌ mss no está instalado."
        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1] if self.region is None else self.region
                shot = sct.grab(monitor)
                frame = cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)
                return describir_frame_por_zonas(frame)
        except Exception as e:
            logger.error(f"capturar_una_vez: {e}")
            return f"❌ Error capturando pantalla: {e}"

    def iniciar(self, callback_descripcion=None):
        if self.corriendo:
            logger.warning("ScreenReader: ya está corriendo, no se reinicia")
            return False
        if not HAS_MSS:
            logger.error("ScreenReader: mss no disponible")
            return False

        logger.info(f"ScreenReader: iniciando con callback={'SÍ' if callback_descripcion else 'NO'}")
        self.callback_descripcion = callback_descripcion
        self.corriendo = True
        self.ultimo_hash = None
        self.ultimo_tiempo_descripcion = 0
        self._primer_frame = True

        self.hilo_ocr = _HiloOCR(self.cola_ocr, self.cola_desc)
        self.hilo_desc = threading.Thread(target=self._hilo_descripcion_run, daemon=True)

        self.hilo_ocr.start()
        self.hilo_desc.start()

        self.hilo_lectura = threading.Thread(target=self._bucle_lectura, daemon=True)
        self.hilo_lectura.start()

        logger.info(f"ScreenReader: iniciado en '{self.nombre_region}'")
        return True

    def detener(self):
        if not self.corriendo:
            return
        logger.info("ScreenReader: deteniendo...")
        self.corriendo = False
        if self.hilo_lectura:
            self.hilo_lectura.join(timeout=2)
        if self.hilo_ocr:
            self.hilo_ocr.detener()
            self.hilo_ocr.join(timeout=2)
        if self.hilo_desc:
            self.hilo_desc.join(timeout=2)

        for q in (self.cola_ocr, self.cola_desc):
            while not q.empty():
                try:
                    q.get_nowait()
                except Exception:
                    break
        logger.info("ScreenReader: detenido")