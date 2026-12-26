# ============================================
# VnAct (código de Uzuel) integrado en Éter. Los algoritmos son los originales;
# lo nuevo (texturas, voz, gestos a dos manos, mirada) vive en los otros archivos del módulo.
# SISTEMA DE VISIÓN COMPUTACIONAL - CÁMARA v13.1
# - YuNet blindado 30 FPS + perfil rápido + verificación 5 frames
# - RetinaFace solo al registrar identidad (R)
# - MediaPipe HandLandmarker en hilo (num_hands=1)
# - 2D por pinzas: puño conecta al grupo; arista agarrada mueve grupo
# - 3D:
#     * figuras 1-5 y automáticas al superar 3 vértices
#     * oclusión real cara-a-cara + sombreado por normal
#     * anclaje con puño: posición, escala y rotación 3D en X/Y/Z con suavizado
#     * indicador de figura anclada
#     * capas: 3D -> 2D -> mano -> HUD
# ============================================

import cv2
import numpy as np
import os
import math
import time
import json
import threading
import importlib.util
from collections import deque

from utils.logger import logger

# RetinaFace tarda en cargar: se importa solo al registrar una identidad
RETINAFACE_DISPONIBLE = importlib.util.find_spec("retinaface") is not None

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    MEDIAPIPE_DISPONIBLE = True
except ImportError:
    MEDIAPIPE_DISPONIBLE = False
    logger.info("⚠️ mediapipe no instalado. Manos desactivadas.")


# ============================================================
# FIGURAS 3D
# ============================================================

def crear_cubo(tam=1.0):
    v = np.array([[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],
                  [-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]], dtype=np.float32)*tam
    caras = [[0,1,2,3],[4,5,6,7],[0,1,5,4],[2,3,7,6],[1,2,6,5],[0,3,7,4]]
    return v, caras

def crear_piramide(tam=1.0):
    v = np.array([[-1,1,-1],[1,1,-1],[1,1,1],[-1,1,1],[0,-1.2,0]],
                 dtype=np.float32)*tam
    caras = [[0,1,4],[1,2,4],[2,3,4],[3,0,4],[0,1,2,3]]
    return v, caras

def crear_cilindro(tam=1.0, n=12):
    v = []
    for i in range(n):
        a = 2*math.pi*i/n
        v.append([math.cos(a)*tam,-tam,math.sin(a)*tam])
    for i in range(n):
        a = 2*math.pi*i/n
        v.append([math.cos(a)*tam,tam,math.sin(a)*tam])
    v = np.array(v, dtype=np.float32)
    caras = [[i,(i+1)%n, n+(i+1)%n, n+i] for i in range(n)]
    caras.append(list(range(n)))
    caras.append(list(range(n,2*n)))
    return v, caras

def crear_prisma_triangular(tam=1.0):
    v = np.array([[-1,1,-1],[1,1,-1],[0,1,1],
                  [-1,-1,-1],[1,-1,-1],[0,-1,1]], dtype=np.float32)*tam
    caras = [[0,1,2],[3,4,5],[0,1,4,3],[1,2,5,4],[2,0,3,5]]
    return v, caras

def crear_octaedro(tam=1.0):
    v = np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]],
                 dtype=np.float32)*tam
    caras = [[0,2,4],[0,2,5],[0,3,4],[0,3,5],
             [1,2,4],[1,2,5],[1,3,4],[1,3,5]]
    return v, caras


class Figura3D:
    def __init__(self, nombre, vertices, caras, centro_px, escala_px=100.0):
        self.nombre = nombre
        self.vertices = vertices.astype(np.float32)
        self.caras = caras
        self.centro = np.array(centro_px, dtype=np.float32)
        self.escala = float(escala_px)
        self.R = np.eye(3, dtype=np.float32)
        self.profundidad = 1.0
        self.anclada = False
        self.luz = np.array([0.3, -0.4, -0.85], dtype=np.float32)
        self.luz /= np.linalg.norm(self.luz)

    def aplicar_rotacion(self, R_delta):
        R_delta = np.array(R_delta, dtype=np.float32)
        U, _, Vt = np.linalg.svd(self.R @ R_delta)
        self.R = (U @ Vt).astype(np.float32)

    def proyectar_vertices(self):
        out = []
        for v in self.vertices:
            vr = self.R @ v
            z = max(vr[2] + 3.0, 1.0)
            x = self.centro[0] + vr[0]*self.escala/z
            y = self.centro[1] + vr[1]*self.escala/z
            out.append((x,y,float(vr[2])))
        return out

    def _sombreado(self, normal):
        n = normal / (np.linalg.norm(normal) + 1e-6)
        d = float(np.dot(n, self.luz))
        d = max(0.0, min(1.0, 0.5 + 0.5*d))
        return d

    def dibujar(self, frame):
        proj = self.proyectar_vertices()
        caras_ordenadas = []
        for cara in self.caras:
            zs = [proj[i][2] for i in cara]
            caras_ordenadas.append((np.mean(zs), cara))
        caras_ordenadas.sort(key=lambda t: t[0], reverse=True)

        overlay = frame.copy()
        for _, cara in caras_ordenadas:
            pts3 = [self.R @ self.vertices[i] for i in cara]
            if len(pts3) >= 3:
                n = np.cross(pts3[1]-pts3[0], pts3[2]-pts3[0])
                sombra = self._sombreado(n)
                b = int(120 + 100*sombra)
                g = int(60 + 70*sombra)
                r = int(20 + 30*sombra)
                pts = np.array([[int(proj[i][0]), int(proj[i][1])] for i in cara],
                               dtype=np.int32)
                cv2.fillPoly(overlay, [pts], (b, g, r))
        cv2.addWeighted(overlay, 0.45, frame, 0.55, 0, frame)

        for _, cara in caras_ordenadas:
            pts = np.array([[int(proj[i][0]), int(proj[i][1])] for i in cara],
                           dtype=np.int32)
            if len(pts) >= 3:
                cv2.polylines(frame, [pts], True, (255,255,0), 2)

        if self.anclada:
            c = (int(self.centro[0]), int(self.centro[1]))
            cv2.circle(frame, c, 30, (255, 0, 255), 2)
            cv2.putText(frame, f"ANCLADA:{self.nombre}", (c[0]-60, c[1]-38),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255,0,255), 1, cv2.LINE_AA)


# ============================================================
# ESCENA 2D + 3D
# ============================================================

