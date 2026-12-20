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
from . import comun, contexto

MUESTRAS = 6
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
        self.siguiente_objeto = 0
        self.perdidas = []          # figuras que acaban de desaparecer
        self.muestras = []          # [(fotograma, [(objeto, contorno)])] para la capa de contexto
        self.contexto = {}          # {objeto: qué es}, si se usó esa capa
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
        return comun.detectar_bordes(grises, imagen_hsl, self.umbral_gris, self.umbral_hsl)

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
    @staticmethod
    def _mascara(contorno):
        """Máscara recortada a la caja del contorno, y la caja."""
        x, y, w, h = cv2.boundingRect(contorno)
        mascara = np.zeros((h, w), np.uint8)
        cv2.drawContours(mascara, [contorno], -1, 255, -1, offset=(-x, -y))
        return mascara, x, y, w, h

    @staticmethod
    def _miniatura(mascara, x, y, w, h, forma):
        """Todo el fotograma en 50x50, como cv2.resize NEAREST pero sin crear la máscara entera."""
        # Mismo redondeo que OpenCV
        filas = np.floor(np.arange(50) * (1 / (50 / forma[0]))).astype(int) - y
        columnas = np.floor(np.arange(50) * (1 / (50 / forma[1]))).astype(int) - x
        vf, vc = (filas >= 0) & (filas < h), (columnas >= 0) & (columnas < w)
        mini = np.zeros((50, 50), bool)
        mini[np.ix_(vf, vc)] = mascara[np.ix_(filas[vf], columnas[vc])] > 0
        return mini.ravel()

    def _analizar_frame(self, frame):
        grises = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        imagen_hsl = cv2.cvtColor(frame, cv2.COLOR_BGR2HLS)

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

            mascara, x, y, w, h = self._mascara(cnt)
            dentro = mascara > 0
            l_vals = l_channel[y:y+h, x:x+w][dentro]
            pixeles = frame[y:y+h, x:x+w][dentro]
            area = len(l_vals)
            b_prom, g_prom, r_prom = (float(v) for v in pixeles.mean(axis=0))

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
                        m_h, xh, yh, wh, hh = self._mascara(cnt_h)
                        l_h = l_channel[yh:yh+hh, xh:xh+wh][m_h > 0]
                        if len(l_h) > 0:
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
                                'contorno': cnt_h,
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
                'mini': self._miniatura(mascara, x, y, w, h, grises.shape),
                'area': area,
                'centro': (cx, cy),
                'paleta_rgb': (r_prom, g_prom, b_prom),
                'paleta_hsl': comun.hsl_de_pixeles(pixeles),
                'l_prom': float(np.mean(l_vals)),
                'l_min': l_min,
                'l_max': l_max,
                'gradiente': float(l_max - l_min),
                'puntos_silueta': self._extraer_puntos_silueta(cnt, 150),
                'caras_internas': caras_internas,
                'fragmentos': 1,
                'profundidad': area / 5000,
                'volumen_estimado': area * (1 + 0.3 * len(caras_internas)),
            })

        return figuras, bordes, grises

    # ============================================================
    # SIMILITUD
    # ============================================================
    def _similitudes(self, actuales, anteriores):
        """Matriz [actual][anterior] = 0.4 color + 0.3 posición + 0.2 luz + 0.1 silueta."""
        def _columna(figuras, clave):
            return np.array([f[clave] for f in figuras], dtype=float)

        centros = _columna(actuales, 'centro')[:, None] - _columna(anteriores, 'centro')[None]
        tam = np.maximum(np.sqrt(_columna(actuales, 'area')), 1)[:, None]
        s_pos = np.maximum(0, 1 - np.hypot(centros[..., 0], centros[..., 1]) / tam)
        luz = _columna(actuales, 'l_prom')[:, None] - _columna(anteriores, 'l_prom')[None]
        s_luz = np.maximum(0, 1 - np.abs(luz) / 255)
        rgb = _columna(actuales, 'paleta_rgb')[:, None] - _columna(anteriores, 'paleta_rgb')[None]
        s_col = np.maximum(0, 1 - np.abs(rgb).mean(axis=2) / 100)

        m1, m2 = _columna(actuales, 'mini'), _columna(anteriores, 'mini')
        inter = m1 @ m2.T
        union = m1.sum(axis=1)[:, None] + m2.sum(axis=1)[None] - inter
        s_sil = np.divide(inter, union, out=np.zeros_like(inter), where=union > 0)
        return 0.4 * s_col + 0.3 * s_pos + 0.2 * s_luz + 0.1 * s_sil

    def _emparejar(self, actuales, anteriores):
        if not actuales or not anteriores:
            return {i: (None, 0) for i in range(len(actuales))}
        sim = self._similitudes(actuales, anteriores)
        emp = {}
        for i, fila in enumerate(sim):
            j = int(np.argmax(fila))
            emp[i] = (j if fila[j] > self.umbral_similitud else None, float(fila[j]))
        return emp

    # ============================================================
    # IDENTIDAD
    # ============================================================
    def _asignar_ids(self, figuras, anteriores, emp):
        """
        Cada objeto conserva su número todo el video. Si dos figuras se parecen a la
        misma anterior se lo queda la más parecida, y los que desaparecen un momento
        (tapados por otro) lo recuperan al volver.
        """
        libres = set(range(len(anteriores)))
        for i, (j, _) in sorted(emp.items(), key=lambda e: -e[1][1]):
            if j in libres:
                libres.remove(j)
                figuras[i]['objeto'], figuras[i]['previa'] = anteriores[j]['objeto'], anteriores[j]

        nuevas = [f for f in figuras if 'objeto' not in f]
        perdidas = [f for f in self.perdidas if f['ausente'] < self.fps]
        for i, (j, _) in sorted(self._emparejar(nuevas, perdidas).items(), key=lambda e: -e[1][1]):
            if j is not None and 'usada' not in perdidas[j]:
                perdidas[j]['usada'] = True
                nuevas[i]['objeto'] = perdidas[j]['objeto']
                nuevas[i]['previa'] = perdidas[j]
        for f in nuevas:
            if 'objeto' not in f:
                f['objeto'] = self.siguiente_objeto
                self.siguiente_objeto += 1

        self.perdidas = [f for f in perdidas if 'usada' not in f]
        for f in self.perdidas:
            f['ausente'] += 1
        for j in libres:
            anteriores[j]['ausente'] = 0
            self.perdidas.append(anteriores[j])

    # ============================================================
    # MOVIMIENTO Z
    # ============================================================
    def _silueta(self, fig):
        """(área, máscara 50x50 recortada al objeto: moverse de lado no es rotar)"""
        if 'silueta' not in fig:
            mini = cv2.resize(fig['mascara'], (50, 50), interpolation=cv2.INTER_NEAREST)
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
        return comun.porcentaje_cambio(ant_gris, grises, self.umbral_gris) > self.umbral_cambio_escena_a

    def _nuevo_capitulo_desde(self, frame, figuras):
        self.capitulo_actual['fin'] = frame
        self.capitulos.append(self.capitulo_actual)

        visibles = {f['objeto'] for f in figuras}
        nuevo = self._nuevo_capitulo(frame)
        for id_obj in self.capitulo_actual['trayectorias']:
            if id_obj in visibles:
                for k in ('trayectorias', 'puntos_silueta', 'cambios_luz'):
                    nuevo[k][id_obj] = self.capitulo_actual[k][id_obj].copy()
                for k in ('colores', 'posiciones_iniciales', 'nombres'):
                    nuevo[k][id_obj] = self.capitulo_actual[k][id_obj]
                for k in ('caras', 'profundidades', 'volumenes', 'movimientos_z'):
                    nuevo[k][id_obj] = list(self.capitulo_actual[k].get(id_obj, []))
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
            texto = "ACERCANDOSE"
        elif estado == "alejándose":
            color = (0, 255, 0)
            texto = "ALEJANDOSE"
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

            emp = self._emparejar(figuras, figuras_anteriores)
            self._asignar_ids(figuras, figuras_anteriores, emp)

            # Fotogramas repartidos por todo el video
            if len(self.muestras) < MUESTRAS and (
                    frame_actual >= self.total_frames * (len(self.muestras) + 0.5) / MUESTRAS):
                self.muestras.append((frame.copy(), [(f['objeto'], f['contorno']) for f in figuras]))

            if ant_gris is not None and self._cambio_escena(ant_gris, grises):
                self._nuevo_capitulo_desde(frame_actual, figuras)

            estado_cam = "estable"
            mag_cam = 0

            if figuras_anteriores:
                estado_cam, mag_cam, outliers = self._movimiento_camara(
                    figuras, figuras_anteriores, emp
                )

                self.capitulo_actual['movimiento_camara'].append({
                    'frame': frame_actual, 'estado': estado_cam, 'magnitud': mag_cam
                })
                for o in outliers:
                    self.capitulo_actual['outliers_movimiento'].append({
                        'frame': frame_actual, 'id': figuras[o['id']]['objeto'], 'cambio': o['cambio']
                    })

                for fa in figuras:
                    i, fb = fa['objeto'], fa.pop('previa', None)
                    if fb is None:          # recién aparecido
                        continue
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
                            cv2.drawContours(frame, [cara['contorno']], -1, (255, 255, 0), 1)
                            cv2.circle(frame, cara['centro'], 2, (255, 0, 255), -1)
                            cv2.putText(frame, f"{cara['orientacion']:+.0f}",
                                        (cara['centro'][0] + 5, cara['centro'][1] - 5),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)

                        if self.capitulo_actual['movimientos_z'].get(i):
                            mz = self.capitulo_actual['movimientos_z'][i][-1]
                            textos = {
                                'acercándose': ('ACERCANDOSE', (0, 255, 0)),
                                'alejándose': ('ALEJANDOSE', (0, 0, 255)),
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
                        cv2.putText(frame, f"V:{fa['volumen_estimado']:.0f}",
                                    (fa['centro'][0] - 30, fa['centro'][1] - 12),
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
        lineas.append(f"Versión del análisis: v{self.version}")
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
                if id_obj in self.contexto:
                    lineas.append(f"   Contexto (modelo): {self.contexto[id_obj]}")
                lineas.append(f"   Apariciones: {len(tray)} frames")
                if len(tray) >= 2:
                    dist = sum(math.hypot(tray[k][0]-tray[k-1][0], tray[k][1]-tray[k-1][1])
                               for k in range(1, len(tray)))
                    lineas.append(f"   Distancia total: {dist:.0f} px")
                    lineas.append(f"   Velocidad promedio: {dist/len(tray):.1f} px/frame")
                    luz = cap['cambios_luz'].get(id_obj)
                    if luz:
                        lineas.append(f"   Cambio de luz: {luz[-1][0] - luz[0][0]:+.0f}")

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
                    lineas.append(f"   Profundidad inicial: {prof[0]:.2f}")
                    lineas.append(f"   Profundidad final: {prof[-1]:.2f}")
                    vol = cap['volumenes'][id_obj]
                    lineas.append(f"   Volumen inicial: {vol[0]:.0f} unidades")
                    lineas.append(f"   Volumen final: {vol[-1]:.0f} unidades")
                    lineas.append(f"   Cambio de volumen: {(vol[-1] - vol[0]) / max(vol[0], 1) * 100:+.1f}%")

                if id_obj in cap['caras'] and cap['caras'][id_obj]:
                    lineas.append(f"   Caras detectadas: {len(cap['caras'][id_obj])}")
                    for k, cara in enumerate(cap['caras'][id_obj], 1):
                        lineas.append(f"      Cara {k}: pos={cara['posicion']}, "
                                      f"orient={cara['orientacion']:+.1f}°, "
                                      f"área={cara['area']}px, L={cara['l_prom']:.0f}")

                lineas.append("")

        lineas.append("=" * 60)
        lineas.append("FIN DEL INFORME")
        lineas.append("=" * 60)
        self.informe = "\n".join(lineas)

    @staticmethod
    def _principales(cap):
        """Los objetos que más tiempo aparecen en la escena."""
        return sorted(cap['movimientos_z'], key=lambda i: -len(cap['movimientos_z'][i]))[:4]

    def analisis(self) -> contexto.Analisis:
        """Datos y fotogramas con los objetos principales numerados."""
        ids = list(dict.fromkeys(i for cap in self.capitulos[:6] for i in self._principales(cap)))
        ids = ids[:contexto.MAX_FIGURAS]
        # Primero limpios, para que las marcas no se confundan con la escena
        marcados = self.muestras[::2]
        imagenes = [contexto.jpeg(img, 640) for img, _ in self.muestras] + [
            contexto.jpeg(contexto.numerar(img, [f for f in figuras if f[0] in ids]), 640)
            for img, figuras in marcados]
        vistos = {o for _, figuras in marcados for o, _ in figuras}
        return contexto.Analisis(self.resumen() or "No se detectaron objetos en el video.",
                                 imagenes, [i for i in ids if i in vistos])

    def poner_contexto(self, nombres):
        """nombres: {objeto: qué es}. Solo añade; las medidas no cambian."""
        self.contexto = nombres
        self._generar_informe()

    def resumen(self) -> str:
        """Cámara y movimiento en profundidad, para el chat."""
        lineas = []
        for n, cap in enumerate(self.capitulos[:6], 1):
            estados = [m['estado'] for m in cap['movimiento_camara']]
            if not estados:
                continue
            camara = max(set(estados), key=estados.count)
            segundos = f"{cap['inicio'] / self.fps:.1f}-{cap['fin'] / self.fps:.1f} s"
            texto = f"• Escena {n} ({segundos}): cámara {camara}"
            lineas.append(texto)
            # Los que más tiempo aparecen; "estable" solo si casi no hicieron otra cosa
            for i in self._principales(cap):
                z = cap['movimientos_z'][i]
                activos = [m for m in z if m != "estable"]
                estado = max(set(activos), key=activos.count) if len(activos) > len(z) * 0.25 else "estable"
                lado = "quieto en su sitio"
                tray = cap['trayectorias'][i]
                largo = sum(math.dist(a, b) for a, b in zip(tray, tray[1:]))
                if largo > 0.03 * self.ancho:
                    inicio = cap['posiciones_iniciales'][i]
                    lejos = max(tray, key=lambda p: math.dist(p, inicio))
                    donde = [comun.zona(*p, self.ancho, self.alto) for p in (inicio, lejos, tray[-1])]
                    vuelve = math.dist(lejos, tray[-1]) > 0.3 * math.dist(lejos, inicio)
                    lado = (f"se desplaza {largo:.0f} px, de {donde[0]} a {donde[1]}"
                            + (f", y regresa hasta {donde[2]}" if vuelve else ""))
                prof = cap['profundidades'][i]
                es = f" = {self.contexto[i]}" if i in self.contexto else ""
                z = {"estable": "ni se acerca ni se aleja", "rotando": "rotando"}.get(
                    estado, f"{estado} (Z {prof[0]:.2f} → {prof[-1]:.2f})")
                lineas.append(f"   ◦ Objeto {i} ({cap['nombres'][i]}){es}: {lado}; {z}")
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