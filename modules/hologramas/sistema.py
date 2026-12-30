"""
Cámara + hologramas. Hereda de tu SistemaVisionIdentidad (VnAct): YuNet, seguimiento de
personas e identidad siguen siendo los suyos; aquí se cambia el bucle de ventana por un hilo
que entrega cada cuadro ya compuesto a la interfaz de Éter.
"""

import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

import cv2
import zlib

import numpy as np

from utils.logger import logger
from . import cuerpo, disenador, escultor, evetrismo, luz, medidas, modelos, permisos
from .comandos import interpretar, nombre_corto
from .gestos import EscenaHolo, Gestos
from .mirada import FlechasMirada, Mirada
from .luz import PALETAS
from .paneles import TIPOS
from .vn_act import ManosHilo, SistemaVisionIdentidad

ANCHO_ANALISIS = 640        # YuNet, identidad y manos trabajan en chico; se dibuja en grande
NOMBRES = {"piramide": "pirámide", "hexagono": "prisma hexagonal", "pentagono": "prisma pentagonal"}
FEMENINAS = {"piramide", "esfera"}
ESPERA_MANO = 0.018         # lo que un cuadro espera a su propia lectura de la mano
_CON_MANOS = re.compile(r"\s*[^.]*\b(?:puños?|pellizca|palmas?|índice|pinza)\b[^.]*\.")       # consejos que sin gestos no sirven
AYUDA = ("🔷 **Hologramas.** Di: `crea un cubo rojo`, `dos esferas`, `más grande`, `ponlo dorado`, `quita el cubo`, "
         "`hazlo 3D` (tu dibujo), `junta los hologramas`, `calibra mi mirada`, `borra todo`, `cierra los hologramas`.\n"
         "Que yo invente: `hazme una espada`, `agrégale alas`, `quita la guarda`, `desármalo`, `ármalo`.\n"
         "Con todo el detalle: `arma una pistola de manera exacta`, `hazlo de manera exacta` (cambia de modelo y tarda unos minutos).\n"
         "Tus diseños: `guarda esto como espada`, `trae mi espada`, `mis hologramas guardados`, `expórtalo a STL de 12 cm`.\n"
         "Puestos: `ancla el casco a mi cabeza`, `ponme los guantes`, `ancla la armadura a mi pecho`, `suelta el casco` (con el **puño** lo acomodas; si lo jalas lejos, te lo quitas).\n"
         "Paneles: `pon el reloj`, `panel del sistema`, `panel de música`, `panel de respuestas`, `quita los paneles`.\n"
         "Física: `pon gravedad`, `gravedad cero`, `gravedad de la luna`, `quita la gravedad`.\n"
         "Medidas: `muestra las medidas`, `que mida 12 cm`, `hazlo el doble de alto`.\n"
         "Permisos: `regístrame como Ana`, `autorízalo`, `autoriza a Juan`, `ya no autorices a Juan`, `¿quién tiene permiso?`, `obedece a todos`, `obedéceme solo a mí`.\n"
         "Para grabarte: `modo cámara` (imagen limpia, sin gestos), `activa los gestos`, `más arriba`, `muévelo a la derecha`, `quita el modo cámara`.\n"
         "Con las manos: **puño** sobre uno lo agarra y gira (las herramientas, del mango) · **palmas al frente y ábrelas**: se van a los lados · "
         "**dos puños** sobre una figura y sepáralos: la desarma (júntalos y se arma); abierta, un puño mueve una pieza · "
         "**índice quieto** sobre un botón: lo toca · **pinza en la punta de una medida**: estira · con gravedad, **la palma** empuja · "
         "**agarra, acelera y suelta**: lo lanza y se borra (con gravedad, rebota) · **manos en oración**: borra todo · "
         "**pinza y arrastra**: dibujas · **línea vertical**: barra de volumen, recórrela con el índice.")


