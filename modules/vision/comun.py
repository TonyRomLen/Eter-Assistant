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
    if s < 20:
        return "Blanco" if l > 80 else "Negro" if l < 20 else "Gris"
    for limite, nombre in ((15, "Rojo"), (45, "Naranja"), (80, "Amarillo"), (160, "Verde"), (210, "Cian"),
                           (260, "Azul"), (320, "Violeta/Morado"), (345.01, "Rosa/Magenta")):
        if h < limite:
            return nombre
    return "Rojo"


# ============================================================
# BORDES
# ============================================================
def detectar_bordes(grises, imagen_hsl, umbral_gris, umbral_hsl):
    """
    Un píxel es borde si se distingue de algún vecino (3x3) en más de umbral_gris
    Y, además, en más de umbral_hsl en alguno de los canales H, L o S.

    La mayor diferencia con un vecino es la que hay con el máximo o con el mínimo
    del vecindario: da lo mismo que comparar los 8 uno por uno, pero en dos pasadas.
    """
    def _difiere(canales, umbral):
        vecinos = np.ones((3, 3), np.uint8)
        return cv2.max(cv2.subtract(cv2.dilate(canales, vecinos), canales),
                       cv2.subtract(canales, cv2.erode(canales, vecinos))) > umbral

    return ((_difiere(grises, umbral_gris) & _difiere(imagen_hsl, umbral_hsl).any(axis=2)) * 255).astype(np.uint8)


def porcentaje_cambio(antes, ahora, umbral_gris):
    """Parte de la imagen (0 a 1) cuyo gris cambió más de umbral_gris."""
    if antes.shape != ahora.shape:
        return 1.0
    return float(np.mean(cv2.absdiff(antes, ahora) > umbral_gris))


