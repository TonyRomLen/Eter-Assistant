"""
Motor de análisis de video de Éter (basado en V8).
Detección de movimiento de cámara, trayectorias, capítulos y HUD neón.
"""

import os
import sys
import math
import random
import numpy as np
import cv2

from utils.logger import logger
from . import comun

MAX_LADO = 960                      # los videos grandes se analizan reducidos


class VideoAnalyzer:
    """Analizador topológico de video con detección de movimiento de cámara."""

    def __init__(self):
        # Carpeta de salida
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.carpeta_salida = os.path.join(base_dir, "Informes visión artificial")
        os.makedirs(self.carpeta_salida, exist_ok=True)

        # Estado del análisis
        self.ruta = None
        self.cap = None
        self.video_writer = None
        self.fps = 30
        self.ancho = 0
        self.alto = 0
        self.total_frames = 0
        self.frames_procesados = 0
        self.version = 1
        self.nombre_video_salida = None
        self.nombre_informe_salida = None
        self.informe = ""

        # Parámetros
        self.umbral_gris = 5
        self.umbral_hsl = 10
        self.area_minima = 100
        self.umbral_similitud = 0.5
        self.umbral_movimiento = 0.10
        self.umbral_cambio_escena_a = 0.20
        self.umbral_cambio_area = 0.10
        self.umbral_similitud_forma = 0.7
        self.umbral_cambio_area_objeto = 0.05
        self.umbral_agrupamiento = 0.10
        self.umbral_porcentaje_camara = 0.75

        self.frame_parpadeo = 0
        self.capitulos = []
        self.capitulo_actual = self._nuevo_capitulo(0)

        logger.info(f"VideoAnalyzer inicializado (salida: {self.carpeta_salida})")

    def _nuevo_capitulo(self, inicio):
        return {
            'inicio': inicio,
            'trayectorias': {},
            'puntos_silueta': {},
            'cambios_luz': {},
            'colores': {},
            'posiciones_iniciales': {},
            'caras': {},
            'profundidades': {},
            'volumenes': {},
            'movimientos_z': {},
            'nombres': {},
            'movimiento_camara': [],
            'outliers_movimiento': [],
        }

    # ============================================================
    # NOMBRES ÚNICOS
    # ============================================================
    def _generar_nombres_unicos(self):
        nombre = os.path.splitext(os.path.basename(self.ruta))[0]
        nombre = "".join(c for c in nombre if c.isalnum() or c in (' ', '_', '-')).strip().replace(' ', '_')
        if not nombre:
            nombre = "video"

        version = 1
        while True:
            txt = f"analisis_topologico_{nombre}_v{version}.txt"
            mp4 = f"video_analizado_{nombre}_v{version}.mp4"
            if (not os.path.exists(os.path.join(self.carpeta_salida, txt)) and
                not os.path.exists(os.path.join(self.carpeta_salida, mp4))):
                break
            version += 1

        self.nombre_informe_salida = os.path.join(self.carpeta_salida, txt)
        self.nombre_video_salida = os.path.join(self.carpeta_salida, mp4)
        self.version = version

    # ============================================================
    # ABRIR
    # ============================================================
    def abrir_video(self, ruta):
        if not os.path.exists(ruta):
            logger.error(f"VideoAnalyzer: no existe {ruta}")
            return False

        self.ruta = ruta
        self.cap = cv2.VideoCapture(ruta)
        if not self.cap.isOpened():
            logger.error(f"VideoAnalyzer: no se pudo abrir {ruta}")
            return False

        self.fps = int(self.cap.get(cv2.CAP_PROP_FPS)) or 30
        self.ancho = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.alto = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        escala = min(1, MAX_LADO / max(self.ancho, self.alto, 1))
        self.ancho, self.alto = int(self.ancho * escala), int(self.alto * escala)

        self._generar_nombres_unicos()

        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        self.video_writer = cv2.VideoWriter(
            self.nombre_video_salida, fourcc, self.fps, (self.ancho, self.alto)
        )

        logger.info(f"VideoAnalyzer: {self.ancho}x{self.alto} @ {self.fps}fps, {self.total_frames} frames")
        return True

    # ============================================================
    # BORDES
    # ============================================================
    def _detectar_bordes(self, grises, imagen_hsl):
        h = imagen_hsl[:, :, 0].astype(np.int16)
        s = imagen_hsl[:, :, 1].astype(np.int16)
        l = imagen_hsl[:, :, 2].astype(np.int16)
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

        return ((eg & eh) * 255).astype(np.uint8)

    # ============================================================
    # PUNTOS SILUETA
    # ============================================================
    def _extraer_puntos_silueta(self, contorno, n=150):
        puntos = contorno.reshape(-1, 2)
        if len(puntos) == 0:
            return []
        cx, cy = float(np.mean(puntos[:, 0])), float(np.mean(puntos[:, 1]))
        angulos = np.arctan2(puntos[:, 1] - cy, puntos[:, 0] - cx)
        orden = np.argsort(angulos)
        puntos = puntos[orden]
        if len(puntos) > n:
            idx = np.linspace(0, len(puntos) - 1, n).astype(int)
            puntos = puntos[idx]
        return puntos.tolist()

    def _color_aleatorio(self):
        while True:
            c = (random.randint(50, 255), random.randint(50, 255), random.randint(50, 255))
            if abs(c[0] - c[1]) > 50 or abs(c[1] - c[2]) > 50:
                return c

    # ============================================================
    # ANÁLISIS DE FRAME
    # ============================================================
    def _analizar_frame(self, frame):
        grises = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        imagen_hsl = cv2.cvtColor(frame, cv2.COLOR_BGR2HLS)
        imagen_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        bordes = self._detectar_bordes(grises, imagen_hsl)
        contornos, jerarquia = cv2.findContours(bordes, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)

        if jerarquia is None:
            return [], bordes, grises

        jerarquia = jerarquia[0]
        l_channel = imagen_hsl[:, :, 1]     # OpenCV guarda H, L, S
        figuras = []

        for i, cnt in enumerate(contornos):
            if cv2.contourArea(cnt) < self.area_minima:
                continue
            if jerarquia[i][3] != -1:
                continue

            mascara = np.zeros(grises.shape, dtype=np.uint8)
            cv2.drawContours(mascara, [cnt], -1, 255, -1)
            coords = np.where(mascara == 255)
            if len(coords[0]) == 0:
                continue

            l_vals = l_channel[coords[0], coords[1]]
            r_vals = imagen_rgb[coords[0], coords[1], 0]
            g_vals = imagen_rgb[coords[0], coords[1], 1]
            b_vals = imagen_rgb[coords[0], coords[1], 2]

            M = cv2.moments(cnt)
            cx = int(M['m10'] / M['m00']) if M['m00'] != 0 else 0
            cy = int(M['m01'] / M['m00']) if M['m00'] != 0 else 0

            l_min = float(np.min(l_vals))
            l_max = float(np.max(l_vals))
            rango_l = max(l_max - l_min, 1)

            caras_internas = []
            hijo = jerarquia[i][2]
            while hijo != -1:
                cnt_h = contornos[hijo]
                if cv2.contourArea(cnt_h) >= 50:
                    M_h = cv2.moments(cnt_h)
                    if M_h['m00'] != 0:
                        cx_h = int(M_h['m10'] / M_h['m00'])
                        cy_h = int(M_h['m01'] / M_h['m00'])
                        m_h = np.zeros(grises.shape, dtype=np.uint8)
                        cv2.drawContours(m_h, [cnt_h], -1, 255, -1)
                        coords_h = np.where(m_h == 255)
                        if len(coords_h[0]) > 0:
                            l_h = imagen_hsl[coords_h[0], coords_h[1], 1]
                            l_prom = float(np.mean(l_h))
                            l_norm = max(0, min(1, (l_prom - l_min) / rango_l))
                            orientacion = (l_norm * 180) - 90
                            px = cx_h - cx
                            py = cy_h - cy
                            if abs(py) > abs(px):
                                pos = "arriba" if py < 0 else "abajo"
                            else:
                                pos = "izquierda" if px < 0 else "derecha"
                            caras_internas.append({
                                'area': int(cv2.contourArea(cnt_h)),
                                'centro': (cx_h, cy_h),
                                'l_prom': l_prom,
                                'orientacion': float(orientacion),
                                'posicion': pos,
                            })
                hijo = jerarquia[hijo][0]

            caras_internas.sort(key=lambda c: c['area'], reverse=True)

            figuras.append({
                'id': i,
                'contorno': cnt,
                'mascara': mascara,
                'coords': coords,
                'area': len(coords[0]),
                'centro': (cx, cy),
                'paleta_rgb': (float(np.mean(r_vals)), float(np.mean(g_vals)), float(np.mean(b_vals))),
                'paleta_hsl': comun.hsl_de_pixeles(frame[coords]),
                'l_prom': float(np.mean(l_vals)),
                'l_min': l_min,
                'l_max': l_max,
                'gradiente': float(l_max - l_min),
                'puntos_silueta': self._extraer_puntos_silueta(cnt, 150),
                'caras_internas': caras_internas,
                'fragmentos': 1,
                'profundidad': len(coords[0]) / 5000,
                'volumen_estimado': len(coords[0]) * (1 + 0.3 * len(caras_internas)),
            })

        return figuras, bordes, grises

    # ============================================================
    # SIMILITUD
    # ============================================================
    def _similitud(self, f1, f2):
        cx1, cy1 = f1['centro']
        cx2, cy2 = f2['centro']
        d = math.hypot(cx1 - cx2, cy1 - cy2)
        tam = max(f1['area'] ** 0.5, 1)
        s_pos = max(0, 1 - (d / tam))
        s_luz = max(0, 1 - (abs(f1['l_prom'] - f2['l_prom']) / 255))

        r1, g1, b1 = f1['paleta_rgb']
        r2, g2, b2 = f2['paleta_rgb']
        diff = (abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)) / 3
        s_col = max(0, 1 - diff / 100)

        tam_fijo = (50, 50)
        m1 = cv2.resize(f1['mascara'], tam_fijo, interpolation=cv2.INTER_NEAREST)
        m2 = cv2.resize(f2['mascara'], tam_fijo, interpolation=cv2.INTER_NEAREST)
        inter = np.logical_and(m1 > 0, m2 > 0).sum()
        union = np.logical_or(m1 > 0, m2 > 0).sum()
        s_sil = inter / union if union > 0 else 0

        return 0.4 * s_col + 0.3 * s_pos + 0.2 * s_luz + 0.1 * s_sil

    def _emparejar(self, actuales, anteriores):
        emp = {}
        for i, fa in enumerate(actuales):
            mejor, mejor_id = 0, None
            for j, fb in enumerate(anteriores):
                s = self._similitud(fa, fb)
                if s > mejor:
                    mejor, mejor_id = s, j
            emp[i] = (mejor_id, mejor) if mejor > self.umbral_similitud else (None, mejor)
        return emp

    # ============================================================
    # MOVIMIENTO Z
    # ============================================================
    def _silueta(self, fig):
        """(área, máscara 50x50 recortada al objeto: moverse de lado no es rotar)"""
        if 'silueta' not in fig:
            x, y, w, h = cv2.boundingRect(fig['contorno'])
            mini = cv2.resize(fig['mascara'][y:y+h, x:x+w], (50, 50), interpolation=cv2.INTER_NEAREST)
            fig['silueta'] = fig['area'], mini > 0
        return fig['silueta']

    def _movimiento_z(self, act, ant):
        """Compara con el último medio segundo: de un frame a otro casi nada cambia."""
        historia = ant.get('historia', []) + [self._silueta(ant)]
        act['historia'] = historia[-max(2, int(self.fps / 2)):]
        area, forma = self._silueta(act)
        area_antes = act['historia'][0][0]
        if area_antes == 0:
            return "estable", 0
        cambio = (area - area_antes) / area_antes

        similitud = min(
            np.logical_and(forma, f).sum() / max(1, np.logical_or(forma, f).sum())
            for _, f in act['historia'])
        if similitud <= self.umbral_similitud_forma:
            return "rotando", cambio
        if cambio > self.umbral_cambio_area:
            return "acercándose", cambio
        if cambio < -self.umbral_cambio_area:
            return "alejándose", cambio
        return "estable", cambio

    # ============================================================
    # MOVIMIENTO DE CÁMARA
    # ============================================================
    def _movimiento_camara(self, actuales, anteriores, emp):
        if not anteriores or not emp:
            return "estable", 0, []

        cambios = []
        for i, fa in enumerate(actuales):
            id_ant, _ = emp.get(i, (None, 0))
            if id_ant is None:
                continue
            fb = anteriores[id_ant]
            if fb['area'] == 0:
                continue
            c = (fa['area'] - fb['area']) / fb['area']
            if abs(c) > self.umbral_cambio_area_objeto:
                cambios.append({'id': i, 'cambio': c})

        if not cambios:
            return "estable", 0, []

        cambios.sort(key=lambda x: x['cambio'])
        grupos = []
        grupo = [cambios[0]]
        for c in cambios[1:]:
            if c['cambio'] - grupo[0]['cambio'] <= self.umbral_agrupamiento:
                grupo.append(c)
            else:
                grupos.append(grupo)
                grupo = [c]
        grupos.append(grupo)

        mayor = max(grupos, key=len)
        if len(mayor) / len(cambios) >= self.umbral_porcentaje_camara:
            prom = sum(c['cambio'] for c in mayor) / len(mayor)
            outliers = [{'id': c['id'], 'cambio': c['cambio']}
                        for g in grupos if g is not mayor for c in g]
            if prom > 0.05:
                return "acercándose", prom, outliers
            if prom < -0.05:
                return "alejándose", prom, outliers
            return "estable", prom, outliers

        return "estable", 0, []

    # ============================================================
    # CAMBIO DE ESCENA
    # ============================================================
    def _cambio_escena(self, ant_gris, grises):
        if ant_gris is None:
            return False
        diff = np.abs(grises.astype(np.int16) - ant_gris.astype(np.int16))
        zonas = diff > self.umbral_gris
        porc = np.sum(zonas) / zonas.size
        return porc > self.umbral_cambio_escena_a

    def _nuevo_capitulo_desde(self, frame, figuras):
        self.capitulo_actual['fin'] = frame
        self.capitulos.append(self.capitulo_actual)

        visibles = set(range(len(figuras)))
        nuevo = self._nuevo_capitulo(frame)
        for id_obj in self.capitulo_actual['trayectorias']:
            if id_obj in visibles:
                for k in ('trayectorias', 'puntos_silueta', 'cambios_luz'):
                    nuevo[k][id_obj] = self.capitulo_actual[k][id_obj].copy()
                for k in ('colores', 'posiciones_iniciales'):
                    nuevo[k][id_obj] = self.capitulo_actual[k][id_obj]
                for k in ('caras', 'profundidades', 'volumenes', 'movimientos_z'):
                    nuevo[k][id_obj] = self.capitulo_actual[k].get(id_obj, [])
        self.capitulo_actual = nuevo

    # ============================================================
    # HUD CÁMARA
    # ============================================================
    def _dibujar_hud_camara(self, frame, estado, magnitud):
        h, w = frame.shape[:2]
        escala = h / 500.0
        fuente = max(0.6, 1.2 * escala)
        grosor = max(1, int(2 * escala))

        if estado == "acercándose":
            color = (0, 0, 255)
            texto = "ACERCÁNDOSE"
        elif estado == "alejándose":
            color = (0, 255, 0)
            texto = "ALEJÁNDOSE"
        else:
            color = (255, 0, 0)
            texto = "ESTABLE"

        if estado == "estable":
            (tw, th), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, fuente, grosor)
            cv2.putText(frame, texto, ((w - tw) // 2, int(50 * escala) + th),
                        cv2.FONT_HERSHEY_SIMPLEX, fuente, color, grosor, cv2.LINE_AA)
        else:
            if self.frame_parpadeo % 10 < 5:
                (tw, th), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, fuente * 1.5, grosor + 1)
                cv2.putText(frame, texto, ((w - tw) // 2, h // 2),
                            cv2.FONT_HERSHEY_SIMPLEX, fuente * 1.5, color, grosor + 1, cv2.LINE_AA)

    # ============================================================
    # PROCESAR
    # ============================================================
    def procesar(self, ruta, frame_callback=None):
        """
        Procesa el video completo.
        frame_callback: función opcional(frame_num, total) para progreso.
        """
        if not self.abrir_video(ruta):
            return None

        frame_actual = 0
        figuras_anteriores = []
        ant_gris = None

        while True:
            ret, frame = self.cap.read()
            if not ret:
                break

            if frame.shape[1] != self.ancho:
                frame = cv2.resize(frame, (self.ancho, self.alto), interpolation=cv2.INTER_AREA)

            frame_actual += 1
            self.frame_parpadeo = frame_actual

            figuras, bordes, grises = self._analizar_frame(frame)

            if ant_gris is not None and self._cambio_escena(ant_gris, grises):
                self._nuevo_capitulo_desde(frame_actual, figuras)

            estado_cam = "estable"
            mag_cam = 0

            if figuras_anteriores:
                emp = self._emparejar(figuras, figuras_anteriores)
                estado_cam, mag_cam, outliers = self._movimiento_camara(
                    figuras, figuras_anteriores, emp
                )

                self.capitulo_actual['movimiento_camara'].append({
                    'frame': frame_actual, 'estado': estado_cam, 'magnitud': mag_cam
                })
                for o in outliers:
                    self.capitulo_actual['outliers_movimiento'].append({
                        'frame': frame_actual, 'id': o['id'], 'cambio': o['cambio']
                    })

                for i, fa in enumerate(figuras):
                    id_ant, _ = emp.get(i, (None, 0))
                    if id_ant is None:
                        continue
                    fb = figuras_anteriores[id_ant]
                    cx_a, cy_a = fb['centro']
                    cx_b, cy_b = fa['centro']
                    dx, dy = cx_b - cx_a, cy_b - cy_a
                    vel = math.hypot(dx, dy)

                    if i not in self.capitulo_actual['trayectorias']:
                        self.capitulo_actual['trayectorias'][i] = []
                        self.capitulo_actual['puntos_silueta'][i] = []
                        self.capitulo_actual['cambios_luz'][i] = []
                        self.capitulo_actual['colores'][i] = self._color_aleatorio()
                        self.capitulo_actual['posiciones_iniciales'][i] = (cx_b, cy_b)
                        self.capitulo_actual['caras'][i] = []
                        self.capitulo_actual['profundidades'][i] = []
                        self.capitulo_actual['volumenes'][i] = []
                        self.capitulo_actual['movimientos_z'][i] = []

                    if len(fa.get('caras_internas', [])) > len(self.capitulo_actual['caras'][i]):
                        self.capitulo_actual['caras'][i] = fa['caras_internas']

                    mov_z, _ = self._movimiento_z(fa, fb)
                    self.capitulo_actual['movimientos_z'][i].append(mov_z)
                    self.capitulo_actual['profundidades'][i].append(fa['profundidad'])
                    self.capitulo_actual['volumenes'][i].append(fa['volumen_estimado'])
                    self.capitulo_actual['nombres'].setdefault(i, comun.nombre_color(*fa['paleta_hsl']))

                    pos_ini = self.capitulo_actual['posiciones_iniciales'][i]
                    dist_ini = math.hypot(cx_b - pos_ini[0], cy_b - pos_ini[1])
                    tam = max(fa['area'] ** 0.5, 1)

                    if dist_ini / tam > self.umbral_movimiento:
                        self.capitulo_actual['trayectorias'][i].append((cx_b, cy_b))
                        self.capitulo_actual['puntos_silueta'][i].append(fa['puntos_silueta'])
                        self.capitulo_actual['cambios_luz'][i].append((fa['l_prom'], fb['l_prom']))

                        color = self.capitulo_actual['colores'][i]
                        tray = self.capitulo_actual['trayectorias'][i]
                        for k in range(1, len(tray)):
                            cv2.line(frame, tray[k-1], tray[k], color, 2)
                        if vel > 2:
                            cv2.arrowedLine(frame, (cx_a, cy_a), (cx_b, cy_b),
                                            (0, 255, 0), 2, tipLength=0.3)

                    if i in self.capitulo_actual['colores']:
                        color = self.capitulo_actual['colores'][i]
                        cv2.drawContours(frame, [fa['contorno']], -1, color, 2)
                        cv2.circle(frame, fa['centro'], 5, (0, 0, 255), -1)

                        for cara in fa.get('caras_internas', []):
                            cv2.circle(frame, cara['centro'], 2, (255, 0, 255), -1)
                            cv2.putText(frame, f"{cara['orientacion']:+.0f}°",
                                        (cara['centro'][0] + 5, cara['centro'][1] - 5),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)

                        if self.capitulo_actual['movimientos_z'].get(i):
                            mz = self.capitulo_actual['movimientos_z'][i][-1]
                            textos = {
                                'acercándose': ('ACERCÁNDOSE', (0, 255, 0)),
                                'alejándose': ('ALEJÁNDOSE', (0, 0, 255)),
                                'rotando': ('ROTANDO', (255, 255, 0)),
                            }
                            if mz in textos:
                                t, c = textos[mz]
                                cv2.putText(frame, t,
                                            (fa['centro'][0] - 40, fa['centro'][1] + 25),
                                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, c, 1)

                        cv2.putText(frame, f"Z:{fa['profundidad']:.2f}",
                                    (fa['centro'][0] - 30, fa['centro'][1] - 25),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)

            self._dibujar_hud_camara(frame, estado_cam, mag_cam)

            if self.video_writer:
                self.video_writer.write(frame)

            if frame_callback and frame_actual % 30 == 0:
                frame_callback(frame_actual, self.total_frames)

            figuras_anteriores = figuras
            ant_gris = grises
            self.frames_procesados += 1

        self.capitulo_actual['fin'] = frame_actual
        self.capitulos.append(self.capitulo_actual)

        self._generar_informe()
        self._cerrar()
        logger.info(f"VideoAnalyzer: {self.frames_procesados} frames, {len(self.capitulos)} capítulos")
        return self.informe

    # ============================================================
    # INFORME
    # ============================================================
    def _generar_informe(self):
        lineas = []
        lineas.append("=" * 60)
        lineas.append("ANÁLISIS TOPOLÓGICO DE VIDEO")
        lineas.append("=" * 60)
        lineas.append(f"Archivo: {os.path.basename(self.ruta)}")
        lineas.append(f"Resolución: {self.ancho}x{self.alto}")
        lineas.append(f"FPS: {self.fps}")
        lineas.append(f"Total frames: {self.total_frames}")
        lineas.append(f"Capítulos detectados: {len(self.capitulos)}")
        lineas.append("")

        for idx, cap in enumerate(self.capitulos, 1):
            lineas.append("=" * 60)
            lineas.append(f"📖 CAPÍTULO {idx} (frames {cap['inicio']} - {cap.get('fin', '?')})")
            lineas.append("=" * 60)

            if cap.get('movimiento_camara'):
                movs = cap['movimiento_camara']
                conteo, mags = {}, {}
                for m in movs:
                    conteo[m['estado']] = conteo.get(m['estado'], 0) + 1
                    mags.setdefault(m['estado'], []).append(m['magnitud'])
                lineas.append("📷 MOVIMIENTO DE CÁMARA:")
                total = len(movs)
                for est, c in sorted(conteo.items(), key=lambda x: -x[1]):
                    porc = (c / total) * 100
                    mp = sum(mags[est]) / len(mags[est]) * 100
                    lineas.append(f"   {est}: {c} frames ({porc:.0f}%) — prom {mp:+.1f}%")
                if conteo.get('acercándose', 0) > total * 0.5:
                    lineas.append("   → La cámara se ACERCÓ la mayor parte del video")
                elif conteo.get('alejándose', 0) > total * 0.5:
                    lineas.append("   → La cámara se ALEJÓ la mayor parte del video")
                else:
                    lineas.append("   → La cámara se mantuvo relativamente estable")

                if cap.get('outliers_movimiento'):
                    ids = set(o['id'] for o in cap['outliers_movimiento'])
                    lineas.append("   Objetos con movimiento propio:")
                    for id_obj in ids:
                        cs = [o['cambio'] for o in cap['outliers_movimiento'] if o['id'] == id_obj]
                        lineas.append(f"      Objeto {id_obj}: {len(cs)} frames, prom {sum(cs)/len(cs)*100:+.1f}%")
                lineas.append("")

            lineas.append(f"Objetos rastreados: {len(cap['trayectorias'])}")
            lineas.append("")

            for id_obj, tray in cap['trayectorias'].items():
                lineas.append(f"🔹 Objeto {id_obj}:")
                lineas.append(f"   Apariciones: {len(tray)} frames")
                if len(tray) >= 2:
                    dist = sum(math.hypot(tray[k][0]-tray[k-1][0], tray[k][1]-tray[k-1][1])
                               for k in range(1, len(tray)))
                    lineas.append(f"   Distancia total: {dist:.0f} px")
                    lineas.append(f"   Velocidad promedio: {dist/len(tray):.1f} px/frame")

                if id_obj in cap['movimientos_z'] and cap['movimientos_z'][id_obj]:
                    m = cap['movimientos_z'][id_obj]
                    conteo = {}
                    for x in m:
                        conteo[x] = conteo.get(x, 0) + 1
                    lineas.append("   Comportamiento en Z:")
                    for k, v in sorted(conteo.items(), key=lambda x: -x[1]):
                        lineas.append(f"      {k}: {v} frames ({v/len(m)*100:.0f}%)")

                prof = cap['profundidades'].get(id_obj)
                if prof:
                    lineas.append(f"   Profundidad (tamaño aparente): {prof[0]:.2f} → {prof[-1]:.2f}")
                    vol = cap['volumenes'][id_obj]
                    lineas.append(f"   Volumen estimado: {vol[0]:.0f} → {vol[-1]:.0f}")

                if id_obj in cap['caras'] and cap['caras'][id_obj]:
                    lineas.append(f"   Caras detectadas: {len(cap['caras'][id_obj])}")
                    for k, cara in enumerate(cap['caras'][id_obj], 1):
                        lineas.append(f"      Cara {k}: pos={cara['posicion']}, "
                                      f"orient={cara['orientacion']:+.1f}°, "
                                      f"área={cara['area']}px")

                lineas.append("")

        lineas.append("=" * 60)
        lineas.append("FIN DEL INFORME")
        lineas.append("=" * 60)
        self.informe = "\n".join(lineas)

    def resumen(self) -> str:
        """Cámara y movimiento en profundidad, para el chat."""
        lineas = []
        for n, cap in enumerate(self.capitulos[:6], 1):
            estados = [m['estado'] for m in cap['movimiento_camara']]
            if not estados:
                continue
            camara = max(set(estados), key=estados.count)
            texto = f"• Escena {n}: cámara {camara}"
            lineas.append(texto)
            # Los que más tiempo aparecen; "estable" solo si casi no hicieron otra cosa
            for i in sorted(cap['movimientos_z'], key=lambda i: -len(cap['movimientos_z'][i]))[:4]:
                z = cap['movimientos_z'][i]
                activos = [m for m in z if m != "estable"]
                estado = max(set(activos), key=activos.count) if len(activos) > len(z) * 0.25 else "estable"
                lado = ", se desplaza" if cap['trayectorias'][i] else ""
                prof = cap['profundidades'][i]
                lineas.append(f"   ◦ Objeto {i} ({cap['nombres'][i]}): {estado} en Z "
                              f"({prof[0]:.2f} → {prof[-1]:.2f}){lado}")
        return "\n".join(lineas)

    def guardar_informe(self):
        try:
            with open(self.nombre_informe_salida, "w", encoding="utf-8") as f:
                f.write(self.informe)
            logger.info(f"VideoAnalyzer: informe en {self.nombre_informe_salida}")
            return self.nombre_informe_salida
        except Exception as e:
            logger.error(f"VideoAnalyzer: error guardando informe: {e}")
            return None

    def _cerrar(self):
        if self.cap:
            self.cap.release()
        if self.video_writer:
            self.video_writer.release()