class SistemaHologramas(SistemaVisionIdentidad):
    def __init__(self, al_cuadro, al_avisar=lambda texto: None, al_terminar=lambda error: None, indice_camara=0,
                 volumen=None):
        # Tu ManosHilo tal cual, con una mano. Pedirle dos cuesta el doble: mientras solo ve una, busca
        # palmas en cada cuadro. La segunda mano la busca otro hilo igual, a su paso, sin atrasar a la primera.
        super().__init__(indice_camara=indice_camara, num_manos=1)
        self.segunda = ManosHilo(self.manos_hilo.ruta, 2) if self.manos_hilo else None
        if self.segunda:
            self.segunda.start()
        self._segunda_id, self._segunda_manos, self._buscada, self._con_ajenos = -1, [], -1.0, False
        self.color_hueso, self.color_punto = PALETAS["azul"], (255, 255, 255)
        self.color_pinza = PALETAS["dorado"]
        self.al_cuadro, self.al_avisar, self.al_terminar = al_cuadro, al_avisar, al_terminar
        self.volumen = volumen          # objeto con get_volume() y set_volume(0-100); None = el de Windows
        self.escena = EscenaHolo()
        self.gestos = Gestos(self.escena, self._poner_volumen, al_avisar)
        self.cuerpo = cuerpo.Cuerpo()
        self.por_anclar = None          # dónde ponerte lo que se está armando
        self.mirada, self.flechas, self.ver_flechas = Mirada(), FlechasMirada(), True
        self._fijas = {}                # dibujos que no cambian: nombre → (clave, luz, x, y)
        self.cajas = []                 # (x, y, w, h, estado, nombre) de cada persona
        self.permisos = permisos.Permisos(al_avisar)
        self.varias = None              # con alguien ajeno a la vista hay que buscar hasta 4 manos: la tuya puede ser la tercera
        self._analisis, self._leidos = None, 0
        self._nuevo, self._ultimo_cuadro, self._sin_imagen = threading.Event(), None, False
        self.candado = threading.RLock()
        self._parar = threading.Event()
        self._nivel_puesto = None
        self.t = 0.0
        self.W, self.H = 1280, 720
        self.paleta = "azul"
        self.registro_pedido = None
        self.fps_real = 0.0
        self.ancho_cara = None
        self.taller = ThreadPoolExecutor(1, "HoloCara")
        self.consultar = None           # consultar(prompt, sistema, rol, esquema, largo) → texto; lo pone el chat
        self.disenando = None           # (nombre, dónde) de lo que se está inventando
        self.modo_camara = False        # para grabarte: ver poner_camara
        self._luz = luz.FONDO
        self.jugando = False            # la tarjeta de video es del juego
        self.prestar_gpu = nullcontext  # saca a Qwen de la tarjeta mientras dura y luego lo regresa; lo pone el chat

    # ---------------- ciclo de vida ----------------
    def iniciar(self):
        self.hilo = threading.Thread(target=self._correr, daemon=True, name="Hologramas")
        self.hilo.start()

    def detener(self):
        self._parar.set()

    def poner_camara(self, si):
        """
        Modo cámara: la imagen sale limpia para tu video y las manos no mandan hasta que lo pidas.
        De paso gasta mucho menos: a este tamaño, repartir cada operación entre todos los núcleos
        cuesta más que hacerla en uno (medido: de 29 % a 9 % de procesador, y cada cuadro sale antes).
        """
        if si == self.modo_camara:
            return
        with self.candado:
            self.modo_camara = si
            self.gestos.activar(not si)
        cv2.setNumThreads(1 if si else -1)      # es de todo Éter; -1 = como viene

    def abrir_camara(self):
        if not super().abrir_camara():
            return False
        self._elegir_formato()
        return True

    def _elegir_formato(self):
        """
        Muchas cámaras dan 720p a 10 fps si no aceptan MJPG, y eso se siente trabado.
        Se mide de verdad cada formato y se queda el primero fluido, o el mejor de todos.
        """
        def aplicar(ancho, alto, mjpg):
            pasos = [(cv2.CAP_PROP_FRAME_WIDTH, ancho), (cv2.CAP_PROP_FRAME_HEIGHT, alto), (cv2.CAP_PROP_FPS, 30)]
            if mjpg:
                foto = (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                pasos = [foto] + pasos + [foto]                 # según la cámara, cuenta antes o después del tamaño
            for prop, valor in pasos:
                try:
                    self.cap.set(prop, valor)
                except Exception:
                    pass

        def medir(n=9):
            for _ in range(4):
                self.cap.read()
            t, buenos, forma = time.perf_counter(), 0, (0, 0)
            for _ in range(n):
                if self._parar.is_set():
                    return 0.0, 0
                ret, f = self.cap.read()
                if ret and f is not None:
                    buenos, forma = buenos + 1, f.shape
            return buenos / max(1e-3, time.perf_counter() - t), forma[1]

        mejor = None
        for formato in ((1280, 720, True), (960, 540, True), (640, 480, True), (640, 480, False)):
            aplicar(*formato)
            fps, ancho = medir()
            logger.info(f"Hologramas: cámara {formato[0]}x{formato[1]} {'MJPG' if formato[2] else 'normal'} → "
                        f"{fps:.0f} fps, ancho real {ancho}")
            if self._parar.is_set():
                return
            if fps >= 23:
                return
            nota = fps * (ancho / 1280) ** 0.3
            if mejor is None or nota > mejor[0]:
                mejor = (nota, formato)
        aplicar(*mejor[1])
        logger.info(f"Hologramas: ninguna llega a 23 fps (¿poca luz?); me quedo con {mejor[1][:2]}")

    def _leer_camara(self):
        """Hilo aparte: siempre se dibuja el cuadro más nuevo, sin hacer fila si algo se tarda."""
        fallos = 0
        while not self._parar.is_set():
            ret, frame = self.cap.read()
            if ret and frame is not None:
                fallos, self._ultimo_cuadro = 0, frame
                self._leidos += 1
                self._nuevo.set()
                continue
            fallos += 1
            if fallos > 60:
                self._sin_imagen = True
                self._nuevo.set()
                return
            time.sleep(0.02)

    def _correr(self):
        error = lector = None
        try:
            if self.volumen is None:
                import comtypes
                comtypes.CoInitialize()         # el volumen de Windows se maneja desde este hilo
                from modules.system_control import SystemControl
                self.volumen = SystemControl()
            nivel = self.volumen.get_volume()
            self.escena.leer_nivel = lambda: (self.volumen.get_volume() or 0) / 100
            logger.info(f"Hologramas: volumen actual {nivel}")
            if not self.abrir_camara():
                error = "No pude abrir la cámara. ¿La está usando otra app o está tapada por privacidad? Si la tienes en OBS, quítala de tus fuentes."
                return
            lector = threading.Thread(target=self._leer_camara, daemon=True, name="HoloCamara")
            lector.start()
            antes = informe = time.perf_counter()
            hechos, gastado = 0, 0.0
            while not self._parar.is_set():
                if not self._nuevo.wait(0.5):
                    continue
                self._nuevo.clear()
                if self._sin_imagen:
                    error = "La cámara dejó de mandar imagen."
                    return
                frame, ahora = self._ultimo_cuadro, time.perf_counter()
                dt, antes = min(0.1, ahora - antes), ahora
                self.fps_real += (1 / max(dt, 1e-3) - self.fps_real) * 0.05
                try:
                    self.al_cuadro(self.procesar_cuadro(frame, dt))
                except Exception as e:
                    logger.exception(f"Hologramas: error en un cuadro: {e}")
                hechos, gastado = hechos + 1, gastado + time.perf_counter() - ahora
                if ahora - informe > 15:                        # para saber si frena la cámara o el dibujo
                    logger.info(f"Hologramas: cámara {self._leidos / (ahora - informe):.0f} fps, video {hechos / (ahora - informe):.0f} fps, "
                                f"{1000 * gastado / hechos:.0f} ms por cuadro")
                    informe, hechos, gastado, self._leidos = ahora, 0, 0.0, 0
        except Exception as e:
            logger.exception(f"Hologramas: {e}")
            error = f"Los hologramas se cerraron por un error: {e}"
        finally:
            self._parar.set()
            if lector:
                lector.join(2)          # soltar la cámara a media lectura puede trabarla
            for hilo in (self.segunda, self.varias):
                if hilo:
                    hilo.detener = True
            self.escena.paneles.terminar()
            self.taller.shutdown(wait=True)
            self.cerrar()
            if self.modo_camara:
                cv2.setNumThreads(-1)
            self.al_terminar(error)

    # ---------------- un cuadro ----------------
    def procesar_cuadro(self, frame, dt, manos=None):
        """Cámara (BGR) → imagen compuesta. `manos`: lecturas ya hechas (para pruebas)."""
        frame = cv2.flip(frame, 1)                              # espejo: tu izquierda es la izquierda
        if frame.shape[1] > 1280:
            frame = cv2.resize(frame, (1280, round(frame.shape[0] * 1280 / frame.shape[1])), interpolation=cv2.INTER_AREA)
        self.H, self.W = frame.shape[:2]
        k = self.W / ANCHO_ANALISIS
        chico = cv2.resize(frame, (ANCHO_ANALISIS, round(self.H / k)), interpolation=cv2.INTER_AREA) if k > 1 else frame
        k = self.W / chico.shape[1]
        self.t += dt
        self.frames_procesados += 1

        if self._analisis is None or self._analisis.done():     # la cara va a su paso, sin frenar el video
            if self._analisis is not None and self._analisis.exception():
                logger.error(f"Hologramas: análisis de cara: {self._analisis.exception()}")
            self._analisis = self.taller.submit(self._analizar_cara, frame, chico, k, self.t)

        nueva = True
        if manos is None:
            nueva = self._actualizar_manos(chico) if self._usa_manos() else self._sin_manos()
        else:
            self.manos_actuales = [{"landmarks": lm, "handedness": "?"} for lm in manos]
        pasan = self.permisos.pasan([m["landmarks"] for m in self.manos_actuales], self.W, self.H, self.t,
                                    [m["handedness"] for m in self.manos_actuales])
        self.manos_actuales = [m for m, ok in zip(self.manos_actuales, pasan) if ok][:2]

        # en tu video sales con tu luz normal, y baja suave cuando aparece un holograma para que resalte
        meta = 1.0 if self.modo_camara and not any(f.muere is None and not f.oculta for f in list(self.escena.figuras_3d)) else luz.FONDO
        self._luz += (meta - self._luz) * min(1.0, 4 * dt) if self.modo_camara else luz.FONDO - self._luz
        img = frame.copy() if self._luz > 0.995 else cv2.convertScaleAbs(frame, alpha=self._luz)
        with self.candado:
            self.gestos.actualizar([m["landmarks"] for m in self.manos_actuales], self.W, self.H, self.t, dt,
                                   self.ancho_cara, nueva, [m["handedness"] for m in self.manos_actuales])
            e = self.escena
            for f in e.figuras_3d:
                f.actualizar(self.t, dt)
            self.cuerpo.paso(e.figuras_3d, self.gestos, self.t, self.H)
            e.fisica.paso([f for f in e.figuras_3d if f.ancla is None], self.gestos.manos if self.gestos.activos else [],
                          self.W, self.H, self.t, dt)
            e.figuras_3d = [f for f in e.figuras_3d if f.muere is None or self.t - f.muere < 0.5]
            for f in e.figuras_3d:                                  # el cuarto del Evetrismo va detrás de todo
                if isinstance(f, evetrismo.Evetrismo) and not f.oculta:
                    f.ambiente(img, self.t, frame)
                    break
            # Las agarradas se redibujan siempre; de las demás, solo dos por cuadro, la más atrasada primero.
            turnos = sorted((f for f in e.figuras_3d if not f.anclada and not f.oculta), key=lambda f: f.turno)[:2]
            for f in sorted(e.figuras_3d, key=lambda f: (f.prof or 0, f.escala)):       # de lo más lejano a lo más cercano
                if f.oculta:
                    continue
                puede = f.anclada or any(f is g for g in turnos)
                cuerpo.pintar(img, f, self.gestos, self.t, puede)
                if puede:
                    f.turno = self.frames_procesados
                if f.anclada and not getattr(f, "en_puño", False):
                    self._mira(img, f)
                if getattr(f, "abierto", 0) > 0.5 and f.muere is None:
                    self._nombres_de_piezas(img, f)
            self._medir(img)
            self._suelo(img)
            self._pensando(img)
            self._dibujar_trazos(img)
            self._dibujar_barra(img)
            e.paneles.pintar(img, self.t, dt, self.paleta)
        if not self.modo_camara:
            self._dibujar_personas(img)
        if self.ver_flechas:
            self.flechas.pintar(img, self.mirada, self.t, dt)
        if self.gestos.activos:
            self._dibujar_esqueleto_mano(img)
            self._dibujar_ignoradas(img)
        return self._rotulos(img)

    def _usa_manos(self):
        """Buscarlas es lo que más gasta: sin gestos, solo si llevas algo puesto en ellas."""
        return self.gestos.activos or any(f.ancla is not None and f.ancla.parte == "mano" and f.muere is None for f in list(self.escena.figuras_3d))

    def _sin_manos(self):
        self.manos_actuales, self._segunda_manos = [], []
        return True

    def _actualizar_manos(self, frame):
        """True si hay lectura nueva. Espera un momento la de este mismo cuadro: el esqueleto cae sobre la mano."""
        if not self.manos_activo or self.manos_hilo is None:
            return False
        limite = time.perf_counter() + ESPERA_MANO
        antes = self.ultimo_frame_manos_id, self._segunda_id
        ajenos = self.permisos.hay_ajenos(self.t)
        if ajenos and self.varias is None:
            self.varias = ManosHilo(self.manos_hilo.ruta, 4)
            self.varias.start()
        buscador = self.varias if ajenos else self.segunda
        # el hilo rápido sigue una sola mano: se le tapan las ajenas para que se quede con la tuya
        self.manos_hilo.enviar_frame(self._sin_ajenas(frame) if ajenos else frame, self.frames_procesados)
        while True:
            manos, fid = self.manos_hilo.obtener_resultado()
            if fid >= self.frames_procesados or time.perf_counter() > limite:
                break
            time.sleep(0.001)
        self.ultimo_frame_manos_id = max(fid, self.ultimo_frame_manos_id)
        manos = list(manos)
        if not manos and not ajenos:
            self._segunda_manos = []
        else:
            h, w = frame.shape[:2]
            centro = lambda o: np.array(o["landmarks"], np.float32)[:, :2].mean(axis=0) * [w, h]
            # viéndola se sigue en cada cuadro; si no, se busca unas 8 veces por segundo
            if self._segunda_manos or self.t - self._buscada > 0.12:
                self._buscada = self.t
                buscador.enviar_frame(frame, self.frames_procesados)
            otras, fid = buscador.obtener_resultado()
            if (fid, ajenos) != (self._segunda_id, self._con_ajenos):
                self._segunda_id, self._con_ajenos = fid, ajenos
                self._segunda_manos = otras if ajenos or len(otras) == 2 else []
            if ajenos:                                          # todas las que no sean la que ya se tiene
                manos += [o for o in self._segunda_manos if all(np.linalg.norm(centro(o) - centro(m)) > 0.06 * w for m in manos[:1])]
            elif self._segunda_manos:                           # de las dos que ve, la que no es la primera
                p = centro(manos[0])
                manos.append(max(self._segunda_manos, key=lambda o: np.linalg.norm(centro(o) - p)))
        self.manos_actuales = manos
        return antes != (self.ultimo_frame_manos_id, self._segunda_id)

    def _sin_ajenas(self, frame):
        """El cuadro con las manos sin permiso tapadas, menos donde estorbarían a una tuya."""
        h, w = frame.shape[:2]

        def caja(lm):
            p = np.array(lm, np.float32)[:, :2] * [w, h]
            return p.min(axis=0), p.max(axis=0)
        tuyas = [caja(m["landmarks"]) for m in self.manos_actuales]
        copia = None
        for lm, _ in list(self.permisos.ignoradas):
            a, b = caja(lm)
            a, b = a - 0.15 * (b - a), b + 0.15 * (b - a)
            if any(np.all(a < q) and np.all(p < b) for p, q in tuyas):
                continue
            copia = frame.copy() if copia is None else copia
            (x0, y0), (x1, y1) = np.maximum(a, 0).astype(int), np.maximum(b, 0).astype(int)
            copia[y0:y1, x0:x1] = 110
        return frame if copia is None else copia

    def _analizar_cara(self, frame, chico, k, t):
        rostros = self.detectar_rostros(chico)
        self.actualizar_tracks(chico, rostros)
        if self.registro_pedido:
            nombre, self.registro_pedido = self.registro_pedido, None
            self.iniciar_registro(nombre, chico)
        if self.modo_registro and self.registro_track_id in self.tracks:
            self._procesar_registro(self.tracks[self.registro_track_id], chico)
        self.analizar_relaciones(chico.shape)
        self.permisos.ver(self.tracks, frame, k, t)
        cara = max(rostros, key=lambda r: r["area"], default=None)
        if self.permisos.activo and self.tracks:                # la mirada y lo que llevas puesto son tuyos, no del que está más cerca
            mia = self.tracks.get(self.permisos.cara_que_manda())
            cara = {"puntos_clave": mia.puntos_clave, "bbox": mia.bbox_rostro} if mia is not None and mia.frames_sin_rostro == 0 \
                and mia.puntos_clave is not None else None
        if self.ver_flechas:
            self.mirada.actualizar(frame, cara["puntos_clave"] * k if cara else None, t)
        self.cuerpo.cara(cara["puntos_clave"] * k if cara else None, t)
        self.ancho_cara = cara["bbox"][2] * k if cara else None
        self.cajas = [(*[int(v * k) for v in tr.bbox_rostro], *self.permisos.rotulo(i)) for i, tr in self.tracks.items()]

    # ---------------- dibujo de luz ----------------
    def _tono(self, fuerza=1.0, paleta=None):
        return tuple(float(c) * fuerza for c in PALETAS[paleta or self.paleta])

    def _fija(self, img, nombre, clave, caja, paleta, dibujar):
        """Dibujo de luz que se guarda sin su posición: moverlo no cuesta; solo se rehace si cambia su clave."""
        x0, y0, x1, y1 = [int(v) for v in caja]
        x0, y0, x1, y1 = x0 - 30, y0 - 30, x1 + 30, y1 + 30
        hecha = self._fijas.get(nombre)
        if hecha is None or hecha[0] != clave:
            L = np.zeros((min(y1 - y0, 3000), min(x1 - x0, 3000)), np.uint8)
            dibujar(L, x0, y0)
            hecha = self._fijas[nombre] = (clave, luz.capa(luz.energia(L), paleta))
        luz.sumar(img, hecha[1], x0, y0)

    def _dibujar_personas(self, img):
        for x, y, w, h, estado, nombre in self.cajas:
            c, l = self._tono(0.8, {permisos.PASA: "dorado", permisos.FUERA: "rojo"}.get(estado, "azul")), max(8, w // 7)
            if nombre:
                cv2.putText(img, modelos.clave(nombre).replace("_", " ").upper(), (x, y - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.42, c, 1, cv2.LINE_AA)
            for px, py, sx, sy in ((x, y, 1, 1), (x + w, y, -1, 1), (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
                cv2.line(img, (px, py), (px + sx * l, py), c, 1)
                cv2.line(img, (px, py), (px, py + sy * l), c, 1)

    def _dibujar_ignoradas(self, img):
        """Una cruz tenue: para que sepas que la vi y no le hago caso."""
        for lm, t in list(self.permisos.ignoradas):
            if self.t - t < 0.12:
                x, y = (np.array(lm, np.float32)[[0, 5, 17], :2].mean(axis=0) * [self.W, self.H]).astype(int)
                for s in (-1, 1):
                    cv2.line(img, (x - 9, y - 9 * s), (x + 9, y + 9 * s), self._tono(0.7, "rojo"), 2, cv2.LINE_AA)

    def _mira(self, img, f):
        c, r = tuple(int(v) for v in f.centro), int(f.escala * 1.5)
        for i in range(3):
            a = math.degrees(self.t * 1.8) + i * 120
            cv2.ellipse(img, c, (r, r), 0, a, a + 60, self._tono(1, "dorado"), 2, cv2.LINE_AA)

    def _nombres_de_piezas(self, img, f):
        """Figura abierta: cada pieza con su nombre, como en un plano."""
        for nombre, p in {p.nombre: p for p in reversed(f.piezas)}.items():
            x, y = f.en_pantalla(p)
            lado = 1 if x >= f.centro[0] else -1
            a, b = (int(x + lado * 8), int(y)), (int(x + lado * (26 + 0.5 * p.radio * f.escala)), int(y - 12))
            rotulo = modelos.clave(nombre).replace("_", " ").upper()
            ancho = cv2.getTextSize(rotulo, cv2.FONT_HERSHEY_SIMPLEX, 0.38, 1)[0][0]
            cv2.line(img, a, b, self._tono(0.8, f.paleta), 1, cv2.LINE_AA)
            cv2.putText(img, rotulo, (b[0] + 4 if lado > 0 else b[0] - ancho - 4, b[1] + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.38,
                        self._tono(1, f.paleta), 1, cv2.LINE_AA)

    def _medir(self, img):
        e = self.escena
        if e.medidas.activas:
            tomada = next(((m.asa[0][1], m.asa[0][2]) for m in self.gestos.manos if m.asa), None)
            f = tomada[0] if tomada else self._llamada()
            e.medidas.pintar(img, f, self._tono(1, f.paleta if f else None), PALETAS["dorado"], tomada)

    def _suelo(self, img):
        """La línea donde se apoyan las cosas (arriba, si la gravedad va al revés)."""
        fis = self.escena.fisica
        if not fis.activa or not fis.g:
            return
        y = int(fis.suelo)

        def dibujar(L, x0, y0):
            cv2.line(L, (30, y - y0), (30 + self.W, y - y0), 150, 1)
            for x in range(0, self.W, 40):
                cv2.line(L, (30 + x, y - y0), (30 + x, y - y0 + (9 if x % 200 == 0 else 5) * (1 if fis.g > 0 else -1)), 120, 1)
        self._fija(img, "suelo", (y, self.W, self.paleta), (0, y - 12, self.W, y + 12), self.paleta, dibujar)

    def _pensando(self, img):
        if self.disenando is None:
            return
        nombre, donde = self.disenando
        c, r = (int(donde[0]), int(donde[1])), int(0.09 * self.H)
        for i in range(4):
            a = math.degrees(self.t * (1.4 + 0.5 * i)) * (-1) ** i + i * 90
            cv2.ellipse(img, c, (r - 9 * i, r - 9 * i), 0, a, a + 110, self._tono(0.9 - 0.15 * i), 1, cv2.LINE_AA)
        rotulo = f"{nombre}" + "." * (1 + int(self.t * 2) % 3)
        cv2.putText(img, rotulo, (c[0] - r, c[1] + r + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, self._tono(), 1, cv2.LINE_AA)

    def _dibujar_trazos(self, img):
        e = self.escena
        piezas = [([p], []) for p in e.trazos]
        for g in e.piezas():
            dentro = set(g)
            piezas.append(([np.array([e.vertices[a], e.vertices[b]], np.float32) for a, b in e.aristas if a in dentro],
                           [e.vertices[i] for i in g]))
        for n, (lineas, puntos) in enumerate(piezas):
            todos = np.concatenate([np.asarray(p, np.float32) for p in lineas] + [np.asarray(v, np.float32)[None] for v in puntos])
            esquina = np.floor(todos.min(axis=0))

            def dibujar(L, x0, y0):
                for p in lineas:
                    p = np.round((p - [x0, y0]) * 8).astype(np.int32)
                    cv2.polylines(L, [p], False, 120, 4, cv2.LINE_AA, 3)
                    cv2.polylines(L, [p], False, 255, 1, cv2.LINE_AA, 3)
                for v in puntos:
                    cv2.circle(L, (int(v[0]) - x0, int(v[1]) - y0), 3, 255, -1, cv2.LINE_AA)
                    cv2.circle(L, (int(v[0]) - x0, int(v[1]) - y0), 8, 150, 1, cv2.LINE_AA)
            clave = (np.round(todos - todos.min(axis=0)).astype(np.int32).tobytes(), len(puntos), self.paleta)
            self._fija(img, ("dibujo", n), clave, (*esquina, *(esquina + np.ceil(np.ptp(todos, axis=0)) + 1)), self.paleta, dibujar)
        for n in [k for k in self._fijas if k[0] == "dibujo" and k[1] >= len(piezas)]:
            del self._fijas[n]
        for p in e.trazo_vivo.values():                         # el que estás haciendo: línea simple, sin esperar
            if len(p) > 1:
                p = np.round(np.asarray(p, np.float32) * 8).astype(np.int32)
                cv2.polylines(img, [p], False, self._tono(), 3, cv2.LINE_AA, 3)
                cv2.polylines(img, [p], False, (255, 255, 255), 1, cv2.LINE_AA, 3)

    def _dibujar_barra(self, img):
        b = self.escena.barra
        if b is None:
            return
        b.nacio = self.t if b.nacio is None else b.nacio
        x, ancho, n, porciento = int(b.x), 15, 24, round(b.nivel * 100)
        visibles = int(n * min(1.0, (self.t - b.nacio) / 0.5))
        paso = (b.abajo - b.arriba) / n

        def dibujar(L, x0, y0):
            cx, arriba, abajo = x - x0, b.arriba - y0, b.abajo - y0
            for i in range(visibles):                           # segmentos que se llenan de abajo hacia arriba
                y = abajo - (i + 0.5) * paso
                cv2.rectangle(L, (cx - ancho, int(y - paso * 0.34)), (cx + ancho, int(y + paso * 0.34)),
                              150 if (i + 0.5) / n <= b.nivel else 32, -1)
            for lado in (-1, 1):
                xs = cx + lado * (ancho + 8)
                cv2.line(L, (xs, int(arriba)), (xs, int(abajo)), 120, 1)
                for y in (arriba, abajo):
                    cv2.line(L, (xs, int(y)), (xs - lado * 7, int(y)), 200, 2)
            y = int(abajo - b.nivel * (abajo - arriba))
            cv2.line(L, (cx - ancho - 14, y), (cx + ancho + 14, y), 255, 2)
            cv2.putText(L, f"{porciento}%", (cx + ancho + 20, y + 6), cv2.FONT_HERSHEY_DUPLEX, 0.6, 235, 1, cv2.LINE_AA)
            cv2.putText(L, "VOLUMEN", (cx - 34, int(arriba) - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, 170, 1, cv2.LINE_AA)
        paleta = "dorado" if b.tomada else self.paleta
        self._fija(img, "barra", (b.arriba, b.abajo, porciento, visibles, paleta),
                   (x - 50, b.arriba - 20, x + 90, b.abajo), paleta, dibujar)

    def _rotulos(self, img):
        def texto(s, x, y, tam=0.45):
            cv2.putText(img, s, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX, tam, (255, 220, 150), 1, cv2.LINE_AA)
        m = self.mirada
        if self.ver_flechas and m.centro is not None and self.t - m.visto < 0.4 and not (self.modo_camara and m.lista):
            s = f"MIRADA: {m.nombre().upper()}" if m.lista else \
                f"MIRA A LA CAMARA {100 * len(m.muestras) // m.CALIBRAR}%"
            texto(s, m.centro[0] - m.d * 1.5, m.centro[1] - m.d * 0.95)
        if self.permisos.registro:
            texto(f"REGISTRANDO {len(self.permisos.registro[0].firmas)}", 20, self.H - 40, 0.6)
        if not self.modo_camara:
            texto(f"{len([f for f in self.escena.figuras_3d if f.muere is None])} HOLOGRAMAS   {self.fps_real:.0f} FPS", 18, self.H - 16)
        return img

    def _poner_volumen(self, nivel):
        entero = round(nivel * 100)
        if entero != self._nivel_puesto:
            self._nivel_puesto = entero
            self.volumen.set_volume(entero)

    # ---------------- órdenes ----------------
    def ordenar(self, o):
        """Ejecuta una orden de comandos.interpretar y devuelve la respuesta corta para el chat."""
        with self.candado:
            r = self._ordenar(o)
        if r and not self.gestos.activos and o["orden"] != "ayuda":
            r = _CON_MANOS.sub("", r) or r
        return r

    def _lugar(self):
        """Sobre tu palma abierta si la muestras; si no, el hueco más libre."""
        for m in self.gestos.manos:
            if m.abierta and self.gestos.separar is None:
                return np.array([m.palma[0], max(0.2 * self.H, m.palma[1] - 0.9 * m.tam)], np.float32)
        ocupados = [f.objetivo for f in [*self.escena.figuras_3d, *self.escena.paneles.lista] if f.muere is None]
        huecos = [np.array([x * self.W, y * self.H], np.float32) for y in (0.52, 0.3, 0.74) for x in (0.22, 0.78, 0.5, 0.36, 0.64)]
        return max(huecos, key=lambda h: min((float(np.linalg.norm(h - o)) for o in ocupados), default=1e4 if h is huecos[0] else 0))

    def _llamada(self, que=None):
        """La figura que nombraste; sin nombre, la que tienes agarrada o la última."""
        vivas = [f for f in self.escena.figuras_3d if f.muere is None]
        if que:
            c = modelos.clave(que)
            vivas = [f for f in vivas if modelos.clave(f.nombre) == c] or \
                    [f for f in vivas if f"_{c}_" in f"_{modelos.clave(f.nombre)}_" or f"_{modelos.clave(f.nombre)}_" in f"_{c}_"]
        return ([f for f in vivas if f.anclada] or vivas or [None])[-1]

    @staticmethod
    def _texto_medidas(f):
        (a, b, c), volumen = medidas.medir(f)
        return f"{f.nombre.capitalize()}: {a / 10:.1f} de ancho × {b / 10:.1f} de alto × {c / 10:.1f} de fondo (cm), {volumen:.1f} cm³."

    def _inventar(self, que, nombre, color=None, vieja=None):
        """En otro hilo: el modelo tarda unos segundos y el video no debe frenarse."""
        donde = vieja.objetivo.copy() if vieja else self._lugar()
        self.disenando = ("CAMBIANDO " if vieja else "ARMANDO ") + modelos.clave(nombre).replace("_", " ").upper(), donde
        base = [dict(p) for p in vieja.plan] if vieja else None

        def trabajar():
            try:
                plan, piezas = disenador.disenar(self.consultar, que if base else cuerpo.para_dibujar(que), base)
                with self.candado:
                    if self._parar.is_set():
                        return
                    viva = vieja is not None and any(f is vieja for f in self.escena.figuras_3d) and vieja.muere is None
                    f = modelos.Modelo(nombre, piezas, vieja.objetivo if viva else donde,
                                       vieja.escala_objetivo if vieja else 0.15 * self.H, color or (vieja.paleta if vieja else "azul"), plan)
                    if vieja is not None:
                        f.R, f.giro, f.abierto = vieja.R.copy(), vieja.giro, vieja.abierto
                        f.abierto_objetivo = vieja.abierto_objetivo
                        if viva:
                            vieja.anclada = False
                            vieja.despedir(self.t)
                    self.escena.poner(f)
                    self._heredar(f, vieja if viva else None)
                partes = ", ".join(dict.fromkeys(p["nombre"].rstrip("'") for p in plan))
                self.al_avisar(f"🔷 {'Listo el cambio' if vieja else 'Listo'}: **{nombre}**, con {partes}.")
            except Exception as e:
                logger.exception(f"Hologramas: no pude diseñar «{que}»: {e}")
                self.al_avisar(f"🔷 No me salió «{nombre}»: {e}")
            finally:
                self.disenando = None
        threading.Thread(target=trabajar, daemon=True, name="HoloDiseño").start()

    def _esculpir(self, que, nombre, color=None, vieja=None, nuevo=False):
        """Modo exacto: Qwen describe, sale de la tarjeta, entra el modelo 3D, se cierra y vuelve Qwen."""
        donde, rotulo = vieja.objetivo.copy() if vieja else self._lugar(), modelos.clave(nombre).replace("_", " ").upper()

        def etapa(s):
            self.disenando = f"{s} {rotulo}", donde
        etapa("DESCRIBIENDO")

        def trabajar():
            hecha = error = None
            guardada = False
            try:
                with escultor.Motor() as motor:                     # se va encendiendo mientras Qwen describe
                    pedido = escultor.describir(self.consultar, cuerpo.para_dibujar(que, exacto=True))
                    silueta, mas = cuerpo.plantilla_de(que)
                    if silueta:
                        pedido.update(en=pedido["en"] + mas, plantilla=silueta)
                    if nuevo:                                       # otra tirada: con la misma semilla saldría la misma figura
                        pedido.update(semilla=random.randrange(1, 10 ** 6), semilla3d=random.randrange(1, 10 ** 6))
                    logger.info(f"Escultor: «{que}» → {pedido}")
                    etapa("CAMBIANDO DE MODELO:")
                    with self.prestar_gpu():
                        try:
                            if self._parar.is_set():
                                return
                            piezas = motor.generar(pedido, etapa, self._parar)
                            guardada = self._guardar_exacta(que, nombre, piezas, color, pedido.get("mango"))
                            with self.candado:
                                if self._parar.is_set():
                                    return
                                viva = vieja is not None and any(f is vieja for f in self.escena.figuras_3d) and vieja.muere is None
                                f = modelos.Modelo(nombre, piezas, vieja.objetivo if viva else donde,
                                                   vieja.escala_objetivo if viva else 0.17 * self.H, color or (vieja.paleta if viva else "azul"))
                                f.exacto, f.pedido, f.clase_mango = True, que, pedido.get("mango")
                                if viva:
                                    vieja.anclada = False
                                    vieja.despedir(self.t)
                                self.escena.poner(f)
                                self._heredar(f, vieja if viva else None)
                                hecha = f
                        except Exception as e:
                            error = e
                            logger.exception(f"Escultor: «{que}»: {e}")
                        etapa("REGRESA QWEN:")
            except Exception as e:
                error = error or e
                logger.exception(f"Escultor: «{que}»: {e}")
            finally:
                self.disenando = None
                if hecha is not None:
                    self.al_avisar(f"🔷 Listo: **{nombre}** exacto, en {len(hecha.piezas)} {'piezas' if len(hecha.piezas) > 1 else 'pieza'}. Ya cerré el modelo 3D"
                                   + (", pero Qwen no volvió a cargar solo; entra cuando me hables." if error else " y volvió Qwen.")
                                   + (" Quedó guardada: la próxima vez sale al instante." if guardada else " Ojo: no pude guardarla en tus archivos."))
                elif error is not None:
                    self.al_avisar(f"🔷 No me salió «{nombre}» en modo exacto: {error}. Ya cerré ese modelo; sigo con Qwen.")
        threading.Thread(target=trabajar, daemon=True, name="HoloEscultor").start()

    def _guardar_exacta(self, que, nombre, piezas, color, clase_mango=None):
        """La figura recién hecha va a tus archivos, ligada a lo que pediste. → si se pudo"""
        try:
            f = modelos.Modelo(nombre, piezas, (0, 0), 0.17 * self.H, color or "azul")
            f.exacto, f.pedido, f.clase_mango = True, que, clase_mango
            modelos.guardar(f, re.sub(r"(?i)^(?:un|una|unos|unas|el|la|los|las|mi|mis) ", "", que), modelos.ruta_exacta(que))
            return True
        except OSError as e:
            logger.warning(f"Escultor: no pude guardar «{que}»: {e}")
            return False

    def _exacta_guardada(self, que, color, vieja):
        """La figura exacta de ese pedido si ya se armó antes, puesta en escena; o None."""
        ruta = modelos.ruta_exacta(que)
        if not ruta.is_file():
            return None
        try:
            f = modelos.cargar(ruta, vieja.objetivo.copy() if vieja else self._lugar())
        except (OSError, ValueError, KeyError, TypeError, zlib.error) as e:
            logger.warning(f"Escultor: {ruta.name} no se pudo leer, la armo de nuevo: {e}")
            return None
        f.nombre = vieja.nombre if vieja else nombre_corto(que)
        if color or vieja:
            f.paleta = color or vieja.paleta
        if vieja:
            f.escala_objetivo = vieja.escala_objetivo
            vieja.anclada = False
            vieja.despedir(self.t)
        self.escena.poner(f)
        self._heredar(f, vieja)
        return f

    # ---------------- lo que llevas puesto ----------------
    def _heredar(self, f, vieja):
        """Lo recién armado se pone donde lo pediste, o donde estaba la figura que reemplaza."""
        donde, self.por_anclar = self.por_anclar, None
        if donde is None and vieja is not None and vieja.ancla is not None:
            donde = {"parte": vieja.ancla.parte, "lado": 0, "varias": True}
        if donde is not None:
            self._poner_en(f, donde)

    def _buscar_figura(self, que):
        """Como _llamada, pero «guante» y «guantes» son lo mismo."""
        sin = lambda n: "_".join(re.sub(r"(?<=[^s])e?s$", "", w) for w in modelos.clave(n).split("_"))
        c = sin(que)
        vivas = [f for f in self.escena.figuras_3d if f.muere is None and (f.ancla is None or f.ancla.lider is None)]
        return next((f for f in reversed(vivas) if f"_{c}_" in f"_{sin(f.nombre)}_" or f"_{sin(f.nombre)}_" in f"_{c}_"), None)

    def _poner_en(self, f, o):
        """Ancla la figura a su parte → respuesta para el chat."""
        ficha = cuerpo.ficha_de(f.nombre, getattr(f, "pedido", None))
        parte = o["parte"] or (ficha.parte if ficha else "mano" if cuerpo.mango(f) else None)
        nombre = f"**{f.nombre}**"
        if parte is None:
            return f"🔷 ¿Dónde va {nombre}? Dime «ánclalo a mi cabeza», «a mi mano» o «a mi pecho»."
        for m in self.gestos.manos:
            if cuerpo.agarra(self.gestos, m, f):
                self.gestos._soltar(m)
                m.espera = True
        for g in [g for g in self.escena.figuras_3d if g.ancla is not None and g.ancla.lider is f]:
            g.ancla = None
            g.despedir(self.t)
        plural = bool(re.match(r"\w+s(?:_|$)", modelos.clave(f.nombre)))
        par = bool(ficha and ficha.par and parte == "mano" and not o["lado"] and (o["varias"] or plural))
        otra = cuerpo.anclar(f, parte, self.cuerpo, o["lado"], par)
        if otra is not None:                                    # la gemela va antes en la lista: «el último» sigue siendo la original
            i = next(i for i, g in enumerate(self.escena.figuras_3d) if g is f)
            self.escena.figuras_3d.insert(i, otra)
        lugar = {"cabeza": "a tu cabeza", "pecho": "a tu pecho", "mano": "a tus manos" if par else
                 "a tu mano" + {1: " izquierda", -1: " derecha", 0: ""}[o["lado"]]}[parte]
        ve = self.cuerpo.buscar(f.ancla, self.gestos)
        visto = ve is not None and self.t - ve.t < 1.0
        falta = "" if visto or (par and any(self.t - m.visto < 1 for m in self.gestos.manos)) else \
            " En cuanto te vea " + ("la mano" if parte == "mano" else "la cara") + " se acomoda."
        ajuste = "" if parte == "mano" else " Con el puño lo acomodas; para quitártelo, jálalo lejos o di «suéltalo»."
        return f"🔷 Listo, {nombre} va {lugar}.{falta}{ajuste}"

    def _anclar(self, o):
        """None si no hablaba de una figura."""
        que, f = o["que"], None
        if que:
            f = self._buscar_figura(que)
            if f is None and self.disenando and modelos.clave(que) in modelos.clave(self.disenando[0]):
                self.por_anclar = o
                return "🔷 Va, en cuanto esté te lo pongo."
            if f is None:
                ruta = modelos.buscar(que)
                if ruta is None:
                    return None
                f = self.escena.poner(modelos.cargar(ruta, self._lugar()))
        else:
            sueltas = [g for g in self.escena.figuras_3d if g.muere is None and g.ancla is None]
            f = next((g for g in sueltas if g.anclada), None)
            if f is None and self.disenando:                    # «hazme un casco»… «ánclalo a mi cabeza»
                self.por_anclar = o
                return "🔷 Va, en cuanto esté te lo pongo."
            if f is None and sueltas:                           # la última; si dijiste la parte, mejor la que va ahí
                va = lambda g: getattr(cuerpo.ficha_de(g.nombre, getattr(g, "pedido", None)), "parte", None)
                f = next((g for g in reversed(sueltas) if o["parte"] and va(g) == o["parte"]), sueltas[-1])
            f = f or (self._llamada() if o["parte"] else None)
            if f is None:
                return "🔷 No hay ningún holograma suelto que ponerte."
            f = f.ancla.lider if f.ancla is not None and f.ancla.lider is not None else f
        return self._poner_en(f, o)

    def _mover(self, o):
        """Con la voz, para cuando tienes las manos ocupadas. La imagen es un espejo: tu derecha es la derecha."""
        f = self._buscar_figura(o["que"]) if o["que"] else self._llamada()
        if f is None:
            return None                                         # «más abajo» también se dice de otras cosas
        if f.ancla is None:
            if o["hacia"] is None:
                f.objetivo = np.array([0.5 * self.W, 0.52 * self.H], np.float32)
            else:
                paso = np.array(o["hacia"]) * [0.14 * self.W, 0.16 * self.H] * o["cuanto"]
                f.objetivo = np.clip(f.objetivo + paso, [0.08 * self.W, 0.1 * self.H], [0.92 * self.W, 0.9 * self.H]).astype(np.float32)
            f.guiada = self.t + 1.0
            return "🔷 Listo."
        if o["hacia"] is None or f.ancla.parte == "mano":
            return "🔷 Esa la llevas puesta y te sigue. Para dejarla en otro lado di «suéltala»."
        p, mm = self.cuerpo.buscar(f.ancla, self.gestos), np.array([*o["hacia"], 0], np.float32) * 22 * o["cuanto"]
        f.ancla.mm = f.ancla.mm + (p.R.T @ mm if p is not None else mm)
        return "🔷 Listo, acomodado."

    def _elegidas(self, que, todas=False):
        vivas = [f for f in self.escena.figuras_3d if f.muere is None]
        if que:
            vivas = [f for f in vivas if f.nombre == que]
        agarradas = [f for f in vivas if f.anclada]
        return vivas if todas else (agarradas or vivas)[-1:]

    def _ordenar(self, o):
        e, orden = self.escena, o["orden"]
        nada = "🔷 No hay ningún holograma así ahorita."
        if orden == "anclar":
            return self._anclar(o)
        if orden == "mover":
            return self._mover(o)
        if orden == "gestos":
            self.gestos.activar(o["ver"])
            return "🖐️ Gestos activados: tus manos ya mandan." if o["ver"] else "🖐️ Gestos apagados. Puedes usar las manos tranquilo; yo te hago caso por voz."
        if orden == "desanclar":
            puestas = [f for f in e.figuras_3d if f.muere is None and f.ancla is not None and f.ancla.lider is None]
            if o["que"]:
                f = self._buscar_figura(o["que"])
                puestas = [f] if f is not None and f.ancla is not None else []
            if not puestas:
                return None if o["que"] else "🔷 No llevas nada puesto."
            for f in puestas if o["que"] is None else puestas[-1:]:
                cuerpo.soltar(f, self.t)
                f.sin_piso = e.fisica.activa
            return "🔷 Listo, " + ("suelto." if len(puestas) == 1 else "todo suelto.")
        if orden in ("inventar", "cambiar"):
            f = self._llamada() if orden == "cambiar" else None
            if orden == "cambiar" and getattr(f, "exacto", False) and re.match(r"(?:agregale|anadele|ponle|hazle|cambiale|modificale|alargale|acortale)_", modelos.clave(o["que"])):
                return "🔷 Esa salió del modelo exacto y no se cambia por partes. Pídemela otra vez con lo que quieras, como «arma un gato con alas de manera exacta»."
            if orden == "cambiar" and (f is None or not getattr(f, "plan", None)):
                return None                                     # no hablaba de una figura: que siga su camino
            if orden == "cambiar" and modelos.clave(o["que"]).startswith("quitale_"):
                quitada = self._ordenar({"orden": "quitar_pieza", "que": re.sub(r"^\S+ (?:el|la|los|las) ", "", o["que"])})
                if quitada:
                    return quitada
            if o.get("exacto"):
                vieja = self._llamada() if o["que"] is None else None
                que = o["que"] or getattr(vieja, "pedido", None) or getattr(vieja, "nombre", None)
                self.por_anclar = o.get("anclar") if not self.disenando else self.por_anclar
                # «hazlo exacto» sobre una que ya es exacta es que no te gustó
                o = {**o, "nuevo": o.get("nuevo") or getattr(vieja, "exacto", False)}
                if que and not o["nuevo"]:
                    f = self._exacta_guardada(que, o.get("color"), vieja)
                    if f:
                        return f"🔷 Aquí está **{f.nombre}** exacto; ya lo tenía guardado. Si quieres uno distinto: «rehazlo de manera exacta»."
            if self.disenando:
                return "🔷 Espera, todavía estoy armando la anterior."
            if o.get("exacto") and self.jugando:
                self.por_anclar = None
                return "🎮 Una figura exacta ocupa toda la tarjeta varios minutos y te trabaría el juego. Pídemela al salir del modo juego y ya queda guardada."
            if self.consultar is None:
                return "🔷 Para inventar figuras necesito a Ollama prendido."
            if o.get("exacto"):
                falta = escultor.falta()
                if falta:
                    return f"🔷 No puedo en modo exacto: {falta}. Pídemelo sin «exacto» y lo armo con Qwen."
                f = self._llamada() if o["que"] is None else None
                if o["que"] is None and f is None:
                    return nada
                que = o["que"] or getattr(f, "pedido", None) or f.nombre
                nombre = f.nombre if f else nombre_corto(que)
                self._esculpir(que, nombre, o.get("color"), f, o["nuevo"])
                return (f"🔄 Va **{nombre}** en modo exacto. Cambio de modelo: saco a Qwen de la tarjeta de video y entra el de generación 3D. "
                        "Tarda unos minutos. Mientras, puedes platicarme: contesto más lento, sin tarjeta; código, imágenes y encargos esperan su turno.")
            nombre = f.nombre if f else nombre_corto(o["que"])
            self.por_anclar = o.get("anclar")
            self._inventar(o["que"], nombre, o.get("color"), f)
            return f"🔷 Va, estoy pensando {'cómo cambiarle eso a' if f else 'cómo armar'} **{nombre}**. Tarda como medio minuto."
        if orden == "quitar_pieza":
            f, que = self._llamada(), modelos.clave(o["que"])
            iguales = lambda n: modelos.clave(n) == que or modelos.clave(n) + "s" == que or modelos.clave(n) + "es" == que
            for f in ([f] if f else []) + [g for g in reversed(e.figuras_3d) if g is not f and g.muere is None]:
                fuera = [p for p in getattr(f, "piezas", ()) if iguales(p.nombre)]
                if fuera and len(fuera) < len(f.piezas):
                    f.quitar(fuera)
                    return f"🔷 Le quité {o['que']} a {f.nombre}."
            f = self._llamada(o["que"])
            if f is None:
                return None
            f.anclada = False
            f.despedir(self.t)
            return "🔷 Listo, borrado."
        if orden == "abrir_piezas":
            f = self._llamada(o.get("que"))
            if f is None:
                return None if o.get("que") else nada
            if len(getattr(f, "piezas", ())) < 2:
                return f"🔷 {f.nombre.capitalize()} es de una sola pieza. Pídeme que invente algo, como «hazme una nave»."
            f.abierto_objetivo = 1.0 if o["abrir"] else 0.0
            return "🔷 " + ("Desarmada. Con un puño mueves cada pieza." if o["abrir"] else "Armada otra vez.")
        if orden == "guardar":
            f = self._llamada()
            if f is None:
                return "🔷 No hay ningún holograma que guardar."
            nombre = o["nombre"] or f.nombre
            cuerpo.doblar(f, 0)                                 # el guante se guarda abierto, aunque tengas el puño cerrado
            _, habia = modelos.guardar(f, nombre)
            f.nombre = nombre
            return f"💾 Guardado como **{nombre}**{' (reemplacé la versión anterior)' if habia else ''}. Para verlo: «trae mi {nombre}»."
        if orden == "guardados":
            nombres = list(modelos.guardados())
            return "💾 Tienes guardados: " + ", ".join(nombres) + "." if nombres else "💾 Todavía no guardas ningún holograma."
        if orden == "traer":
            ruta = modelos.buscar(o["nombre"])
            if ruta is None:
                return None
            f = e.poner(modelos.cargar(ruta, self._lugar()))
            return self._poner_en(f, o["anclar"]) if o.get("anclar") else f"🔷 Aquí está **{f.nombre}**."
        if orden == "panel":
            tipos = [o["que"]] if o["que"] else list(TIPOS)
            if not o["ver"]:
                hubo = e.paneles.cerrar(o["que"], self.t)
                return ("🔷 Panel cerrado." if o["que"] else "🔷 Paneles cerrados.") if hubo else "🔷 No está abierto."
            nuevos = [e.paneles.abrir(q, self.W, self.H) for q in tipos]
            return "🔷 Ahí está. Muévelo con el puño; los botones se tocan dejando el índice quieto." if any(nuevos) else "🔷 Ya está abierto."
        if orden == "fisica":
            if o["mundo"] is None:
                e.fisica.quitar(e.figuras_3d)
                return "🔷 Sin física: las cosas se quedan donde las dejes."
            for f in e.figuras_3d:
                f.vel = None if o["mundo"] == "cero" and f.vel is not None and not np.any(f.vel) else f.vel
            e.fisica.poner(o["mundo"])
            return {"tierra": "🌍 Gravedad normal.", "luna": "🌙 Gravedad de la Luna.", "marte": "🔴 Gravedad de Marte.",
                    "jupiter": "🟠 Gravedad de Júpiter, agárrate.", "cero": "🚀 Gravedad cero.", "reves": "🙃 Gravedad al revés."}[o["mundo"]] + \
                " Lánzalas o empújalas con la palma."
        if orden == "medidas":
            e.medidas.activas, e.medidas.asas = o["ver"], []
            if not o["ver"]:
                return "📐 Medidas fuera."
            f = self._llamada()
            if f is None:
                return "📐 Medidas listas: crea una figura y se las pongo."
            abierta = " Ármala primero para verlas." if getattr(f, "abierto_objetivo", 0) else ""
            return f"📐 {self._texto_medidas(f)} Pellizca la punta de una medida y jala para estirarla.{abierta}"
        if orden in ("tamano", "estirar"):
            f = self._llamada()
            if f is None:
                return nada
            if orden == "tamano":
                medidas.fijar_largo(f, o["mm"], medidas.EJES.get(o["eje"]))
            else:
                medidas.estirar(f, medidas.EJES[o["eje"]], o["factor"])
            return f"📐 {self._texto_medidas(f)}"
        if orden == "exportar":
            f = self._llamada(o.get("que"))
            if f is None and o.get("que") and modelos.buscar(o["que"]):
                f = modelos.cargar(modelos.buscar(o["que"]), (0, 0))
            if f is None:
                return nada
            cuerpo.doblar(f, 0)
            ruta, lados, delgada = modelos.exportar_stl(f, f.nombre, o.get("mm") or modelos.largo_mm(f) or 100.0)
            aviso = f" Ojo: la parte más delgada mide {delgada:.1f} mm; hazla más grande si vas a imprimirla." if delgada < 1.2 else ""
            return f"🖨️ Listo, {lados[0]:.0f} × {lados[1]:.0f} × {lados[2]:.0f} mm: `{ruta}`.{aviso}"
        if orden == "crear":
            if o.get("color"):
                self.paleta = o["color"]
            n = min(6, max(1, o["cuantas"]))
            for _ in range(n):
                f = e.agregar_figura(o["figura"], self._lugar(), o.get("escala") or 0.13 * self.H, o.get("color") or "azul")
            if o.get("anclar"):
                return self._poner_en(f, o["anclar"])
            nombre = NOMBRES.get(o["figura"], o["figura"])
            return f"🔷 Ahí {'va' if n == 1 else 'van'} {n if n > 1 else 'una' if o['figura'] in FEMENINAS else 'un'} " \
                   f"{nombre if n == 1 else ('prismas' + nombre[6:] + 'es' if nombre.startswith('prisma ') else nombre + 's')}."
        if orden == "evetrismo":
            if any(f.nombre == evetrismo.NOMBRE and f.muere is None for f in e.figuras_3d):
                return "🟣 El Evetrismo ya está aquí."
            centro = np.array([0.56 * self.W, 0.6 * self.H], np.float32)
            e.poner(evetrismo.Evetrismo(centro, 0.17 * self.H))
            return "🟣 Evetrismo."
        if orden == "quitar":
            que = o["que"]
            if que == "barra":
                e.barra = None
                return "🔷 Quité la barra."
            if que in ("dibujos", "todo"):
                e.borrar_dibujos()
            if que == "todo":
                e.barra = None
                e.paneles.cerrar(None, self.t)
            if que != "dibujos":
                lista = self._elegidas(None if que in ("todo", "ultimo") else que, que == "todo" or o.get("todas"))
                if not lista and que != "todo":
                    return nada
                for f in lista:
                    f.anclada = False
                    f.despedir(self.t)
            return "🔷 Listo, borrado."
        if orden in ("escala", "color", "giro"):
            lista = self._elegidas(o.get("que"), o.get("todas") or orden == "giro")
            if orden == "color":
                self.paleta = o["color"]
            if not lista:
                return nada
            for f in lista:
                if orden == "escala":
                    if f.ancla is not None:
                        (f.ancla.lider or f).ancla.k *= o["factor"]
                    f.escala_objetivo = float(np.clip(f.escala_objetivo * o["factor"], 30, 0.42 * self.H))
                    if f.mm:
                        f.mm *= o["factor"]
                elif orden == "color":
                    f.paleta = o["color"]
                else:
                    f.giro = o["vel"]
            return "🔷 Listo."
        if orden == "dibujo3d":
            f = e.dibujo_a_3d(o.get("color") or self.paleta)
            return "🔷 Tu dibujo ya es 3D." if f else "🔷 Primero dibuja algo: junta pulgar e índice y arrastra."
        if orden == "juntar":
            vivas = [f for f in self._elegidas(None, True) if f.ancla is None]
            for i, f in enumerate(vivas):
                f.guiada = self.t + 1.0
                f.objetivo = np.array([self.W * (0.5 + 0.17 * (i - (len(vivas) - 1) / 2) if len(vivas) < 6
                                                 else (i + 0.5) / len(vivas)), 0.52 * self.H], np.float32)
            return "🔷 Juntos al centro." if vivas else nada
        if orden == "calibrar":
            self.mirada.recalibrar()
            return "👁️ Mira a la cámara un segundo."
        if orden == "flechas":
            self.ver_flechas = o["ver"]
            return "👁️ Flechas " + ("activadas." if o["ver"] else "fuera.")
        if orden in permisos.ORDENES:
            r = self.permisos.ordenar(o, self.t)
            if orden == "registrar" and self.permisos.registro:
                self.registro_pedido = self.permisos.registro[0].nombre     # tu registro de VnAct también se hace, como siempre
            return r
        return AYUDA


__all__ = ["SistemaHologramas", "interpretar", "AYUDA"]
