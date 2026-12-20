"""Utilidades compartidas de visión: leer imágenes, colores, OCR y captura."""

import ctypes
import os
import threading
import time

import cv2
import numpy as np

from utils.logger import logger

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False
    logger.warning("mss no instalado. La captura de pantalla no funcionará.")

try:
    import pytesseract
    HAS_TESSERACT = True
    _RUTA_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    if os.path.exists(_RUTA_TESSERACT):
        pytesseract.pytesseract.tesseract_cmd = _RUTA_TESSERACT
except ImportError:
    HAS_TESSERACT = False
    logger.warning("pytesseract no instalado. El OCR no funcionará.")

try:
    import win32con
    import win32gui
    import win32process
    import win32ui
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

LADO_MODELO = 1280                  # lado mayor de las imágenes que ve el modelo
_captura_lock = threading.Lock()


# ============================================================
# IMÁGENES
# ============================================================
def leer_imagen(ruta):
    """Como cv2.imread, pero también abre rutas con acentos o ñ."""
    try:
        return cv2.imdecode(np.fromfile(ruta, np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error) as e:
        logger.error(f"No se pudo leer {ruta}: {e}")
        return None


def reducir(img, lado):
    alto, ancho = img.shape[:2]
    escala = lado / max(alto, ancho)
    if escala >= 1:
        return img
    return cv2.resize(img, (max(1, int(ancho * escala)), max(1, int(alto * escala))),
                      interpolation=cv2.INTER_AREA)


def a_jpeg(img, lado=LADO_MODELO) -> bytes:
    ok, datos = cv2.imencode(".jpg", reducir(img, lado), [cv2.IMWRITE_JPEG_QUALITY, 88])
    return datos.tobytes() if ok else b""


def fotogramas(ruta_video, cantidad=6):
    """Fotogramas repartidos por todo el video: [(segundo, imagen)]."""
    cap = cv2.VideoCapture(ruta_video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    salida = []
    for i in range(cantidad):
        n = int(total * (i + 0.5) / cantidad)
        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, img = cap.read()
        if ok:
            salida.append((n / fps, img))
    cap.release()
    return salida


# ============================================================
# COLORES
# ============================================================
def hsl_de_pixeles(pixeles_bgr):
    """Color medio de unos píxeles BGR -> (H 0-360, S 0-100, L 0-100)."""
    medio = np.uint8([[np.mean(pixeles_bgr, axis=0)]])
    # OpenCV entrega H (0-180), L, S (0-255), en ese orden
    h, l, s = (float(v) for v in cv2.cvtColor(medio, cv2.COLOR_BGR2HLS)[0][0])
    return h * 2, s / 2.55, l / 2.55


def nombre_color(h, s, l):
    if l < 10:
        return "negro"
    if l > 94:
        return "blanco"
    if s < 12:
        return "gris"
    if h < 15 or h > 345:
        return "rojo"
    if h < 45:
        return "café" if l < 35 else "naranja"
    if h < 70:
        return "amarillo"
    if h < 165:
        return "verde"
    if h < 200:
        return "cian"
    if h < 255:
        return "azul"
    if h < 320:
        return "violeta"
    return "rosa"


# ============================================================
# JERARQUÍA Y PROFUNDIDAD
# ============================================================
def arbol_figuras(bordes, area_minima, maximo):
    """
    Figuras ordenadas de mayor a menor, con su lugar en el árbol de contornos:
    [{contorno, area, padre, nivel}]. `padre` es el índice de la figura que la
    contiene (o None) y `nivel` cuántas figuras tiene detrás: 0 = base.
    """
    contornos, jerarquia = cv2.findContours(bordes, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if jerarquia is None:
        return []
    padres = jerarquia[0][:, 3]
    areas = [cv2.contourArea(c) for c in contornos]
    figuras, indice = [], {}
    for i in sorted(range(len(contornos)), key=lambda i: -areas[i]):
        if areas[i] <= area_minima or len(figuras) >= maximo:
            break
        p = padres[i]
        while p != -1 and p not in indice:
            p = padres[p]
        padre = indice[p] if p != -1 else None
        # Un mismo objeto deja dos contornos: el de fuera y el de dentro del borde
        if padre is not None and _mismo_borde(contornos[i], figuras[padre]["contorno"]):
            indice[i] = padre
            continue
        indice[i] = len(figuras)
        figuras.append({
            "contorno": contornos[i], "area": areas[i], "padre": padre,
            "nivel": 0 if padre is None else figuras[padre]["nivel"] + 1,
        })
    return figuras


def _mismo_borde(a, b, margen=8):
    xa, ya, wa, ha = cv2.boundingRect(a)
    xb, yb, wb, hb = cv2.boundingRect(b)
    cerca = max(abs(xa - xb), abs(ya - yb), abs(xa + wa - xb - wb), abs(ya + ha - yb - hb)) <= margen
    return cerca and cv2.contourArea(a) > 0.6 * cv2.contourArea(b)


def mascaras_propias(figuras, forma):
    """Máscara de cada figura sin lo que tiene encima (sus hijas)."""
    mascaras = []
    for f in figuras:
        m = np.zeros(forma, np.uint8)
        cv2.drawContours(m, [f["contorno"]], -1, 255, -1)
        mascaras.append(m)
    propias = [m.copy() for m in mascaras]
    for i, f in enumerate(figuras):
        if f["padre"] is not None:
            propias[f["padre"]][mascaras[i] > 0] = 0
    # Si las hijas la tapan por completo, se usa entera
    return [p if p.any() else m for p, m in zip(propias, mascaras)]


# ============================================================
# OCR
# ============================================================
_idioma = None


def _idioma_ocr():
    """spa+eng si el español está instalado; si no, solo inglés."""
    global _idioma
    if _idioma is None:
        try:
            _idioma = "spa+eng" if "spa" in pytesseract.get_languages() else "eng"
        except Exception:
            _idioma = "eng"
    return _idioma


def leer_texto(frame):
    """Renglones de texto de la imagen: [(texto, centro_x, centro_y)]."""
    if not HAS_TESSERACT:
        return []
    try:
        d = pytesseract.image_to_data(frame[:, :, ::-1], lang=_idioma_ocr(),
                                      output_type=pytesseract.Output.DICT)
    except Exception as e:
        logger.error(f"OCR: {e}")
        return []
    renglones = {}
    for i, palabra in enumerate(d["text"]):
        if palabra.strip() and float(d["conf"][i]) >= 50:
            clave = d["block_num"][i], d["par_num"][i], d["line_num"][i]
            renglones.setdefault(clave, []).append(i)
    salida = []
    for indices in renglones.values():
        texto = " ".join(d["text"][i] for i in indices)
        if sum(c.isalnum() for c in texto) < 2:
            continue
        x1 = min(d["left"][i] for i in indices)
        x2 = max(d["left"][i] + d["width"][i] for i in indices)
        y1 = min(d["top"][i] for i in indices)
        y2 = max(d["top"][i] + d["height"][i] for i in indices)
        salida.append((texto, (x1 + x2) // 2, (y1 + y2) // 2))
    return salida


# ============================================================
# CAPTURA
# ============================================================
def _ventanas():
    """[(hwnd, titulo, pid)] de las ventanas visibles con título."""
    if not HAS_WIN32:
        return []
    salida = []

    def _cada(hwnd, _):
        titulo = win32gui.GetWindowText(hwnd).strip()
        if titulo and win32gui.IsWindowVisible(hwnd):
            salida.append((hwnd, titulo, win32process.GetWindowThreadProcessId(hwnd)[1]))
        return True

    win32gui.EnumWindows(_cada, None)
    return salida


def listar_ventanas():
    """Títulos de ventanas ajenas a Éter."""
    ignorar = {"Program Manager", "Windows Input Experience", "Experiencia de entrada de Windows"}
    titulos = [t for _, t, pid in _ventanas() if pid != os.getpid() and t not in ignorar]
    return list(dict.fromkeys(titulos))


def buscar_ventana(titulo):
    """hwnd de la ventana: primero el título exacto, luego parecido."""
    ajenas = [(h, t) for h, t, pid in _ventanas() if pid != os.getpid()]
    buscado = titulo.lower()
    return next((h for h, t in ajenas if t.lower() == buscado),
                next((h for h, t in ajenas if buscado in t.lower()), None))


def capturar_ventana(hwnd):
    """Fotografía una ventana aunque esté tapada y sin quitarle el foco a nadie."""
    if not HAS_WIN32 or not win32gui.IsWindow(hwnd):
        return None
    if win32gui.IsIconic(hwnd):     # minimizada: no hay nada dibujado
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
        time.sleep(0.5)
    izq, arr, der, aba = win32gui.GetWindowRect(hwnd)
    ancho, alto = der - izq, aba - arr
    if ancho < 10 or alto < 10:
        return None

    dc_ventana = win32gui.GetWindowDC(hwnd)
    origen = win32ui.CreateDCFromHandle(dc_ventana)
    destino = origen.CreateCompatibleDC()
    mapa = win32ui.CreateBitmap()
    try:
        mapa.CreateCompatibleBitmap(origen, ancho, alto)
        destino.SelectObject(mapa)
        # 2 = PW_RENDERFULLCONTENT: necesario para navegadores
        ok = ctypes.windll.user32.PrintWindow(hwnd, destino.GetSafeHdc(), 2)
        datos = np.frombuffer(mapa.GetBitmapBits(True), np.uint8).reshape(alto, ancho, 4)
        frame = cv2.cvtColor(datos, cv2.COLOR_BGRA2BGR)
    finally:
        destino.DeleteDC()
        origen.DeleteDC()
        win32gui.ReleaseDC(hwnd, dc_ventana)
        win32gui.DeleteObject(mapa.GetHandle())
    if ok and frame.std() > 1:
        return frame
    # Algunas apps no se dejan: recortar lo que se ve en pantalla
    return capturar_pantalla({"left": izq, "top": arr, "width": ancho, "height": alto})


def capturar_pantalla(region=None):
    """Captura la pantalla sin que salga la propia ventana de Éter."""
    if not HAS_MSS:
        return None
    with _captura_lock:
        propias = [h for h, _, pid in _ventanas() if pid == os.getpid()]
        afinidad = ctypes.windll.user32.SetWindowDisplayAffinity if propias else None
        try:
            for h in propias:
                afinidad(h, 0x11)   # WDA_EXCLUDEFROMCAPTURE
            if propias:
                time.sleep(0.12)
            with mss.mss() as sct:
                foto = sct.grab(region or sct.monitors[1])
            return cv2.cvtColor(np.array(foto), cv2.COLOR_BGRA2BGR)
        finally:
            for h in propias:
                afinidad(h, 0)