class Escena:
    def __init__(self):
        self.vertices = []
        self.grupos = []
        self.grupo_actual = []
        self.aristas = []
        self.figuras_3d = []
        self.vertice_arrastrado = None
        self.grupo_arrastrado = None
        self.offset_grupo = None

    def iniciar_grupo_nuevo(self):
        if self.grupo_actual:
            self.grupos.append(self.grupo_actual.copy())
            self.grupo_actual = []

    def agregar_vertice(self, p, conectar_a_grupo=False):
        arr = np.array(p, dtype=np.float32).reshape(-1)[:2]
        self.vertices.append(arr)
        idx = len(self.vertices) - 1
        if conectar_a_grupo:
            for prev in self.grupo_actual:
                if prev != idx and (prev, idx) not in self.aristas and (idx, prev) not in self.aristas:
                    self.aristas.append((prev, idx))
        self.grupo_actual.append(idx)
        if len(self.grupo_actual) >= 3:
            self._auto_figura_3d()
        return idx

    def _auto_figura_3d(self):
        if len(self.grupo_actual) < 3: return
        idxs = self.grupo_actual
        centro = np.mean([self.vertices[i] for i in idxs], axis=0)
        n = len(idxs)
        if n == 3:
            v, c = crear_prisma_triangular(); nom = "prisma"
        elif n == 4:
            v, c = crear_cubo(); nom = "cubo"
        elif n == 5:
            v, c = crear_piramide(); nom = "piramide"
        else:
            v, c = crear_octaedro(); nom = "octaedro"
        fig = Figura3D(nom, v, c, centro, escala_px=60.0)
        self.figuras_3d.append(fig)
        logger.info(f"🧊 Figura 3D automática: {nom}")

    def mover_grupo(self, delta):
        if self.grupo_arrastrado is None: return
        for i in self.grupo_arrastrado:
            self.vertices[i] = self.vertices[i] + delta

    def mover_vertice(self, idx, p):
        if 0 <= idx < len(self.vertices):
            self.vertices[idx] = np.array(p, dtype=np.float32).reshape(-1)[:2]

    def agregar_figura(self, nombre, centro_px):
        if nombre == "cubo": v,c = crear_cubo()
        elif nombre == "piramide": v,c = crear_piramide()
        elif nombre == "cilindro": v,c = crear_cilindro()
        elif nombre == "prisma": v,c = crear_prisma_triangular()
        elif nombre == "octaedro": v,c = crear_octaedro()
        else: return
        fig = Figura3D(nombre, v, c, centro_px)
        self.figuras_3d.append(fig)
        logger.info(f"🧊 Figura 3D: {nombre}")

    def _overlay(self, frame, draw_fn, alpha=0.60):
        overlay = frame.copy()
        draw_fn(overlay)
        cv2.addWeighted(overlay, alpha, frame, 1 - alpha, 0, frame)

    def dibujar_2d(self, frame):
        def draw_edges(img):
            for (i, j) in self.aristas:
                p1 = (int(self.vertices[i][0]), int(self.vertices[i][1]))
                p2 = (int(self.vertices[j][0]), int(self.vertices[j][1]))
                cv2.line(img, p1, p2, (0, 255, 0), 2)
        self._overlay(frame, draw_edges, alpha=0.65)
        def draw_vertices(img):
            for i, v in enumerate(self.vertices):
                p = (int(v[0]), int(v[1]))
                if i == self.vertice_arrastrado:
                    cv2.circle(img, p, 5, (0,0,255), -1)
                else:
                    cv2.circle(img, p, 4, (255,255,0), -1)
        self._overlay(frame, draw_vertices, alpha=0.55)

    def dibujar_3d(self, frame):
        for fig in sorted(self.figuras_3d, key=lambda f: -f.profundidad):
            fig.dibujar(frame)


# ============================================================
# HILO DE MANOS
# ============================================================

class ManosHilo(threading.Thread):
    def __init__(self, ruta_modelo="hand_landmarker.task", num_manos=1):
        super().__init__(daemon=True)
        self.ruta = ruta_modelo
        self.lock = threading.Lock()
        self.frame_actual = None; self.frame_id = -1
        self.resultado = []; self.resultado_frame_id = -1
        self.ocupado = False; self.detener = False; self.timestamp_ms = 0
        options = mp_vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=ruta_modelo),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_hands=num_manos,
            min_hand_detection_confidence=0.6,
            min_hand_presence_confidence=0.6,
            min_tracking_confidence=0.5)
        self.landmarker = mp_vision.HandLandmarker.create_from_options(options)

    def enviar_frame(self, frame, frame_id):
        with self.lock:
            self.frame_actual = frame; self.frame_id = frame_id
    def obtener_resultado(self):
        with self.lock:
            return self.resultado, self.resultado_frame_id
    def run(self):
        while not self.detener:
            frame = None; fid = -1
            with self.lock:
                if self.frame_actual is not None and not self.ocupado:
                    frame = self.frame_actual; fid = self.frame_id
                    self.frame_actual = None; self.ocupado = True
            if frame is None:
                time.sleep(0.005); continue
            try:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                self.timestamp_ms += 33
                res = self.landmarker.detect_for_video(mp_image, self.timestamp_ms)
                salida = []
                if res.hand_landmarks:
                    for h_idx, hand_lms in enumerate(res.hand_landmarks):
                        pts = [(float(lm.x), float(lm.y), float(lm.z)) for lm in hand_lms]
                        handed = "?"
                        if res.handedness and h_idx < len(res.handedness):
                            try: handed = res.handedness[h_idx][0].category_name
                            except Exception: handed = str(res.handedness[h_idx][0])
                        salida.append({'landmarks': pts, 'handedness': handed})
                with self.lock:
                    self.resultado = salida
                    self.resultado_frame_id = fid
                    self.ocupado = False
            except Exception as e:
                logger.info(f"⚠️ Error HandLandmarker: {e}")
                with self.lock:
                    self.resultado = []; self.ocupado = False
                time.sleep(0.05)