def zona(cx, cy, ancho, alto):
    """En qué parte de la imagen está un punto, en una cuadrícula de 3x3."""
    fila = ("arriba", "en medio", "abajo")[min(2, int(cy) * 3 // alto)]
    return f"{fila} {('izquierda', 'centro', 'derecha')[min(2, int(cx) * 3 // ancho)]}"


# ============================================================
# JERARQUÍA
# ============================================================
def arbol_figuras(bordes, area_minima, maximo):
    """
    Figuras ordenadas de mayor a menor, con su lugar en el árbol de contornos:
    [{contorno, area, padre}]. `padre` es el índice de la figura que la contiene, o None.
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
        figuras.append({"contorno": contornos[i], "area": areas[i], "padre": padre})
    return figuras


def _mismo_borde(a, b, margen=8):
    xa, ya, wa, ha = cv2.boundingRect(a)
    xb, yb, wb, hb = cv2.boundingRect(b)
    cerca = max(abs(xa - xb), abs(ya - yb), abs(xa + wa - xb - wb), abs(ya + ha - yb - hb)) <= margen
    return cerca and cv2.contourArea(a) > 0.6 * cv2.contourArea(b)


def recortar_mascaras(figuras):
    """
    Añade a cada figura su `caja` (x, y, w, h) y, recortadas a ella, su `mascara`
    y su `interior`: la máscara sin las figuras que contiene ni el borde, cuyo
    difuminado mezcla colores y parece sombra.
    """
    for f in figuras:
        x, y, w, h = f["caja"] = cv2.boundingRect(f["contorno"])
        f["mascara"] = np.zeros((h, w), np.uint8)
        cv2.drawContours(f["mascara"], [f["contorno"]], -1, 255, -1, offset=(-x, -y))
        f["interior"] = f["mascara"].copy()
    for f in figuras:
        if f["padre"] is not None:
            padre = figuras[f["padre"]]
            x, y, _, _ = padre["caja"]
            cv2.drawContours(padre["interior"], [f["contorno"]], -1, 0, -1, offset=(-x, -y))
    for f in figuras:
        if not f["interior"].any():     # tapada por completo
            f["interior"] = f["mascara"]
        for lado in (7, 5, 3):          # las pequeñas no aguantan quitarles tanto
            sin_borde = cv2.erode(f["interior"], np.ones((lado, lado), np.uint8),
                                  borderType=cv2.BORDER_CONSTANT, borderValue=0)
            if sin_borde.any():
                f["interior"] = sin_borde
                break


def se_enciman(a, b):
    """¿Comparten algún píxel las máscaras de dos figuras?"""
    xa, ya, wa, ha = a["caja"]
    xb, yb, wb, hb = b["caja"]
    x1, y1, x2, y2 = max(xa, xb), max(ya, yb), min(xa + wa, xb + wb), min(ya + ha, yb + hb)
    if x1 >= x2 or y1 >= y2:
        return False
    return bool(np.any(a["mascara"][y1-ya:y2-ya, x1-xa:x2-xa] & b["mascara"][y1-yb:y2-yb, x1-xb:x2-xb]))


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


def leer_texto(frame, bordes, con_caja=False):
    """
    Renglones de texto: [(texto, centro_x, centro_y)], o con con_caja también (x, y, w, h).

    Las figuras con tamaño de letra se juntan en renglones; cada renglón se recorta,
    se pasa a blanco y negro con su propio umbral (Otsu) y se lee. Para no abrir
    Tesseract cien veces, los recortes van apilados en una sola hoja.
    """
    if not HAS_TESSERACT:
        return []
    alto, ancho = bordes.shape
    letras = np.zeros_like(bordes)
    for c in cv2.findContours(bordes, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        # Un rectángulo lleno y ancho es un botón, no una letra: se leen las de dentro
        boton = h > 16 and w > 1.5 * h and cv2.contourArea(c) > 0.8 * w * h
        if h <= 70 and w <= 12 * h + 20 and w * h >= 12 and not boton:
            margen = max(7, int(min(h, 40) * 0.7))
            cv2.rectangle(letras, (x - margen, y), (x + w + margen, y + h), 255, -1)

    grises = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    tiras, origen, fondo = [], [], 10
    for c in cv2.findContours(letras, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if h < 8 or w < 12:
            continue
        y1, y2 = max(0, y - 3), min(alto, y + h + 3)
        recorte = grises[y1:y2, x:x+w]
        escala = 2 if h < 45 else 1
        recorte = cv2.resize(recorte, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
        _, tira = cv2.threshold(recorte, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        if tira.mean() < 127:           # letras claras sobre fondo oscuro
            tira = 255 - tira
        if fondo + tira.shape[0] > 30000:   # tope de alto de Tesseract
            break
        tiras.append((fondo, tira))
        origen.append((fondo, fondo + tira.shape[0], x + w // 2, y + h // 2, (x, y, w, h)))
        fondo += tira.shape[0] + 24
    if not tiras:
        return []
    hoja = np.full((fondo, max(t.shape[1] for _, t in tiras) + 40), 255, np.uint8)
    for y, tira in tiras:
        hoja[y:y+tira.shape[0], 20:20+tira.shape[1]] = tira

    try:
        d = pytesseract.image_to_data(hoja, lang=_idioma_ocr(), config="--psm 6",
                                      output_type=pytesseract.Output.DICT)
    except Exception as e:
        logger.error(f"OCR: {e}")
        return []
    palabras = {}
    for i, palabra in enumerate(d["text"]):
        if palabra.strip() and float(d["conf"][i]) >= 50:
            centro = d["top"][i] + d["height"][i] / 2
            n = next((n for n, (y1, y2, *_) in enumerate(origen) if y1 - 8 <= centro <= y2 + 8), None)
            if n is not None:
                palabras.setdefault(n, []).append((d["line_num"][i], d["left"][i], palabra))
    salida = []
    for n, lista in palabras.items():
        texto = " ".join(p for _, _, p in sorted(lista))
        if sum(c.isalnum() for c in texto) >= 2:
            salida.append((texto, origen[n][2], origen[n][3]) + ((origen[n][4],) if con_caja else ()))
    return sorted(salida, key=lambda t: (t[2] // 12, t[1]))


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
