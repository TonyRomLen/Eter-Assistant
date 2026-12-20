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
        self.imagen = cv2.imread(ruta)
        if self.imagen is None:
            logger.error(f"X-Ray: no se pudo leer {ruta}")
            return False

        self.grises = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2GRAY)
        self.imagen_hsl = cv2.cvtColor(self.imagen, cv2.COLOR_BGR2HLS)
        logger.info(f"X-Ray: imagen cargada {self.imagen.shape}")
        return True

    # ============================================================
    # BORDES (versión vectorizada, rápida)
    # ============================================================
    def detectar_bordes(self):
        h = self.imagen_hsl[:, :, 0].astype(np.int16)
        s = self.imagen_hsl[:, :, 1].astype(np.int16)
        l = self.imagen_hsl[:, :, 2].astype(np.int16)
        g = self.grises.astype(np.int16)

        height, width = self.grises.shape
        es_borde_gris = np.zeros((height, width), dtype=bool)

        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                y1, y2 = max(0, dy), height + min(0, dy)
                x1, x2 = max(0, dx), width + min(0, dx)
                y1o, y2o = max(0, -dy), height + min(0, -dy)
                x1o, x2o = max(0, -dx), width + min(0, -dx)

                diff = np.abs(g[y1o:y2o, x1o:x2o] - g[y1:y2, x1:x2])
                es_borde_gris[y1:y2, x1:x2] |= (diff > self.umbral_gris)

        es_borde_hsl = np.zeros((height, width), dtype=bool)

        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                y1, y2 = max(0, dy), height + min(0, dy)
                x1, x2 = max(0, dx), width + min(0, dx)
                y1o, y2o = max(0, -dy), height + min(0, -dy)
                x1o, x2o = max(0, -dx), width + min(0, -dx)

                dh = np.abs(h[y1o:y2o, x1o:x2o] - h[y1:y2, x1:x2])
                ds = np.abs(s[y1o:y2o, x1o:x2o] - s[y1:y2, x1:x2])
                dl = np.abs(l[y1o:y2o, x1o:x2o] - l[y1:y2, x1:x2])

                es_borde_hsl[y1:y2, x1:x2] |= ((dh > self.umbral_hsl) |
                                               (ds > self.umbral_hsl) |
                                               (dl > self.umbral_hsl))

        self.bordes = ((es_borde_gris & es_borde_hsl) * 255).astype(np.uint8)
        logger.info(f"X-Ray: bordes detectados ({np.sum(self.bordes > 0):,} píxeles)")
        return self.bordes

    # ============================================================
    # CONTORNOS
    # ============================================================
    def extraer_contornos(self):
        contornos, _ = cv2.findContours(self.bordes, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        self.contornos = [c for c in contornos if cv2.contourArea(c) > self.area_minima]
        logger.info(f"X-Ray: {len(self.contornos)} contornos")
        return self.contornos

    # ============================================================
    # FIGURAS
    # ============================================================
    def analizar_figuras(self):
        self.figuras = []
        for i, cnt in enumerate(self.contornos):
            mascara = np.zeros(self.grises.shape, dtype=np.uint8)
            cv2.drawContours(mascara, [cnt], -1, 255, -1)
            coords = np.where(mascara == 255)
            if len(coords[0]) == 0:
                continue

            h_vals = self.imagen_hsl[coords[0], coords[1], 0]
            s_vals = self.imagen_hsl[coords[0], coords[1], 1]
            l_vals = self.imagen_hsl[coords[0], coords[1], 2]

            M = cv2.moments(cnt)
            cx = int(M['m10'] / M['m00']) if M['m00'] != 0 else 0
            cy = int(M['m01'] / M['m00']) if M['m00'] != 0 else 0

            area = len(coords[0])
            perimetro = cv2.arcLength(cnt, True)
            x, y, w, h = cv2.boundingRect(cnt)
            aspecto = w / h if h > 0 else 0
            compacidad = area / (perimetro ** 2) if perimetro > 0 else 0

            epsilon = 0.02 * perimetro
            approx = cv2.approxPolyDP(cnt, epsilon, True)

            self.figuras.append({
                'id': i,
                'contorno': cnt,
                'mascara': mascara,
                'coords': coords,
                'area': area,
                'perimetro': perimetro,
                'centro': (cx, cy),
                'paleta_hsl': (float(np.mean(h_vals)), float(np.mean(s_vals)), float(np.mean(l_vals))),
                'aspecto': aspecto,
                'compacidad': compacidad,
                'num_esquinas': len(approx),
                'w': w, 'h': h,
                'nivel_profundidad': 0,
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
            coords = fig['coords']
            y_min, y_max = np.min(coords[0]), np.max(coords[0])
            x_min, x_max = np.min(coords[1]), np.max(coords[1])
            alto = y_max - y_min + 1
            ancho = x_max - x_min + 1
            paso_y = max(1, alto // self.tamano_subzona)
            paso_x = max(1, ancho // self.tamano_subzona)

            gradientes = []
            for y in range(y_min, y_max + 1, paso_y):
                for x in range(x_min, x_max + 1, paso_x):
                    y_end = min(y + paso_y, y_max + 1)
                    x_end = min(x + paso_x, x_max + 1)
                    m = fig['mascara'][y:y_end, x:x_end]
                    if np.sum(m) == 0:
                        continue
                    l_sub = self.imagen_hsl[y:y_end, x:x_end, 2][m == 255]
                    if len(l_sub) > 0:
                        gradientes.append({
                            'x': (x + x_end) // 2,
                            'y': (y + y_end) // 2,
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
        for i, fig_a in enumerate(self.figuras):
            nivel = 0
            for j, fig_b in enumerate(self.figuras):
                if i == j:
                    continue
                inter = np.logical_and(fig_a['mascara'], fig_b['mascara'])
                if np.sum(inter) > 0:
                    nivel += 1
            fig_a['nivel_profundidad'] = nivel

        figuras_nivel_0 = [f for f in self.figuras if f['nivel_profundidad'] == 0]
        if figuras_nivel_0:
            height, width = self.grises.shape
            centro = (width // 2, height // 2)
            distancias = [np.hypot(f['centro'][0] - centro[0], f['centro'][1] - centro[1])
                          for f in figuras_nivel_0]
            idx = int(np.argmin(distancias))
            figuras_nivel_0[idx]['es_centro'] = True
        return self.figuras

    # ============================================================
    # RECONOCIMIENTO
    # ============================================================
    def reconocer_objetos(self):
        for fig in self.figuras:
            h, s, l = fig['paleta_hsl']
            color = self._nombre_color(h, s, l)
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

    def _nombre_color(self, h, s, l):
        if s < 20:
            if l > 80:
                return "Blanco"
            if l < 20:
                return "Negro"
            return "Gris"
        if h < 15 or h > 345:
            return "Rojo"
        if h < 45:
            return "Naranja"
        if h < 80:
            return "Amarillo"
        if h < 160:
            return "Verde"
        if h < 210:
            return "Cian"
        if h < 260:
            return "Azul"
        if h < 320:
            return "Violeta"
        return "Rosa"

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
        lineas.append(f"   • {n_nivel0} están en primer plano.")
        lineas.append(f"   • {n_planas} son planos (sin relieve).")
        lineas.append("")

        for fig in self.figuras:
            h, s, l = fig['paleta_hsl']
            lineas.append(f"🔹 OBJETO {fig['id']} (nivel {fig['nivel_profundidad']}):")
            lineas.append(f"   ▶ Nombre: {fig['nombre_objeto']}")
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

        lineas.append("=" * 60)
        self.informe = "\n".join(lineas)
        return self.informe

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
        self.detectar_bordes()
        self.extraer_contornos()
        self.analizar_figuras()
        self.calcular_gradientes()
        self.calcular_profundidad()
        self.reconocer_objetos()
        self.generar_informe()
        return self.informe