class RegistroRetinaHilo(threading.Thread):
    def __init__(self, frame, nombre):
        super().__init__(daemon=True)
        self.frame = frame; self.nombre = nombre
        self.resultado = None; self.terminado = False
    def run(self):
        try:
            from retinaface import RetinaFace
            resp = RetinaFace.detect_faces(self.frame, threshold=0.5)
            if isinstance(resp, dict) and resp:
                mejor = max(resp.values(),
                            key=lambda d: (d['facial_area'][2]-d['facial_area'][0])*
                                          (d['facial_area'][3]-d['facial_area'][1]))
                x1,y1,x2,y2 = mejor['facial_area']
                fw=max(1,x2-x1); fh=max(1,y2-y1)
                lm = mejor.get('landmarks', {})
                pts = None
                if all(k in lm for k in ('right_eye','left_eye','nose','mouth_right','mouth_left')):
                    pts = np.array([lm['right_eye'],lm['left_eye'],lm['nose'],
                                    lm['mouth_right'],lm['mouth_left']], dtype=float)
                self.resultado = {'bbox': (int(x1),int(y1),fw,fh),
                                  'confianza': float(mejor['score']),
                                  'area': fw*fh,
                                  'centro': (int(x1+fw//2),int(y1+fh//2)),
                                  'puntos_clave': pts}
        except Exception as e:
            logger.info(f"⚠️ RetinaFace registro: {e}")
        finally:
            self.terminado = True


# ============================================================
# TRACK DE PERSONA
# ============================================================

class TrackPersona:
    def __init__(self, track_id, rostro, frame_shape):
        self.id = track_id
        self.bbox_rostro = rostro['bbox']
        self.centro_rostro = rostro['centro']
        self.area_rostro = float(rostro['area'])
        self.confianza = float(rostro['confianza'])
        self.puntos_clave = rostro.get('puntos_clave')
        self.velocidad_centro = (0.0, 0.0); self.velocidad_tamano = (1.0, 1.0)
        self.rect_seguimiento = None; self.area_persona_est = 0.0
        self.historial_area = deque(maxlen=12)
        self.frames_sin_rostro = 0; self.ultimo_frame_reestimacion = -9999
        self.primera_aparicion_frame = None
        self.cx_norm = 0.0; self.cy_norm = 0.0
        self.gradiente = None; self.delta_l = 0.0; self.angulo_luz = None
        self.centro_anterior = None; self.desplazamiento_norm = 0.0
        self.frames_activo = 0
        self.es_estandar = False; self.escala_vs_ref = 1.0
        self.rel_x = 0.0; self.rel_y = 0.0
        self.pos_horizontal = ""; self.pos_profundidad = ""; self.pos_luz = ""
        self.nombre = None; self.perfil_vector = None; self.hist_ropa = None
        self.ultimas_metricas = {}
        self.perfil_rapido_samples = []; self.perfil_rapido_listo = False
        self.candidato_identidad = None; self.verificacion_restante = 0
        self.verificacion_samples = []
        self.actualizar_posicion_normalizada(frame_shape)

    def actualizar_posicion_normalizada(self, frame_shape):
        H, W = frame_shape[:2]; cx, cy = self.centro_rostro
        self.cx_norm = cx / float(W); self.cy_norm = cy / float(H)

    def predecir_siguiente_frame(self, frame_shape):
        H, W = frame_shape[:2]; cx, cy = self.centro_rostro
        vx, vy = self.velocidad_centro
        cx_new = max(0, min(W-1, cx+vx)); cy_new = max(0, min(H-1, cy+vy))
        self.centro_anterior = self.centro_rostro
        self.centro_rostro = (int(cx_new), int(cy_new))
        x,y,w,h = self.bbox_rostro; fx,fy = self.velocidad_tamano
        w_new=max(20,int(w*fx)); h_new=max(20,int(h*fy))
        self.bbox_rostro=(int(cx_new-w_new/2),int(cy_new-h_new/2),w_new,h_new)
        self.area_rostro=float(w_new*h_new)
        self.actualizar_posicion_normalizada(frame_shape)

    def actualizar_con_deteccion(self, rostro, frame_shape, alpha_suav=0.5):
        cx_old, cy_old = self.centro_rostro
        cx_new, cy_new = rostro['centro']
        cx = cx_old*(1-alpha_suav)+cx_new*alpha_suav
        cy = cy_old*(1-alpha_suav)+cy_new*alpha_suav
        self.velocidad_centro = (cx-cx_old, cy-cy_old)
        x,y,w,h = rostro['bbox']; _,_,w_old,h_old = self.bbox_rostro
        w_s=max(20,int(w_old*(1-alpha_suav)+w*alpha_suav))
        h_s=max(20,int(h_old*(1-alpha_suav)+h*alpha_suav))
        self.velocidad_tamano = ((w/float(w_old), h/float(h_old))
                                 if w_old>0 and h_old>0 else (1.0,1.0))
        self.centro_anterior = self.centro_rostro
        self.centro_rostro = (int(cx), int(cy))
        self.bbox_rostro = (int(x), int(y), w_s, h_s)
        self.area_rostro = float(w_s*h_s)
        self.confianza = float(rostro['confianza'])
        self.puntos_clave = rostro.get('puntos_clave')
        self.frames_sin_rostro = 0; self.frames_activo += 1
        self.actualizar_posicion_normalizada(frame_shape)


# ============================================================
# SISTEMA PRINCIPAL
# ============================================================

class SistemaVisionIdentidad:
    def __init__(self, indice_camara=0, modo_ventana="normal", num_manos=1):
        self.indice_camara = indice_camara; self.cap = None
        self.fps = 30; self.ancho = 0; self.alto = 0; self.frames_procesados = 0

        self.usar_rostros = True; self.detector_rostros = None
        self.umbral_confianza_rostro = 0.85
        self.ruta_modelo_rostros = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "face_detection_yunet_2023mar.onnx")
        self._inicializar_yunet()

        self.modo_ventana = modo_ventana; self.ventana_abierta = False
        self.ultimo_evento_ts = 0.0; self.segundos_ocultar = 3.0
        self.nombre_ventana = "Vn.py v13.1 - 3D con volumen"

        self.tracks = {}; self.siguiente_id = 0; self.id_estandar = None
        self.max_frames_sin_rostro = 15
        self.max_dist_asociacion = 0.14; self.umbral_iou_asociacion = 0.30
        self.max_ratio_area = 2.2
        self.detecciones_pendientes = {}; self.frames_confirmacion = 4
        self.umbral_firma_dist = 0.10

        self.factor_ancho_area = 0.85; self.min_factor_rostro = 2.2
        self.max_factor_rostro = 6.0; self.mult_alto_seg = 5.2
        self.offset_y_arriba = 0.35; self.suavizado_rect = 0.30
        self.frames_entre_reestimaciones = 15

        self.factor_ancho_busqueda = 4.5; self.factor_alto_busqueda = 6.5
        self.margen_busqueda = 0.10
        self.umbral_gris = 20; self.umbral_hsl = 25
        self.umbral_gris_persona = 14; self.umbral_hsl_persona = 18
        self.area_minima = 100; self.tamano_subzona = 5

        self.area_rostro_anterior_global = 0.0
        self.umbral_cambio_area_rostro = 0.08; self.estado_camara = ""
        self.umbral_escala_cerca = 1.18; self.umbral_escala_lejos = 0.85
        self.umbral_rel_x = 0.10

        self.color_rect_seg = (255,160,0)
        self.color_rect_estandar = (0,215,255)
        self.color_bbox_rostro = (0,255,255)
        self.color_identidad = (255,0,255)
        self.color_verificando = (0,255,0)
        self.color_mano_borde = (0,255,200)
        self.color_mano_bbox = (255,0,200)
        self.color_hueso = (200,200,255); self.color_punto = (255,255,0); self.color_pinza = (0,0,255)

        self.ruta_identidades = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "identidades.json")
        self.identidades = {}; self._cargar_identidades()
        self.modo_registro = False; self.registro_nombre = ""
        self.registro_frames = []; self.registro_frames_objetivo = 25
        self.registro_track_id = None
        self.similitud_minima_reid = 0.65
        self.frames_perfil_rapido = 3; self.frames_verificacion = 5
        self.retina_hilo = None

        # Manos
        self.manos_hilo = None; self.manos_activo = MEDIAPIPE_DISPONIBLE
        ruta_modelo_manos = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "hand_landmarker.task")
        if self.manos_activo:
            if not os.path.exists(ruta_modelo_manos):
                logger.info("⚠️ Modelo hand_landmarker.task no encontrado")
                self.manos_activo = False
            else:
                try:
                    self.manos_hilo = ManosHilo(ruta_modelo_manos, num_manos)
                    self.manos_hilo.start()
                    logger.info("✅ HandLandmarker inicializado")
                except Exception as e:
                    logger.info(f"⚠️ HandLandmarker falló: {e}")
                    self.manos_activo = False

        self.escena = Escena()
        self.estado_pinza = False; self.umbral_pinza_on = 0.18; self.umbral_pinza_off = 0.22
        self._pinza_flanco_ya_procesado = False
        self.ultimo_frame_manos_id = -1
        self.manos_actuales = []; self.analisis_manos = []
        self.area_mano_ref = 0.0
        self.tam_mano_suav = None

        # anclaje + rotación 3D con suavizado
        self.figura_anclada = None
        self.R_mano_suav = None
        self.escala_mano_ref = None

        # agarre 2D
        self.grupo_agarrado = None
        self.offset_grupo = None
        self.vertice_resaltado = None

    # ---------------- YUNET / CÁMARA ----------------
    def _inicializar_yunet(self):
        if not os.path.exists(self.ruta_modelo_rostros):
            logger.info("⚠️ Modelo YuNet no encontrado"); self.usar_rostros = False; return
        try:
            self.detector_rostros = cv2.FaceDetectorYN.create(
                self.ruta_modelo_rostros, "", (320,320),
                self.umbral_confianza_rostro, 0.3, 5000)
            logger.info("✅ YuNet inicializado (umbral 0.85)")
        except Exception as e:
            logger.info(f"⚠️ YuNet falló: {e}"); self.usar_rostros = False

    def abrir_camara(self):
        backends = [("CAP_DSHOW", cv2.CAP_DSHOW), ("CAP_MSMF", cv2.CAP_MSMF), ("DEFAULT", 0)]
        for nombre, backend in backends:
            logger.info(f"🔌 Probando backend {nombre}...")
            try:
                cap = (cv2.VideoCapture(self.indice_camara) if backend==0
                       else cv2.VideoCapture(self.indice_camara, backend))
            except Exception as e:
                logger.info(f"   ⚠️ Error: {e}"); continue
            if not cap.isOpened():
                logger.info(f"   ❌ No abrió con {nombre}"); cap.release(); continue
            ok=False
            for _ in range(10):
                ret, frame = cap.read()
                if ret and frame is not None and frame.size>0:
                    ok=True; break
                time.sleep(0.1)
            if not ok:
                logger.info(f"   ❌ {nombre} no entrega frames"); cap.release(); continue
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE,1); cap.set(cv2.CAP_PROP_FPS,30)
            except Exception: pass
            self.cap=cap; self.fps=int(cap.get(cv2.CAP_PROP_FPS)) or 30
            self.ancho=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            self.alto=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            logger.info(f"✅ Cámara abierta con {nombre} ({self.ancho}x{self.alto} @ {self.fps})")
            return True
        logger.info(f"❌ No se pudo abrir la cámara {self.indice_camara}")
        return False

    def detectar_rostros(self, frame):
        if not self.usar_rostros or self.detector_rostros is None: return []
        try:
            h,w = frame.shape[:2]
            self.detector_rostros.setInputSize((w,h))
            _, faces = self.detector_rostros.detect(frame)
            if faces is None: return []
            out=[]
            for face in faces:
                conf=float(face[-1])
                if conf < self.umbral_confianza_rostro: continue
                x,y,fw,fh = face[:4].astype(int)
                pts = face[4:14].astype(float).reshape(-1,2)
                out.append({'bbox':(x,y,fw,fh),'confianza':conf,'area':fw*fh,
                            'centro':(x+fw//2,y+fh//2),'puntos_clave':pts})
            return out
        except Exception as e:
            logger.info(f"⚠️ Error YuNet: {e}"); return []

    def _firma_rostro(self, rostro, frame_shape):
        H,W = frame_shape[:2]; cx,cy = rostro['centro']
        return (round(cx/W/0.05), round(cy/H/0.05),
                round(math.sqrt(rostro['area'])/20.0))

    def filtrar_detecciones_pendientes(self, rostros, frame_shape):
        H,W = frame_shape[:2]; validos=[]; pend={}
        for r in rostros:
            cx,cy = r['centro']; cx_n, cy_n = cx/W, cy/H
            coincide = any(math.hypot(cx_n-tr.cx_norm, cy_n-tr.cy_norm) <
                           self.max_dist_asociacion*1.5 for tr in self.tracks.values())
            if coincide: validos.append(r); continue
            firma = self._firma_rostro(r, frame_shape)
            encontrada=None
            for fp, info in self.detecciones_pendientes.items():
                pcx,pcy = info['rostro']['centro']
                if math.hypot(cx_n-pcx/W, cy_n-pcy/H) < self.umbral_firma_dist:
                    encontrada=fp; break
            if encontrada is not None:
                info=self.detecciones_pendientes.pop(encontrada)
                info['count']+=1; info['rostro']=r
                if info['count'] >= self.frames_confirmacion: validos.append(r)
                else: pend[encontrada]=info
            else:
                pend[firma]={'count':1,'rostro':r,'frames':self.frames_procesados}
        self.detecciones_pendientes={k:v for k,v in pend.items()
                                     if self.frames_procesados-v['frames']<20}
        return validos

    @staticmethod
    def _iou(a,b):
        ax0,ay0,ax1,ay1=a; bx0,by0,bx1,by1=b
        ix0=max(ax0,bx0); iy0=max(ay0,by0); ix1=min(ax1,bx1); iy1=min(ay1,by1)
        iw=max(0,ix1-ix0); ih=max(0,iy1-iy0); inter=iw*ih
        aa=max(1,(ax1-ax0)*(ay1-ay0)); ab=max(1,(bx1-bx0)*(by1-by0))
        return inter/float(aa+ab-inter+1e-6)

    def _bbox_rostro_xyxy(self, rostro):
        x,y,fw,fh=rostro['bbox']; return (x,y,x+fw,y+fh)

    def asociar_rostros(self, rostros, frame_shape):
        H,W=frame_shape[:2]; asignados=set(); asoc={}
        orden=sorted(range(len(rostros)), key=lambda i:-rostros[i]['area'])
        for i in orden:
            r=rostros[i]; cx,cy=r['centro']; cx_n,cy_n=cx/float(W),cy/float(H)
            mejor_id=None; mejor_score=-1
            for tid,tr in self.tracks.items():
                if tid in asignados: continue
                d=math.hypot(cx_n-tr.cx_norm, cy_n-tr.cy_norm)
                iou=self._iou(self._bbox_rostro_xyxy(r), self._bbox_rostro_xyxy({'bbox': tr.bbox_rostro}))
                if d>self.max_dist_asociacion and iou<self.umbral_iou_asociacion: continue
                if tr.area_rostro>0:
                    ratio=r['area']/tr.area_rostro
                    if ratio>self.max_ratio_area or ratio<1.0/self.max_ratio_area: continue
                score=(1.0-d)*0.6+iou*0.4
                if score>mejor_score: mejor_score=score; mejor_id=tid
            asoc[i]=mejor_id
            if mejor_id is not None: asignados.add(mejor_id)
        return asoc

    def _metricas_rostro(self, rostro):
        pts=rostro.get('puntos_clave'); x,y,fw,fh=rostro['bbox']
        if pts is None or len(pts)<5 or fw<=0 or fh<=0: return {}
        ojo_d,ojo_i,nariz,com_d,com_i=pts[:5]
        d_ojos=float(np.linalg.norm(ojo_d-ojo_i)); ancho_boca=float(np.linalg.norm(com_d-com_i))
        return {'aspecto': fw/float(fh), 'ratio_ojos': d_ojos/float(fw),
                'ratio_boca': ancho_boca/float(fw),
                'ojo_nariz': float(np.linalg.norm((ojo_d+ojo_i)/2.0-nariz))/float(fh)}

    def _metricas_ropa(self, frame, rect):
        if rect is None: return None, {}
        x0,y0,x1,y1=rect; h=y1-y0; w=x1-x0
        if h<20 or w<20: return None, {}
        roi=frame[max(0,y0+int(h*0.55)):min(frame.shape[0],y1),
                  max(0,x0+int(w*0.10)):min(frame.shape[1],x1-int(w*0.10))]
        if roi.size==0: return None, {}
        hsl=cv2.cvtColor(roi, cv2.COLOR_BGR2HLS); l_ch=hsl[:,:,2]
        hist=cv2.calcHist([hsl],[0,1],None,[16,16],[0,180,0,256])
        cv2.normalize(hist,hist); hist=hist.flatten()
        return hist, {'frac_oscuro':float(np.mean(l_ch<60)),
                      'frac_claro':float(np.mean(l_ch>180)),
                      'aspecto_ropa':(x1-x0)/float(max(h,1))}

    def _vector_identidad(self, mr, mropa, area):
        if not mr or not mropa: return None
        an=math.log1p(math.sqrt(max(area,1.0)))/math.log1p(600.0)
        return np.array([mr['aspecto'],mr['ratio_ojos'],mr['ratio_boca'],
                         mr['ojo_nariz'],mropa['frac_oscuro'],mropa['frac_claro'],
                         mropa['aspecto_ropa'],an], dtype=np.float32)

    def _similitud_vector(self, v1, v2):
        if v1 is None or v2 is None or v1.shape!=v2.shape: return 0.0
        return max(0.0,min(1.0, 1.0-float(np.linalg.norm(v1-v2))/2.0))

    def _comparar_con_identidades(self, vec):
        mejor=None; ms=0.0
        for nombre,p in self.identidades.items():
            s=self._similitud_vector(vec, p['vector'])
            if s>ms: ms=s; mejor=nombre
        return mejor, ms

    def _cargar_identidades(self):
        if os.path.exists(self.ruta_identidades):
            try:
                with open(self.ruta_identidades,"r",encoding="utf-8") as f: data=json.load(f)
                for nombre,p in data.items():
                    self.identidades[nombre]={'vector':np.array(p['vector'],dtype=np.float32),
                        'hist_ropa': (np.array(p['hist_ropa'],dtype=np.float32)
                                      if p.get('hist_ropa') is not None else None),
                        'metricas_rostro': p.get('metricas_rostro',{}),
                        'metricas_ropa': p.get('metricas_ropa',{})}
                logger.info(f"📂 Identidades cargadas: {list(self.identidades.keys())}")
            except Exception as e:
                logger.info(f"⚠️ Error cargando identidades: {e}")

    def _guardar_identidades(self):
        try:
            data={n:{'vector':p['vector'].tolist(),
                     'hist_ropa': (p['hist_ropa'].tolist()
                                   if p.get('hist_ropa') is not None else None),
                     'metricas_rostro':p.get('metricas_rostro',{}),
                     'metricas_ropa':p.get('metricas_ropa',{})}
                  for n,p in self.identidades.items()}
            with open(self.ruta_identidades,"w",encoding="utf-8") as f:
                json.dump(data,f,indent=2,ensure_ascii=False)
            logger.info("💾 Identidades guardadas")
        except Exception as e:
            logger.info(f"⚠️ Error guardando: {e}")

    # ---------------- ÁREA / BORDES ----------------
    def _rect_busqueda_inicial(self, rostro, frame_shape):
        H,W=frame_shape[:2]; x,y,fw,fh=rostro['bbox']
        ancho=fw*self.factor_ancho_busqueda; alto=fh*self.factor_alto_busqueda
        cx=x+fw/2.0; x0=int(cx-ancho/2.0); x1=int(cx+ancho/2.0)
        y0=int(y-fh*0.5); y1=int(y+fh+alto)
        mx=int(ancho*self.margen_busqueda); my=int(alto*self.margen_busqueda)
        return (max(0,x0-mx), max(0,y0-my), min(W,x1+mx), min(H,y1+my))

    def _estimar_area_persona(self, frame, rect, rostro=None):
        x0,y0,x1,y1=rect
        if x1<=x0 or y1<=y0: return 0.0, None
        roi=frame[y0:y1,x0:x1]
        if roi.size==0: return 0.0, None
        try:
            gris=cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            hsl=cv2.cvtColor(roi, cv2.COLOR_BGR2HLS)
            bordes=self.detectar_bordes_vectorizado(gris,hsl,
                umbral_gris=self.umbral_gris_persona, umbral_hsl=self.umbral_hsl_persona)
            kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))
            cerrado=cv2.morphologyEx(bordes,cv2.MORPH_CLOSE,kernel,3)
            conts,_=cv2.findContours(cerrado,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
            if not conts: return 0.0, None
            if rostro is not None:
                rx,ry,rw,rh=rostro['bbox']; rcx=(rx-x0)+rw/2.0; rcy=(ry-y0)+rh/2.0
            else:
                rcx=(x1-x0)/2.0; rcy=(y1-y0)/3.0
            area_total=0.0; cercanos=[]; lim=max(x1-x0,y1-y0)*0.65
            for c in conts:
                ac=cv2.contourArea(c)
                if ac<400: continue
                bx,by,bw,bh=cv2.boundingRect(c); ccx=bx+bw/2.0; ccy=by+bh/2.0
                if (cv2.pointPolygonTest(c,(rcx,rcy),False)>=0 or
                        math.hypot(ccx-rcx,ccy-rcy)<lim):
                    area_total+=ac; cercanos.append(c)
            if not cercanos: return 0.0, None
            union=np.zeros(gris.shape,dtype=np.uint8)
            for c in cercanos: cv2.drawContours(union,[c],-1,255,-1)
            k2=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(15,15))
            union=cv2.morphologyEx(union,cv2.MORPH_CLOSE,k2,2)
            return max(area_total, float(np.sum(union>0))), None
        except Exception as e:
            logger.info(f"⚠️ Error área: {e}"); return 0.0, None

    def detectar_bordes_vectorizado(self, grises, imagen_hsl,
                                    umbral_gris=None, umbral_hsl=None):
        ug=self.umbral_gris if umbral_gris is None else umbral_gris
        uh=self.umbral_hsl if umbral_hsl is None else umbral_hsl
        h_ch=imagen_hsl[:,:,0].astype(np.int16); s_ch=imagen_hsl[:,:,1].astype(np.int16)
        l_ch=imagen_hsl[:,:,2].astype(np.int16); g_i=grises.astype(np.int16)
        height,width=grises.shape
        eb_g=np.zeros((height,width),dtype=bool)
        for dy in [-1,0,1]:
            for dx in [-1,0,1]:
                if dy==0 and dx==0: continue
                y1=max(0,dy); y2=height+min(0,dy); x1=max(0,dx); x2=width+min(0,dx)
                y1o=max(0,-dy); y2o=height+min(0,-dy); x1o=max(0,-dx); x2o=width+min(0,-dx)
                dg=np.abs(g_i[y1o:y2o,x1o:x2o]-g_i[y1:y2,x1:x2])
                eb_g[y1:y2,x1:x2]|=(dg>ug)
        eb_h=np.zeros((height,width),dtype=bool)
        for dy in [-1,0,1]:
            for dx in [-1,0,1]:
                if dy==0 and dx==0: continue
                y1=max(0,dy); y2=height+min(0,dy); x1=max(0,dx); x2=width+min(0,dx)
                y1o=max(0,-dy); y2o=height+min(0,-dy); x1o=max(0,-dx); x2o=width+min(0,-dx)
                dh=np.abs(h_ch[y1o:y2o,x1o:x2o]-h_ch[y1:y2,x1:x2])
                ds=np.abs(s_ch[y1o:y2o,x1o:x2o]-s_ch[y1:y2,x1:x2])
                dl=np.abs(l_ch[y1o:y2o,x1o:x2o]-l_ch[y1:y2,x1:x2])
                eb_h[y1:y2,x1:x2]|=((dh>uh)|(ds>uh)|(dl>uh))
        return ((eb_g&eb_h)*255).astype(np.uint8)

    def _actualizar_perfil_track(self, frame, tr, rostro):
        mr=self._metricas_rostro(rostro)
        hr,mropa=self._metricas_ropa(frame,tr.rect_seguimiento)
        tr.ultimas_metricas={'rostro':mr,'ropa':mropa}
        vec=self._vector_identidad(mr,mropa,tr.area_rostro)
        if vec is not None:
            tr.perfil_vector=vec if tr.perfil_vector is None else 0.85*tr.perfil_vector+0.15*vec
        if hr is not None:
            tr.hist_ropa=hr if tr.hist_ropa is None else 0.85*tr.hist_ropa+0.15*hr
        return vec

    def _procesar_nuevo_track_identidad(self, tr, vec):
        if tr.nombre and not tr.nombre.startswith("desconocido"): return
        if vec is None: return
        if not tr.perfil_rapido_listo:
            tr.perfil_rapido_samples.append(vec)
            if len(tr.perfil_rapido_samples)>=self.frames_perfil_rapido:
                vec_rapido=np.mean(np.stack(tr.perfil_rapido_samples),axis=0)
                tr.perfil_rapido_listo=True
                nombre,sim=self._comparar_con_identidades(vec_rapido)
                if nombre is not None and sim>=self.similitud_minima_reid:
                    tr.candidato_identidad=nombre
                    tr.verificacion_restante=self.frames_verificacion
                    tr.verificacion_samples=[]
                    logger.info(f"🔎 ID {tr.id}: candidato '{nombre}' (sim {sim*100:.1f}%) → verificando")
                else:
                    tr.nombre=f"desconocido_{tr.id}"
            return
        if tr.candidato_identidad is not None and tr.verificacion_restante>0:
            tr.verificacion_samples.append(vec); tr.verificacion_restante-=1
            if tr.verificacion_restante==0:
                vecs=tr.verificacion_samples+tr.perfil_rapido_samples
                vec_prom=np.mean(np.stack(vecs),axis=0)
                nombre,sim=self._comparar_con_identidades(vec_prom)
                if nombre==tr.candidato_identidad and sim>=self.similitud_minima_reid:
                    tr.nombre=tr.candidato_identidad
                    logger.info(f"✅ ID {tr.id} reidentificado como '{tr.nombre}' ({sim*100:.1f}%)")
                else:
                    tr.nombre=f"desconocido_{tr.id}"
                    logger.info(f"❌ ID {tr.id}: verificación falló → desconocido")
                tr.candidato_identidad=None; tr.verificacion_samples=[]

    def actualizar_tracks(self, frame, rostros):
        frame_shape=frame.shape
        filtrados=self.filtrar_detecciones_pendientes(rostros,frame_shape)
        asoc=self.asociar_rostros(filtrados,frame_shape)
        for i,r in enumerate(filtrados):
            tid=asoc.get(i)
            if tid is None:
                nid=self.siguiente_id; self.siguiente_id+=1
                tr=TrackPersona(nid,r,frame_shape)
                tr.primera_aparicion_frame=self.frames_procesados
                self.tracks[nid]=tr
                if self.id_estandar is None:
                    self.id_estandar=nid; tr.es_estandar=True
                    logger.info(f"⭐ Estándar: ID {nid}")
                else:
                    logger.info(f"🆕 Nueva persona ID {nid}")
                self._definir_cuadro_track(frame,tr,r)
                vec=self._actualizar_perfil_track(frame,tr,r)
                self._procesar_nuevo_track_identidad(tr,vec)
            else:
                tr=self.tracks[tid]
                tr.actualizar_con_deteccion(r,frame_shape)
                if self.frames_procesados-tr.ultimo_frame_reestimacion>=self.frames_entre_reestimaciones:
                    self._definir_cuadro_track(frame,tr,r)
                else:
                    self._seguir_cuadro_track(frame,tr,{'bbox':tr.bbox_rostro})
                vec=self._actualizar_perfil_track(frame,tr,r)
                self._procesar_nuevo_track_identidad(tr,vec)
        vistos=set(asoc.values()); vistos.discard(None)
        for tid in list(self.tracks.keys()):
            if tid not in vistos:
                tr=self.tracks[tid]; tr.frames_sin_rostro+=1
                if tr.frames_sin_rostro>self.max_frames_sin_rostro:
                    logger.info(f"🗑️ Track ID {tid} eliminado")
                    if tid==self.id_estandar: self.id_estandar=None
                    del self.tracks[tid]
        if self.id_estandar is None and self.tracks:
            ma=min(self.tracks.values(), key=lambda t: t.primera_aparicion_frame or 1e9)
            self.id_estandar=ma.id; ma.es_estandar=True
            logger.info(f"⭐ Estándar reasignado a ID {ma.id}")

    def iniciar_registro(self, nombre, frame_actual):
        if not self.tracks: logger.info("⚠️ No hay persona en cámara"); return
        tr=max(self.tracks.values(), key=lambda t: t.area_rostro)
        self.modo_registro=True; self.registro_nombre=nombre
        self.registro_frames=[]; self.registro_track_id=tr.id
        logger.info(f"📝 Registrando '{nombre}' sobre ID {tr.id}")
        if RETINAFACE_DISPONIBLE:
            self.retina_hilo=RegistroRetinaHilo(frame_actual.copy(),nombre)
            self.retina_hilo.start()

    def _procesar_registro(self, tr, frame):
        if not self.modo_registro or tr.id!=self.registro_track_id: return
        if self.retina_hilo is not None and self.retina_hilo.terminado:
            if self.retina_hilo.resultado is not None:
                r_ret=self.retina_hilo.resultado
                mr=self._metricas_rostro(r_ret)
                hr,mropa=self._metricas_ropa(frame,tr.rect_seguimiento)
                vec=self._vector_identidad(mr,mropa,r_ret['area'])
                if vec is not None:
                    self.registro_frames.append({'vector':vec,'hist_ropa':hr,
                                                 'metricas_rostro':mr,'metricas_ropa':mropa})
                logger.info("   ✅ Puntos clave de RetinaFace usados")
            else:
                logger.info("   ⚠️ RetinaFace no detectó rostro; usando YuNet")
            self.retina_hilo=None
        if tr.perfil_vector is None: return
        self.registro_frames.append({'vector':tr.perfil_vector.copy(),
            'hist_ropa':tr.hist_ropa.copy() if tr.hist_ropa is not None else None,
            'metricas_rostro':dict(tr.ultimas_metricas.get('rostro',{})),
            'metricas_ropa':dict(tr.ultimas_metricas.get('ropa',{}))})
        if len(self.registro_frames)>=self.registro_frames_objetivo:
            vecs=np.stack([f['vector'] for f in self.registro_frames])
            vec_prom=np.mean(vecs,axis=0)
            hists=[f['hist_ropa'] for f in self.registro_frames if f['hist_ropa'] is not None]
            hp=np.mean(np.stack(hists),axis=0) if hists else None
            self.identidades[self.registro_nombre]={
                'vector':vec_prom.astype(np.float32),
                'hist_ropa': hp.astype(np.float32) if hp is not None else None,
                'metricas_rostro':self.registro_frames[-1]['metricas_rostro'],
                'metricas_ropa':self.registro_frames[-1]['metricas_ropa']}
            self._guardar_identidades()
            tr.nombre=self.registro_nombre
            logger.info(f"✅ Identidad '{self.registro_nombre}' registrada")
            self.modo_registro=False; self.registro_nombre=""
            self.registro_frames=[]; self.registro_track_id=None

    def _definir_cuadro_track(self, frame, tr, rostro):
        H,W=frame.shape[:2]; x,y,fw,fh=rostro['bbox']
        rect_busq=self._rect_busqueda_inicial(rostro,frame.shape)
        area,grad=self._estimar_area_persona(frame,rect_busq,rostro)
        tr.gradiente=grad
        if area<=0: area=float(fw*fh)*12.0
        tr.area_persona_est=area; tr.historial_area.append(area)
        ap=sum(tr.historial_area)/len(tr.historial_area)
        ancho=math.sqrt(max(ap,1.0))*self.factor_ancho_area
        ancho=max(fw*self.min_factor_rostro,
                  min(min(W*0.95,fw*self.max_factor_rostro),ancho))
        alto=fh*self.mult_alto_seg; cx=x+fw/2.0
        x0=int(cx-ancho/2.0); x1=int(cx+ancho/2.0)
        y0=int(y-fh*self.offset_y_arriba); y1=int(y0+alto)
        x0=max(0,x0); x1=min(W,x1); y0=max(0,y0); y1=min(H,y1)
        nuevo=(x0,y0,x1,y1)
        if tr.rect_seguimiento is None:
            tr.rect_seguimiento=nuevo
        else:
            a=self.suavizado_rect
            rx0,ry0,rx1,ry1=tr.rect_seguimiento
            tr.rect_seguimiento=(int(rx0*(1-a)+x0*a),int(ry0*(1-a)+y0*a),
                                 int(rx1*(1-a)+x1*a),int(ry1*(1-a)+y1*a))
        tr.ultimo_frame_reestimacion=self.frames_procesados

    def _seguir_cuadro_track(self, frame, tr, rostro):
        H,W=frame.shape[:2]; x,y,fw,fh=rostro['bbox']
        if tr.rect_seguimiento is not None:
            rx0,ry0,rx1,ry1=tr.rect_seguimiento; ancho=rx1-rx0
        else:
            ancho=math.sqrt(max(tr.area_persona_est,1.0))*self.factor_ancho_area
        alto=fh*self.mult_alto_seg; cx=x+fw/2.0
        x0=int(cx-ancho/2.0); x1=int(cx+ancho/2.0)
        y0=int(y-fh*self.offset_y_arriba); y1=int(y0+alto)
        x0=max(0,x0); x1=min(W,x1); y0=max(0,y0); y1=min(H,y1)
        nuevo=(x0,y0,x1,y1)
        if tr.rect_seguimiento is None:
            tr.rect_seguimiento=nuevo
        else:
            a=self.suavizado_rect
            rx0,ry0,rx1,ry1=tr.rect_seguimiento
            tr.rect_seguimiento=(int(rx0*(1-a)+x0*a),int(ry0*(1-a)+y0*a),
                                 int(rx1*(1-a)+x1*a),int(ry1*(1-a)+y1*a))

    # ---------------- MANOS + ROTACIÓN 3D ----------------
    def _actualizar_manos(self, frame):
        if not self.manos_activo or self.manos_hilo is None: return
        self.manos_hilo.enviar_frame(frame.copy(), self.frames_procesados)
        manos, fid = self.manos_hilo.obtener_resultado()
        if fid > self.ultimo_frame_manos_id:
            self.manos_actuales = manos; self.ultimo_frame_manos_id = fid

    def _dedos_extendidos(self, lm):
        puntas=[4,8,12,16,20]; bases=[2,6,10,14,18]; n=0
        for p,b in zip(puntas,bases):
            d_p=np.linalg.norm(np.array(lm[p][:2])-np.array(lm[0][:2]))
            d_b=np.linalg.norm(np.array(lm[b][:2])-np.array(lm[0][:2]))
            if d_p>d_b*1.25: n+=1
        return n

    def _matriz_rotacion_mano(self, lm):
        p0 = np.array(lm[0], dtype=np.float32)
        p5 = np.array(lm[5], dtype=np.float32)
        p17 = np.array(lm[17], dtype=np.float32)
        x = p5 - p0; y = p17 - p5
        if np.linalg.norm(x) < 1e-6 or np.linalg.norm(y) < 1e-6:
            return np.eye(3, dtype=np.float32)
        x = x / np.linalg.norm(x)
        y = y - np.dot(y, x) * x
        if np.linalg.norm(y) < 1e-6: return np.eye(3, dtype=np.float32)
        y = y / np.linalg.norm(y)
        z = np.cross(x, y); z = z / (np.linalg.norm(z)+1e-6)
        R = np.stack([x, y, z], axis=1).astype(np.float32)
        U, _, Vt = np.linalg.svd(R)
        R = U @ Vt
        if np.linalg.det(R) < 0:
            U[:, -1] *= -1; R = U @ Vt
        return R.astype(np.float32)

    def _analizar_mano(self, frame, mano):
        H,W=frame.shape[:2]; lm=mano['landmarks']
        if len(lm)<21: return None
        pts_px=np.array([[int(p[0]*W),int(p[1]*H)] for p in lm],dtype=np.int32)
        hull=cv2.convexHull(pts_px); area_mano=float(cv2.contourArea(hull))
        x,y,w,h=cv2.boundingRect(hull); cx=int(x+w/2); cy=int(y+h/2)
        tam_mano=max(float(np.linalg.norm(
            np.array(lm[0][:2],dtype=float).reshape(-1)[:2]-
            np.array(lm[9][:2],dtype=float).reshape(-1)[:2])),0.01)
        # suavizado de tam_mano
        if self.tam_mano_suav is None: self.tam_mano_suav = tam_mano
        else: self.tam_mano_suav = 0.8*self.tam_mano_suav + 0.2*tam_mano
        pulgar=np.array(lm[4][:2],dtype=float).reshape(-1)[:2]
        indice=np.array(lm[8][:2],dtype=float).reshape(-1)[:2]
        dist_pinza=float(np.linalg.norm(pulgar-indice)); ratio_pinza=dist_pinza/tam_mano
        if not self.estado_pinza: pinza=ratio_pinza<self.umbral_pinza_on
        else: pinza=ratio_pinza<self.umbral_pinza_off
        self.estado_pinza=pinza
        n_dedos=self._dedos_extendidos(lm)
        puño_cerrado=(n_dedos<=1); mano_abierta=(n_dedos>=4)
        cx_n=cx/float(W); pos_h="IZQ" if cx_n<0.35 else ("DER" if cx_n>0.65 else "CENTRO")
        if self.area_mano_ref>0:
            escala=math.sqrt(max(area_mano,1.0)/self.area_mano_ref)
            prof="CERCA" if escala>1.25 else ("LEJOS" if escala<0.75 else "MEDIA")
        else:
            self.area_mano_ref=area_mano; prof="REF"
        self.area_mano_ref=0.9*self.area_mano_ref+0.1*area_mano
        eps=0.02*cv2.arcLength(hull,True)
        hull_suave=cv2.approxPolyDP(hull,eps,True)
        cv2.polylines(frame,[hull_suave],True,self.color_mano_borde,2)
        cv2.rectangle(frame,(x,y),(x+w,y+h),self.color_mano_bbox,1)
        cv2.putText(frame,f"MANO {mano['handedness']} | {area_mano:.0f}px2",
                    (x,y+h+16),cv2.FONT_HERSHEY_SIMPLEX,0.45,self.color_mano_borde,1,cv2.LINE_AA)
        cv2.putText(frame,f"{pos_h} | {prof} | dedos:{n_dedos} | "
                          f"{'PINZA' if pinza else ('PUÑO' if puño_cerrado else 'ABIERTA')}",
                    (x,y+h+32),cv2.FONT_HERSHEY_SIMPLEX,0.42,self.color_mano_borde,1,cv2.LINE_AA)
        cx_p=float((pulgar[0]+indice[0])/2.0*W); cy_p=float((pulgar[1]+indice[1])/2.0*H)
        ang_mano=math.degrees(math.atan2(float(lm[8][1]-lm[0][1]), float(lm[8][0]-lm[0][0])))
        R_mano = self._matriz_rotacion_mano(lm)
        if self.R_mano_suav is None: self.R_mano_suav = R_mano
        else:
            R_mano_s = 0.65*self.R_mano_suav + 0.35*R_mano
            U, _, Vt = np.linalg.svd(R_mano_s)
            self.R_mano_suav = (U @ Vt).astype(np.float32)
        return {'handedness':mano['handedness'],'bbox':(x,y,w,h),'centro':(cx,cy),
                'area':area_mano,'pos_horizontal':pos_h,'profundidad':prof,
                'dedos_extendidos':n_dedos,'pinza_cerrada':bool(pinza),
                'puño_cerrado':bool(puño_cerrado),'mano_abierta':bool(mano_abierta),
                'tam_mano':float(self.tam_mano_suav),'angulo_mano':float(ang_mano),
                'R_mano':self.R_mano_suav.copy(),'cx_p':cx_p,'cy_p':cy_p}

    def _buscar_vertice_cercano(self, x_px, y_px, radio=45):
        mejor=None; mejor_d=radio
        for i,v in enumerate(self.escena.vertices):
            d=math.hypot(float(v[0])-float(x_px), float(v[1])-float(y_px))
            if d<mejor_d: mejor_d=d; mejor=i
        return mejor

    def _buscar_arista_cercana(self, x_px, y_px, radio=35):
        mejor=None; mejor_d=radio
        for idx,(i,j) in enumerate(self.escena.aristas):
            p1=self.escena.vertices[i].astype(float); p2=self.escena.vertices[j].astype(float)
            v=p2-p1; w=np.array([float(x_px),float(y_px)])-p1
            t=float(np.dot(v,w)/(np.dot(v,v)+1e-6)); t=max(0.0,min(1.0,t))
            proy=p1+t*v; d=float(np.linalg.norm(proy-np.array([float(x_px),float(y_px)])))
            if d<mejor_d: mejor_d=d; mejor=idx
        return mejor

    def _procesar_mano(self, frame, an):
        cx_p=float(an['cx_p']); cy_p=float(an['cy_p'])
        pinza=bool(an['pinza_cerrada']); puño=bool(an['puño_cerrado'])
        abierta=bool(an['mano_abierta'])
        tam_mano=float(an['tam_mano'])
        R_mano=an.get('R_mano', np.eye(3, dtype=np.float32))

        self.vertice_resaltado=self._buscar_vertice_cercano(cx_p,cy_p,45)
        arista_cercana=self._buscar_arista_cercana(cx_p,cy_p,35)

        # Anclaje 3D
        if self.figura_anclada is not None:
            fig=self.figura_anclada
            if abierta:
                fig.anclada=False
                logger.info(f"🖐️ Figura {fig.nombre} soltada")
                self.figura_anclada=None
                self.R_mano_anterior=None
                self.escala_mano_ref=None
            else:
                fig.centro=np.array([cx_p,cy_p],dtype=np.float32)
                if self.R_mano_anterior is not None:
                    R_delta = R_mano @ self.R_mano_anterior.T
                    fig.aplicar_rotacion(R_delta)
                self.R_mano_anterior = R_mano.copy()
                if self.escala_mano_ref is None: self.escala_mano_ref=tam_mano
                fig.escala=max(40.0,100.0*(tam_mano/self.escala_mano_ref))
            return

        if puño and self.figura_anclada is None and self.escena.figuras_3d:
            fig=min(self.escena.figuras_3d,
                    key=lambda f: math.hypot(f.centro[0]-cx_p,f.centro[1]-cy_p))
            if math.hypot(fig.centro[0]-cx_p,fig.centro[1]-cy_p)<180:
                self.figura_anclada=fig
                fig.anclada=True
                self.R_mano_anterior=R_mano.copy()
                self.escala_mano_ref=tam_mano
                logger.info(f"🧊 Figura {fig.nombre} anclada (rotación 3D activa)")
                return

        # Mover grupo agarrado
        if self.grupo_agarrado is not None:
            if not pinza:
                self.grupo_agarrado=None; self.offset_grupo=None
                logger.info("🖐️ Grupo soltado")
                return
            if self.offset_grupo is not None:
                objetivo=np.array([cx_p,cy_p],dtype=np.float32)+self.offset_grupo
            else:
                objetivo=np.array([cx_p,cy_p],dtype=np.float32)
            actual=np.mean([self.escena.vertices[i] for i in self.grupo_agarrado],axis=0)
            delta=objetivo-actual
            self.escena.mover_grupo(delta)
            return

        # Pinza: crear o agarrar
        if pinza and not self._pinza_flanco_ya_procesado:
            self._pinza_flanco_ya_procesado=True
            vc=self.vertice_resaltado
            if vc is not None:
                grp=None
                for g in self.escena.grupos:
                    if vc in g: grp=g; break
                if grp is None: grp=self.escena.grupo_actual[:] or [vc]
                self.grupo_agarrado=grp
                self.escena.vertice_arrastrado=vc
                self.offset_grupo=np.array([cx_p,cy_p],dtype=np.float32) - \
                    self.escena.vertices[vc]
                logger.info(f"✊ Grupo agarrado (vértice {vc})")
                return
            if arista_cercana is not None:
                i,j=self.escena.aristas[arista_cercana]
                grp=None
                for g in self.escena.grupos:
                    if i in g and j in g: grp=g; break
                if grp is None: grp=[i,j]
                self.grupo_agarrado=grp
                self.offset_grupo=np.array([cx_p,cy_p],dtype=np.float32) - \
                    (self.escena.vertices[i]+self.escena.vertices[j])/2.0
                logger.info(f"✊ Grupo agarrado (arista {arista_cercana})")
                return
            p_nuevo=np.array([cx_p,cy_p],dtype=np.float32)
            for i,v in enumerate(self.escena.vertices):
                if float(np.linalg.norm(v-p_nuevo))<8.0: return
            if puño:
                idx=self.escena.agregar_vertice(p_nuevo, conectar_a_grupo=True)
                logger.info(f"➕ Vértice {idx} (puño: conectado al grupo)")
            else:
                if self.escena.grupo_actual:
                    self.escena.iniciar_grupo_nuevo()
                idx=self.escena.agregar_vertice(p_nuevo, conectar_a_grupo=False)
                logger.info(f"➕ Vértice {idx} (nuevo grupo)")
            return

        if not pinza:
            self._pinza_flanco_ya_procesado=False

    def _dibujar_esqueleto_mano(self, frame):
        H,W=frame.shape[:2]
        conexiones=[(0,1),(1,2),(2,3),(3,4),(0,5),(5,6),(6,7),(7,8),
                    (5,9),(9,10),(10,11),(11,12),(9,13),(13,14),(14,15),
                    (15,16),(13,17),(0,17),(17,18),(18,19),(19,20)]
        for mano in self.manos_actuales:
            lm=mano['landmarks']
            for a,b in conexiones:
                p1=(int(lm[a][0]*W),int(lm[a][1]*H))
                p2=(int(lm[b][0]*W),int(lm[b][1]*H))
                cv2.line(frame,p1,p2,self.color_hueso,1)
            for i,pt in enumerate(lm):
                p=(int(pt[0]*W),int(pt[1]*H))
                color=self.color_pinza if i in (4,8) else self.color_punto
                cv2.circle(frame,p,3,color,-1)

    # ---------------- RELACIONES / ESTADO ----------------
    def analizar_relaciones(self, frame_shape):
        if self.id_estandar is None or self.id_estandar not in self.tracks: return
        ref=self.tracks[self.id_estandar]; area_ref=max(ref.area_rostro,1.0)
        for tid,tr in self.tracks.items():
            if tid==self.id_estandar:
                tr.escala_vs_ref=1.0; tr.pos_horizontal="CENTRO"
                tr.pos_profundidad="ESTÁNDAR"; tr.pos_luz="REF"; continue
            tr.escala_vs_ref=math.sqrt(max(tr.area_rostro,1.0)/area_ref)
            tr.pos_profundidad=("ADELANTE" if tr.escala_vs_ref>self.umbral_escala_cerca
                                else ("ATRÁS" if tr.escala_vs_ref<self.umbral_escala_lejos
                                      else "MISMA PROF"))
            tr.rel_x=tr.cx_norm-ref.cx_norm
            tr.pos_horizontal=("CENTRO" if abs(tr.rel_x)<self.umbral_rel_x
                               else ("IZQUIERDA" if tr.rel_x<0 else "DERECHA"))
            tr.pos_luz=("LUZ IZQ" if tr.rel_x<-self.umbral_rel_x
                        else ("LUZ DER" if tr.rel_x>self.umbral_rel_x else "LUZ CENTRO"))

    def actualizar_estado_camara(self):
        if not self.tracks:
            self.estado_camara=""; self.area_rostro_anterior_global=0.0; return
        rp=max(self.tracks.values(), key=lambda t: t.area_rostro)
        aa=float(rp.area_rostro)
        if self.area_rostro_anterior_global>0:
            c=(aa-self.area_rostro_anterior_global)/self.area_rostro_anterior_global
            if c>self.umbral_cambio_area_rostro: self.estado_camara="ACERCÁNDOSE"
            elif c<-self.umbral_cambio_area_rostro: self.estado_camara="ALEJÁNDOSE"
            else: self.estado_camara=""
        else: self.estado_camara=""
        self.area_rostro_anterior_global=aa

    def dibujar(self, frame):
        for tid,tr in self.tracks.items():
            if tr.rect_seguimiento is None:
                self._seguir_cuadro_track(frame,tr,{'bbox':tr.bbox_rostro})
            x0,y0,x1,y1=tr.rect_seguimiento
            color=(self.color_rect_estandar if tid==self.id_estandar
                   else self.color_rect_seg)
            if tr.nombre and not tr.nombre.startswith("desconocido"):
                color=self.color_identidad
            if tr.candidato_identidad is not None and tr.verificacion_restante>0:
                color=self.color_verificando
            cv2.rectangle(frame,(x0,y0),(x1,y1),color,2)
            nombre_txt=tr.nombre if tr.nombre else f"ID {tid}"
            if tr.candidato_identidad and tr.verificacion_restante>0:
                nombre_txt=f"¿{tr.candidato_identidad}? ({tr.verificacion_restante})"
            etiqueta=(f"★ {nombre_txt} | {tr.area_rostro:.0f}px2"
                      if tid==self.id_estandar
                      else f"{nombre_txt} | {tr.area_rostro:.0f}px2 | {tr.pos_horizontal}")
            cv2.putText(frame,etiqueta,(x0+5,y0+18),
                        cv2.FONT_HERSHEY_SIMPLEX,0.45,color,1,cv2.LINE_AA)
            rx,ry,rw,rh=tr.bbox_rostro
            cv2.rectangle(frame,(rx,ry),(rx+rw,ry+rh),self.color_bbox_rostro,1)
        if self.modo_registro:
            p=len(self.registro_frames)
            cv2.putText(frame,
                        f"REGISTRANDO '{self.registro_nombre}' {p}/{self.registro_frames_objetivo}",
                        (20,frame.shape[0]-20),cv2.FONT_HERSHEY_SIMPLEX,0.7,
                        (255,0,255),2,cv2.LINE_AA)
        if self.estado_camara:
            color=(0,0,255) if self.estado_camara=="ACERCÁNDOSE" else (0,255,0)
            cv2.putText(frame,self.estado_camara,(20,40),
                        cv2.FONT_HERSHEY_SIMPLEX,0.9,color,2,cv2.LINE_AA)

    def cerrar(self):
        if self.manos_hilo is not None:
            self.manos_hilo.detener=True; self.manos_hilo.join(timeout=1.0)
        if self.cap: self.cap.release()
