"""
Motor X-Ray de Éter.
Análisis topológico de imágenes: bordes, contornos, paletas, profundidad, gradientes.
Guardado en carpeta 'Informes visión artificial'.
"""

import os
import sys
import numpy as np
import cv2

from utils.logger import logger
from . import comun

MAX_LADO = 1600                     # las fotos grandes se reducen antes de analizar
MAX_FIGURAS = 150

try:
    import matplotlib
    matplotlib.use("Agg")  # backend sin GUI para evitar bloqueos
    import matplotlib.pyplot as plt
    HAS_MPL = True
except ImportError:
    HAS_MPL = False
    logger.warning("matplotlib no instalado. Los gráficos X-Ray no se generarán.")


class XRayEngine:
    """Analizador topológico de imágenes."""

    def __init__(self):
        self.umbral_gris = 5
        self.umbral_hsl = 10
        self.area_minima = 100
        self.tamano_subzona = 5

        # Carpeta de salida
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.carpeta_salida = os.path.join(base_dir, "Informes visión artificial")
        os.makedirs(self.carpeta_salida, exist_ok=True)

        # Estado
        self.ruta = None
        self.imagen = None
        self.grises = None
        self.imagen_hsl = None
        self.bordes = None
        self.contornos = []
        self.arbol = []             # jerarquía: ver comun.arbol_figuras
        self.figuras = []
        self.informe = ""

        logger.info(f"XRayEngine inicializado (salida: {self.carpeta_salida})")

    # ============================================================
    # CARGA
    # ============================================================
    def cargar_imagen(self, ruta):
        if not os.path.exists(ruta):
            logger.error(f"X-Ray: no existe la ruta {ruta}")
            return False

        self.ruta = ruta
        self.imagen = comun.leer_imagen(ruta)
        if self.imagen is None:
            logger.error(f"X-Ray: no se pudo leer {ruta}")
            return False
        self._usar(comun.reducir(self.imagen, MAX_LADO))
        return True

    def _usar(self, imagen):
        self.imagen = imagen
        self.grises = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2GRAY)
        self.imagen_hsl = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2HLS)
        logger.info(f"X-Ray: imagen cargada {self.imagen.shape}")

    # ============================================================
    # BORDES
    # ============================================================
    def detectar_bordes(self):
        self.bordes = comun.detectar_bordes(
            self.grises, self.imagen_hsl, self.umbral_gris, self.umbral_hsl)
        logger.info(f"X-Ray: bordes detectados ({np.sum(self.bordes > 0):,} píxeles)")
        return self.bordes

    # ============================================================
    # CONTORNOS
    # ============================================================
    def extraer_contornos(self):
        self.arbol = comun.arbol_figuras(self.bordes, self.area_minima, MAX_FIGURAS)
        self.contornos = [f['contorno'] for f in self.arbol]
        logger.info(f"X-Ray: {len(self.contornos)} contornos")
        return self.contornos

    # ============================================================
    # FIGURAS
    # ============================================================
    def analizar_figuras(self):
        self.figuras = []
        comun.recortar_mascaras(self.arbol)
        for i, nodo in enumerate(self.arbol):
            cnt = nodo['contorno']
            x, y, w, h = nodo['caja']

            M = cv2.moments(cnt)
            cx = int(M['m10'] / M['m00']) if M['m00'] != 0 else 0
            cy = int(M['m01'] / M['m00']) if M['m00'] != 0 else 0

            area = int(np.count_nonzero(nodo['mascara']))
            perimetro = cv2.arcLength(cnt, True)
            aspecto = w / h if h > 0 else 0
            compacidad = area / (perimetro ** 2) if perimetro > 0 else 0

            epsilon = 0.02 * perimetro
            approx = cv2.approxPolyDP(cnt, epsilon, True)

            self.figuras.append({
                'id': i,
                'contorno': cnt,
                'caja': nodo['caja'],
                'mascara': nodo['mascara'],
                'interior': nodo['interior'],
                'area': area,
                'perimetro': perimetro,
                'centro': (cx, cy),
                'paleta_hsl': comun.hsl_de_pixeles(
                    self.imagen[y:y+h, x:x+w][nodo['interior'] > 0]),   # sin lo que contiene
                'aspecto': aspecto,
                'compacidad': compacidad,
                'num_esquinas': len(approx),
                'w': w, 'h': h,
                'nivel_profundidad': 0,
                'padre': nodo['padre'],
                'gradiente': {'tiene_sombra': False},
                'es_centro': False,
                'nombre_objeto': "Desconocido",
                'color_nombre': "Desconocido",
                'forma': "Desconocida",
            })
        logger.info(f"X-Ray: {len(self.figuras)} figuras analizadas")
        return self.figuras

    # ============================================================
    # GRADIENTES
    # ============================================================
    def calcular_gradientes(self):
        for fig in self.figuras:
            mascara = fig['interior']
            x0, y0, ancho_caja, alto_caja = fig['caja']
            luz = self.imagen_hsl[y0:y0+alto_caja, x0:x0+ancho_caja, 1]     # OpenCV guarda H, L, S
            coords = np.where(mascara == 255)
            y_min, y_max = int(coords[0].min()), int(coords[0].max())
            x_min, x_max = int(coords[1].min()), int(coords[1].max())
            alto = y_max - y_min + 1
            ancho = x_max - x_min + 1
            paso_y = max(1, alto // self.tamano_subzona)
            paso_x = max(1, ancho // self.tamano_subzona)

            gradientes = []
            for y in range(y_min, y_max + 1, paso_y):
                for x in range(x_min, x_max + 1, paso_x):
                    y_end = min(y + paso_y, y_max + 1)
                    x_end = min(x + paso_x, x_max + 1)
                    m = mascara[y:y_end, x:x_end]
                    if np.sum(m) == 0:
                        continue
                    l_sub = luz[y:y_end, x:x_end][m == 255]
                    if len(l_sub) > 0:
                        gradientes.append({
                            'x': x0 + (x + x_end) // 2,
                            'y': y0 + (y + y_end) // 2,
                            'l': float(np.mean(l_sub)),
                        })

            if len(gradientes) > 1:
                l_vals = [g['l'] for g in gradientes]
                l_max, l_min = max(l_vals), min(l_vals)
                if l_max - l_min > 20:
                    idx_max = l_vals.index(l_max)
                    idx_min = l_vals.index(l_min)
                    fig['gradiente'] = {
                        'tiene_sombra': True,
                        'origen': (gradientes[idx_max]['x'], gradientes[idx_max]['y']),
                        'destino': (gradientes[idx_min]['x'], gradientes[idx_min]['y']),
                    }
                else:
                    fig['gradiente'] = {'tiene_sombra': False, 'tipo': 'plano'}
            else:
                fig['gradiente'] = {'tiene_sombra': False, 'tipo': 'plano'}
        return self.figuras

    # ============================================================
    # PROFUNDIDAD
    # ============================================================
    def calcular_profundidad(self):
        """Nivel = con cuántas figuras se encima. 0 = primer plano, sin nada más."""
        for fig in self.figuras:
            fig['nivel_profundidad'] = 0
        for i, a in enumerate(self.figuras):
            for b in self.figuras[i + 1:]:
                if comun.se_enciman(a, b):
                    a['nivel_profundidad'] += 1
                    b['nivel_profundidad'] += 1

        figuras_nivel_0 = [f for f in self.figuras if f['nivel_profundidad'] == 0]
        if figuras_nivel_0:
            height, width = self.grises.shape
            centro = (width // 2, height // 2)
            distancias = [np.hypot(f['centro'][0] - centro[0], f['centro'][1] - centro[1])
                          for f in figuras_nivel_0]
            figuras_nivel_0[int(np.argmin(distancias))]['es_centro'] = True
        return self.figuras

    # ============================================================
    # RECONOCIMIENTO
    # ============================================================
    def reconocer_objetos(self):
        for fig in self.figuras:
            h, s, l = fig['paleta_hsl']
            color = comun.nombre_color(h, s, l)
            forma = self._clasificar_forma(fig)
            fig['color_nombre'] = color
            fig['forma'] = forma
            fig['nombre_objeto'] = f"{color} {forma}"
        return self.figuras

    def _clasificar_forma(self, fig):
        num = fig['num_esquinas']
        if fig['perimetro'] > 0 and fig['area'] / (fig['perimetro'] ** 2) < 0.01:
            return "Línea"
        if num == 3:
            return "Triángulo"
        if num == 4:
            return "Cuadrado" if 0.85 < fig['aspecto'] < 1.15 else "Rectángulo"
        if num == 5:
            return "Pentágono"
        if num == 6:
            return "Hexágono"
        if num > 6:
            return "Círculo" if fig['compacidad'] > 0.07 else f"Polígono de {num} lados"
        return "Forma irregular"

    # ============================================================
    # INFORME
    # ============================================================
    def generar_informe(self):
        if not self.figuras:
            self.informe = "No se detectaron figuras en la imagen."
            return self.informe

        lineas = []
        lineas.append("=" * 60)
        lineas.append("INFORME X-RAY — ANÁLISIS TOPOLÓGICO")
        lineas.append("=" * 60)
        lineas.append(f"Archivo: {os.path.basename(self.ruta)}")
        lineas.append(f"Dimensiones: {self.imagen.shape}")
        lineas.append("")

        n_figuras = len(self.figuras)
        n_nivel0 = len([f for f in self.figuras if f['nivel_profundidad'] == 0])
        n_planas = len([f for f in self.figuras if not f['gradiente'].get('tiene_sombra', False)])

        lineas.append(f"📌 La imagen muestra {n_figuras} objetos.")
        lineas.append(f"   • {n_nivel0} están en primer plano (nivel 0).")
        lineas.append(f"   • {n_planas} son planos (sin relieve).")
        lineas.append("")

        for fig in self.figuras:
            h, s, l = fig['paleta_hsl']
            lineas.append(f"🔹 OBJETO {fig['id']} (nivel {fig['nivel_profundidad']}):")
            lineas.append(f"   ▶ Nombre: {fig['nombre_objeto']}")
            if fig.get('contexto'):
                lineas.append(f"   ▶ Contexto (modelo): {fig['contexto']}")
            if fig['padre'] is not None:
                lineas.append(f"   ▶ Dentro de: OBJETO {fig['padre']}")
            hijas = [str(f['id']) for f in self.figuras if f['padre'] == fig['id']]
            if hijas:
                lineas.append(f"   ▶ Contiene: OBJETO {', '.join(hijas)}")
            lineas.append(f"   ▶ Color: {fig['color_nombre']} (H:{h:.0f}° S:{s:.0f}% L:{l:.0f}%)")
            lineas.append(f"   ▶ Forma: {fig['forma']}")
            lineas.append(f"   ▶ Tamaño: {fig['area']} px")
            lineas.append(f"   ▶ Ubicación: ({fig['centro'][0]}, {fig['centro'][1]})")
            if fig['gradiente'].get('tiene_sombra', False):
                o = fig['gradiente']['origen']
                d = fig['gradiente']['destino']
                lineas.append(f"   ▶ Sombra: Sí (luz desde {o} hacia {d})")
            else:
                lineas.append("   ▶ Sombra: No")
            if fig.get('es_centro', False):
                lineas.append("   ⭐ ES EL CENTRO DE LA FOTO")
            lineas.append("")

        lineas.append("📌 RESUMEN:")
        centro = next((f for f in self.figuras if f['es_centro']), None)
        if centro:
            lineas.append(f"   ▶ El objeto principal es un {centro['nombre_objeto']}, el más cercano al centro.")
            if centro['gradiente'].get('tiene_sombra', False):
                lineas.append(f"   ▶ La luz proviene de {centro['gradiente']['origen']} "
                              f"y proyecta sombra hacia {centro['gradiente']['destino']}.")
        else:
            lineas.append("   ▶ No se detectó un objeto central claro.")
        if len(self.figuras) >= MAX_FIGURAS:
            lineas.append(f"   ▶ Había más figuras: solo se analizaron las {MAX_FIGURAS} más grandes.")
        lineas.append("")
        lineas.append("=" * 60)
        self.informe = "\n".join(lineas)
        return self.informe

    # ============================================================
    # DESCRIPCIÓN
    # ============================================================
    def describir(self, maximo=40) -> str:
        """Figuras principales en árbol: la sangría es la jerarquía (qué está dentro de qué)."""
        alto, ancho = self.grises.shape
        minimo = self.grises.size * 0.002       # sin letras ni motas; el informe sí las lista
        lineas = []

        def _rama(padre, sangria):
            for f in self.figuras:
                if f['padre'] != padre or f['area'] < minimo or len(lineas) >= maximo:
                    continue
                cx, cy = f['centro']
                luz = ""
                if f['gradiente'].get('tiene_sombra'):
                    (x1, y1), (x2, y2) = f['gradiente']['origen'], f['gradiente']['destino']
                    desde, hacia = comun.zona(x1, y1, ancho, alto), comun.zona(x2, y2, ancho, alto)
                    luz = f", luz desde {desde} hacia {hacia}" if desde != hacia else ", con sombra"
                lineas.append(
                    f"{'  ' * sangria}- #{f['id']} {f['nombre_objeto']}"
                    f"{' = ' + f['contexto'] if f.get('contexto') else ''} (profundidad {f['nivel_profundidad']}), "
                    f"{f['area'] * 100 / self.grises.size:.1f}% de la imagen, "
                    f"{comun.zona(cx, cy, ancho, alto)}{luz}{', CENTRO' if f['es_centro'] else ''}")
                _rama(f['id'], sangria + 1)

        _rama(None, 0)
        return "\n".join(lineas)

    def principales(self, maximo):
        """[(número, contorno)] de las figuras más grandes."""
        return [(f['id'], f['contorno']) for f in self.figuras[:maximo]
                if f['area'] >= self.grises.size * 0.002]

    def pistas(self, numeros):
        """{número: tamaño y qué otras figuras contiene}"""
        salida = {}
        for f in self.figuras:
            if f['id'] in numeros:
                hijas = [str(h['id']) for h in self.figuras if h['padre'] == f['id'] and h['id'] in numeros]
                salida[f['id']] = (f"{f['area'] * 100 / self.grises.size:.1f}% de la imagen"
                                   + (f", contiene a {', '.join(hijas)}" if hijas else ""))
        return salida

    def poner_contexto(self, nombres):
        """nombres: {número de figura: qué es}. Solo añade; las medidas no cambian."""
        for f in self.figuras:
            f['contexto'] = nombres.get(f['id'])
        self.generar_informe()

    def leer_texto(self) -> str:
        """Texto de la imagen agrupado por zonas."""
        alto, ancho = self.grises.shape
        zonas = {}
        for texto, cx, cy in comun.leer_texto(self.imagen, self.bordes):
            zonas.setdefault(comun.zona(cx, cy, ancho, alto), []).append(texto[:200])
        return "\n".join(f"[{z}] " + " | ".join(textos[:30]) for z, textos in zonas.items())

    # ============================================================
    # GUARDAR
    # ============================================================
    def guardar_informe(self, nombre="informe_vision.txt"):
        ruta = os.path.join(self.carpeta_salida, nombre)
        try:
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(self.informe)
            logger.info(f"X-Ray: informe guardado en {ruta}")
            return ruta
        except Exception as e:
            logger.error(f"X-Ray: error guardando informe: {e}")
            return None

    def visualizar_y_guardar(self, nombre="informe_grafico.png"):
        if not HAS_MPL or not self.figuras:
            return None
        try:
            fig, axes = plt.subplots(1, 4, figsize=(20, 6))

            axes[0].imshow(cv2.cvtColor(self.imagen, cv2.COLOR_BGR2RGB))
            axes[0].set_title("Original")
            axes[0].axis("off")

            axes[1].imshow(self.bordes, cmap="gray")
            axes[1].set_title("Bordes")
            axes[1].axis("off")

            img_obj = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2RGB)
            for fig_ in self.figuras:
                color = (0, 255, 0) if fig_['nivel_profundidad'] == 0 else (255, 0, 0)
                cv2.drawContours(img_obj, [fig_['contorno']], -1, color, 2)
                cv2.circle(img_obj, fig_['centro'], 5, (0, 0, 255), -1)
            axes[2].imshow(img_obj)
            axes[2].set_title("Objetos + Profundidad")
            axes[2].axis("off")

            img_grad = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2RGB)
            for fig_ in self.figuras:
                if fig_['gradiente'].get('tiene_sombra', False):
                    cv2.arrowedLine(img_grad, fig_['gradiente']['origen'],
                                    fig_['gradiente']['destino'], (0, 255, 255), 2)
            axes[3].imshow(img_grad)
            axes[3].set_title("Gradientes de Luz")
            axes[3].axis("off")

            plt.tight_layout()
            ruta = os.path.join(self.carpeta_salida, nombre)
            plt.savefig(ruta, dpi=120, bbox_inches="tight")
            plt.close(fig)
            logger.info(f"X-Ray: gráfico guardado en {ruta}")
            return ruta
        except Exception as e:
            logger.error(f"X-Ray: error generando gráfico: {e}")
            return None

    # ============================================================
    # FLUJO COMPLETO
    # ============================================================
    def analizar(self, ruta_imagen):
        if not self.cargar_imagen(ruta_imagen):
            return None
        return self._analizar()

    def analizar_captura(self, frame):
        """Lo mismo, sobre una imagen que ya está en memoria."""
        self.ruta = "captura"
        self._usar(frame)
        return self._analizar()

    def _analizar(self):
        self.detectar_bordes()
        self.extraer_contornos()
        self.analizar_figuras()
        self.calcular_gradientes()
        self.calcular_profundidad()
        self.reconocer_objetos()
        return self.generar_informe()
