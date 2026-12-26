"""
Paneles flotantes: hora, sistema, música y la última respuesta de Éter. Se dibujan con la misma luz que las
figuras, se agarran con el puño y sus botones se tocan dejando el índice encima.

Los datos se juntan en un hilo aparte, que solo existe mientras haya un panel que los use.
"""

import base64
import json
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from utils.logger import logger
from . import luz

TIPOS = ("reloj", "sistema", "musica", "respuesta")
TITULOS = {"reloj": "HORA", "sistema": "SISTEMA", "musica": "MÚSICA", "respuesta": "ÉTER"}
MEDIDAS = {"reloj": (230, 118), "sistema": (250, 150), "musica": (330, 152), "respuesta": (380, 270)}
SITIOS = {"reloj": (0.12, 0.13), "sistema": (0.87, 0.15), "musica": (0.16, 0.83), "respuesta": (0.83, 0.62)}     # del centro
ESPERA_BOTON = 0.4          # segundos con el índice encima
TECLAS = {"pausa": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
_fuentes = {}


def fuente(tam):
    if tam not in _fuentes:
        for ruta in (Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / n for n in ("bahnschrift.ttf", "segoeui.ttf")):
            if ruta.exists():
                _fuentes[tam] = ImageFont.truetype(str(ruta), tam)
                break
        else:
            _fuentes[tam] = ImageFont.load_default(tam)
    return _fuentes[tam]


def renglones(texto, tam, ancho):
    """Parte el texto para que quepa, también si trae una palabra larguísima."""
    f, salida = fuente(tam), []
    for parrafo in texto.splitlines():
        linea = ""
        for palabra in parrafo.split():
            while f.getlength(palabra) > ancho:
                corte = next(i for i in range(len(palabra), 0, -1) if i == 1 or f.getlength(palabra[:i]) <= ancho)
                if linea:
                    salida.append(linea)
                    linea = ""
                salida.append(palabra[:corte])
                palabra = palabra[corte:]
            if linea and f.getlength(f"{linea} {palabra}") > ancho:
                salida.append(linea)
                linea = palabra
            else:
                linea = f"{linea} {palabra}".strip()
        if linea:
            salida.append(linea)
    return salida


def recortar(texto, tam, ancho):
    r = renglones(texto, tam, ancho - 14)
    return "" if not r else r[0] + ("…" if len(r) > 1 else "")


# ============================================================
# QUÉ SUENA
# ============================================================
# Ojo: para PowerShell $p y $P son la misma variable.
# Lo mismo que sale en el panel de volumen de Windows, venga de Opera, Spotify o lo que sea.
_QUE_SUENA = r'''
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$como=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Esperar($op,$tipo){$x=$como.MakeGenericMethod($tipo).Invoke($null,@($op));[void]$x.Wait(2000);$x.Result}
$TipoGestor=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$TipoDatos=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$g=Esperar ($TipoGestor::RequestAsync()) $TipoGestor
while(Get-Process -Id PADRE){
  $d=@{titulo='';artista='';suena=$false}
  $s=$g.GetCurrentSession()
  if($s){$datos=Esperar ($s.TryGetMediaPropertiesAsync()) $TipoDatos; $d.titulo="$($datos.Title)"; $d.artista="$($datos.Artist)"; $d.suena=("$($s.GetPlaybackInfo().PlaybackStatus)" -eq 'Playing')}
  [Console]::Out.WriteLine(($d|ConvertTo-Json -Compress)); [Console]::Out.Flush()
  Start-Sleep -Milliseconds 1200
}
'''


class QueSuena:
    """Le pregunta a Windows qué se está reproduciendo. No lee la pantalla ni la página."""

    def __init__(self):
        self.dato = {"titulo": "", "artista": "", "suena": False}
        self.proceso = None

    def iniciar(self):
        if self.proceso is not None and self.proceso.poll() is None:
            return
        guion = base64.b64encode(_QUE_SUENA.replace("PADRE", str(os.getpid())).encode("utf-16-le")).decode()
        self.proceso = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", guion], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self._leer, args=(self.proceso,), daemon=True, name="HoloQueSuena").start()

    def _leer(self, proceso):
        for linea in proceso.stdout:
            try:
                d = json.loads(linea.decode("utf-8", "replace"))
                self.dato = {"titulo": str(d.get("titulo") or ""), "artista": str(d.get("artista") or ""), "suena": bool(d.get("suena"))}
            except (ValueError, AttributeError):
                continue

    def detener(self):
        if self.proceso is not None and self.proceso.poll() is None:
            self.proceso.terminate()
        self.proceso = None


def tecla_multimedia(accion):
    import ctypes
    ctypes.windll.user32.keybd_event(TECLAS[accion], 0, 0, 0)
    ctypes.windll.user32.keybd_event(TECLAS[accion], 0, 2, 0)


# ============================================================
# PANELES
# ============================================================
class Panel:
    def __init__(self, tipo, centro):
        self.tipo = tipo
        self.ancho, self.alto = MEDIDAS[tipo]
        self.centro = np.array(centro, np.float32)
        self.objetivo = self.centro.copy()
        self.anclado, self.vuelo, self.muere, self.nacio = False, None, None, None
        self.pagina = 0
        self.botones = {}           # acción → (x, y, radio) dentro del panel
        self.tocando = None         # (acción, desde cuándo, si ya se disparó, última vez)
        self._capa = None           # (clave, luz)

    def contiene(self, p, margen=0):
        return bool((np.abs(p - self.centro) < np.array([self.ancho, self.alto]) / 2 + margen).all())

    def boton_en(self, p):
        q = p - self.centro + np.array([self.ancho, self.alto]) / 2
        for accion, (x, y, r) in self.botones.items():
            if np.hypot(q[0] - x, q[1] - y) < r * 1.35:
                return accion
        return None


class Paneles:
    def __init__(self, tecla=tecla_multimedia):
        self.lista = []
        self.tecla = tecla
        self.respuesta = ""
        self.que_suena = QueSuena()
        self.sistema = {"cpu": 0.0, "ram": 0.0, "bateria": None, "cargando": False}
        self._hilo = None
        self._cerrado = False

    def vivo(self, tipo):
        return next((p for p in self.lista if p.tipo == tipo and p.muere is None), None)

    def abrir(self, tipo, W, H):
        if self.vivo(tipo):
            return False
        ancho, alto = MEDIDAS[tipo]
        x, y = SITIOS[tipo]
        centro = (float(np.clip(x * W, ancho / 2 + 10, W - ancho / 2 - 10)), float(np.clip(y * H, alto / 2 + 10, H - alto / 2 - 30)))
        self.lista.append(Panel(tipo, centro))
        if tipo == "musica":
            self.que_suena.iniciar()
        if self._hilo is None or not self._hilo.is_alive():
            self._hilo = threading.Thread(target=self._juntar, daemon=True, name="HoloDatos")
            self._hilo.start()
        return True

    def cerrar(self, tipo, t):
        """tipo None: todos."""
        fuera = [p for p in self.lista if p.muere is None and tipo in (None, p.tipo)]
        for p in fuera:
            p.muere = t
        return bool(fuera)

    def terminar(self):
        self._cerrado = True
        self.que_suena.detener()

    def _juntar(self):
        import psutil
        psutil.cpu_percent()
        while not self._cerrado and any(p.muere is None for p in self.lista):
            time.sleep(1.0)
            if self.vivo("sistema"):
                try:
                    b = psutil.sensors_battery()
                    self.sistema = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent,
                                    "bateria": b.percent if b else None, "cargando": bool(b and b.power_plugged)}
                except Exception as e:
                    logger.warning(f"Hologramas: no pude leer el sistema: {e}")
            if not self.vivo("musica"):
                self.que_suena.detener()
        self.que_suena.detener()

    def decir(self, texto):
        self.respuesta = texto.strip()
        for p in self.lista:
            if p.tipo == "respuesta":
                p.pagina = 0

    # --- tocar ---
    def tocar(self, punto, t):
        """El índice está en `punto`. True si está sobre un panel (para que no dibuje ni mueva nada más)."""
        for p in reversed(self.lista):
            if p.muere is not None:
                continue
            accion = p.boton_en(punto)
            if accion:
                previa = p.tocando
                if previa is None or previa[0] != accion or t - previa[3] > 0.35:
                    p.tocando = (accion, t, False, t)
                else:
                    disparada = previa[2]
                    if not disparada and t - previa[1] >= ESPERA_BOTON:
                        disparada = True
                        self._accion(p, accion, t)
                    p.tocando = (accion, previa[1], disparada, t)
                return True
            if p.contiene(punto):
                return True
        return False

    def _accion(self, p, accion, t):
        if accion == "cerrar":
            p.muere = t
        elif accion in TECLAS:
            self.tecla(accion)
        elif accion in ("baja", "sube"):
            p.pagina = max(0, p.pagina + (1 if accion == "baja" else -1))

    # --- dibujar ---
    def pintar(self, img, t, dt, paleta):
        H, W = img.shape[:2]
        for p in self.lista:
            p.nacio = t if p.nacio is None else p.nacio
            if p.vuelo is not None:
                p.centro = p.objetivo = p.centro + p.vuelo * dt
            else:
                medio = np.array([p.ancho, p.alto], np.float32) / 2
                p.objetivo = np.clip(p.objetivo, medio * 0.5, np.array([W, H]) - medio * 0.5).astype(np.float32)
                p.centro = p.centro + (p.objetivo - p.centro) * (1 - np.exp(-dt * 12))
            if p.tocando and t - p.tocando[3] > 0.35:
                p.tocando = None
        self.lista = [p for p in self.lista if p.muere is None or t - p.muere < 0.3]
        for p in self.lista:
            datos = self._datos(p)
            color = "dorado" if p.anclado else paleta
            clave = (datos, color, p.pagina)
            if p._capa is None or p._capa[0] != clave:
                p._capa = clave, luz.capa(self._dibujar(p, datos), color)
            color_, sombra = p._capa[1]
            x0, y0 = int(p.centro[0] - p.ancho / 2) - 14, int(p.centro[1] - p.alto / 2) - 14
            abre = min(1.0, (t - p.nacio) / 0.25) * (1 - min(1.0, (t - p.muere) / 0.3) if p.muere is not None else 1.0)
            if abre < 1:                                        # se despliega desde su línea de en medio
                h, alto = max(1, int(len(color_) / 2 * abre)), len(color_)
                corte = slice(alto // 2 - h, alto // 2 + h)
                luz.sumar(img, (color_[corte], sombra[corte]), x0, y0 + corte.start)
                continue
            luz.sumar(img, (color_, sombra), x0, y0)
            if p.tocando and p.tocando[0] in p.botones:
                x, y, r = p.botones[p.tocando[0]]
                avance = 1.0 if p.tocando[2] else (t - p.tocando[1]) / ESPERA_BOTON
                c = (int(x0 + 14 + x), int(y0 + 14 + y))
                cv2.ellipse(img, c, (int(r + 5), int(r + 5)), -90, 0, 360 * min(1.0, avance), (120, 215, 255), 3, cv2.LINE_AA)

    def _datos(self, p):
        """Lo que cambia el dibujo: mientras sea igual, se reusa."""
        if p.tipo == "reloj":
            a = datetime.now()
            return a.strftime("%I:%M").lstrip("0"), a.strftime("%S"), "a. m." if a.hour < 12 else "p. m.", \
                f"{DIAS[a.weekday()]} {a.day} de {MESES[a.month - 1]}"
        if p.tipo == "sistema":
            s = self.sistema
            return round(s["cpu"]), round(s["ram"]), None if s["bateria"] is None else round(s["bateria"]), s["cargando"]
        if p.tipo == "musica":
            return tuple(self.que_suena.dato.values())
        return (self.respuesta,)

    def _dibujar(self, p, datos):
        W, H, m = p.ancho, p.alto, 14
        im = Image.new("L", (W + 2 * m, H + 2 * m))
        d = ImageDraw.Draw(im)
        d.rectangle((m, m, m + W, m + H), fill=26, outline=60)
        d.rectangle((m, m, m + W, m + 22), fill=44)
        for x, y, sx, sy in ((0, 0, 1, 1), (W, 0, -1, 1), (0, H, 1, -1), (W, H, -1, -1)):
            d.line((m + x, m + y, m + x + 22 * sx, m + y), fill=235, width=2)
            d.line((m + x, m + y, m + x, m + y + 22 * sy), fill=235, width=2)
        texto = lambda x, y, s, tam, tono=225, ancla="la": d.text((m + x, m + y), s, tono, fuente(tam), ancla)
        texto(10, 4, TITULOS[p.tipo], 14, 200)
        p.botones = {"cerrar": (W - 13, 12, 13)}
        x, y = m + W - 13, m + 12
        d.line((x - 4, y - 4, x + 4, y + 4), fill=215, width=2)
        d.line((x - 4, y + 4, x + 4, y - 4), fill=215, width=2)
        getattr(self, f"_{p.tipo}")(p, d, texto, datos, W, H, m)
        L = np.asarray(im).copy()
        lineas = 1 - 0.16 * np.sin(np.pi * np.arange(len(L)) / 3) ** 2
        return luz.por_filas(L, lineas)

    @staticmethod
    def _reloj(p, d, texto, datos, W, H, m):
        hora, seg, mitad, fecha = datos
        texto(14, 82, hora, 54, 245, "ls")
        x = 18 + fuente(54).getlength(hora)
        texto(x, 60, seg, 20, 190, "ls")
        texto(x, 82, mitad, 15, 150, "ls")
        texto(14, 92, fecha, 15, 180)

    @staticmethod
    def _sistema(p, d, texto, datos, W, H, m):
        cpu, ram, bateria, cargando = datos
        filas = [("CPU", cpu), ("RAM", ram)] + ([("BATERÍA" + (" +" if cargando else ""), bateria)] if bateria is not None else [])
        for i, (n, v) in enumerate(filas):
            y = 32 + i * 38
            texto(12, y, n, 14, 170)
            texto(W - 12, y, f"{v}%", 15, 235, "ra")
            for k in range(24):
                x = m + 12 + k * (W - 24) / 24
                d.rectangle((x, m + y + 18, x + (W - 24) / 24 - 3, m + y + 27), fill=205 if k < v * 0.24 else 40)

    @staticmethod
    def _musica(p, d, texto, datos, W, H, m):
        titulo, artista, suena = datos
        texto(12, 34, recortar(titulo or "No suena nada", 19, W - 24), 19, 240)
        texto(12, 58, recortar(artista, 15, W - 24), 15, 160)
        y = 114
        for accion, x in (("anterior", W / 2 - 78), ("pausa", W / 2), ("siguiente", W / 2 + 78)):
            p.botones[accion] = (x, y, 24)
            cx, cy = m + x, m + y
            d.ellipse((cx - 24, cy - 24, cx + 24, cy + 24), outline=190, width=2)
            if accion == "pausa" and suena:
                for s in (-7, 3):
                    d.rectangle((cx + s, cy - 9, cx + s + 4, cy + 9), fill=240)
            elif accion == "pausa":
                d.polygon(((cx - 6, cy - 10), (cx - 6, cy + 10), (cx + 11, cy)), fill=240)
            else:
                s = 1 if accion == "siguiente" else -1
                for k in (-8, 1):
                    d.polygon(((cx + s * k, cy - 8), (cx + s * k, cy + 8), (cx + s * (k + 8), cy)), fill=225)
                d.line((cx + s * 10, cy - 8, cx + s * 10, cy + 8), fill=225, width=2)

    @staticmethod
    def _respuesta(p, d, texto, datos, W, H, m):
        lineas = renglones(datos[0] or "Aquí verás lo que te conteste.", 17, W - 28)
        por = (H - 34) // 22 - (1 if len(lineas) > (H - 34) // 22 else 0)
        paginas = max(1, -(-len(lineas) // por))
        p.pagina = min(p.pagina, paginas - 1)
        for i, s in enumerate(lineas[p.pagina * por:(p.pagina + 1) * por]):
            texto(14, 32 + 22 * i, s, 17, 225)
        if paginas > 1:
            texto(W / 2, H - 20, f"{p.pagina + 1} / {paginas}", 14, 160, "ma")
            for accion, x, s in (("sube", W - 74, -1), ("baja", W - 30, 1)):
                p.botones[accion] = (x, H - 18, 15)
                cx, cy = m + x, m + H - 18
                d.polygon(((cx - 9, cy - 5 * s), (cx + 9, cy - 5 * s), (cx, cy + 7 * s)), fill=225)
