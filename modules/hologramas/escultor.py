"""
Modo exacto: «arma una pistola de manera exacta».

Qwen describe la cosa, se le quita la tarjeta de video, y un programa aparte (C:\\Eter_3D, con su propio Python)
la dibuja y la vuelve piezas 3D. Ese programa se cierra al acabar y así suelta toda la memoria; luego vuelve Qwen.
"""

import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np

from utils.logger import logger
from .mango import CLASES
from .modelos import Pieza, encajar

MOTOR = Path(os.environ.get("ETER_3D", r"C:\Eter_3D"))
MAX_ESPERA = 1200           # segundos; más que eso es que se atoró
ETAPAS = {"dibujante": "PREPARANDO", "dibujo": "DIBUJANDO", "escultor": "PREPARANDO 3D", "forma": "ESCULPIENDO", "malla": "PULIENDO"}

_TRADUCIR = {"type": "object", "required": ["en", "piezas", "mango"], "properties": {
    "en": {"type": "string", "maxLength": 220}, "piezas": {"type": "integer", "minimum": 2, "maximum": 8},
    "mango": {"enum": ["no", *CLASES]}}}
_SISTEMA = """Preparas pedidos para un modelo que dibuja objetos y los separa en piezas 3D.
- en: the object IN ENGLISH, never in Spanish, one short phrase of 3 to 12 words: what it is, its color and, if it is alive, its pose. Never list the parts everybody knows it has (legs, tail, ears, wheels, trigger): that makes a worse drawing. Only the object: no background, no scene, no art style. Keep the details they ask for. If it is a known character or thing, keep its proper name. Don't invent parts it doesn't have.
- piezas: en cuántas partes grandes se separa de forma natural, de 2 a 8. Una espada 3, un gato 5, un robot 7.
- mango: cómo se agarra con la mano. hoja (espada, cuchillo), pistola, rifle, asta (lanza, bastón), largo (martillo, hacha, raqueta), asa (taza), arriba (maleta, cubeta). Lo que no se agarra de un mango: no.
Ejemplos:
«una taza roja» → {"en": "red ceramic coffee mug with a round handle", "piezas": 2, "mango": "asa"}
«el escudo del Capitán América» → {"en": "Captain America round shield with red and white rings and a white star on a blue center", "piezas": 3, "mango": "no"}
«un perro sentado» → {"en": "brown dog sitting", "piezas": 5, "mango": "no"}"""
_ESPANOL = re.compile(r"(?i)[áéíóúñ]|\b(?:un|una|el|los|las|con|del|y|para|en)\b")


def falta():
    """None si el modo exacto está listo; si no, por qué no."""
    if not (MOTOR / "generar.py").is_file() or not (MOTOR / "env" / "python.exe").is_file():
        return f"no encuentro el modelo de generación 3D en {MOTOR}"
    if not (MOTOR / "listo.txt").is_file():
        return "el modelo de generación 3D todavía se está descargando"
    return None


def describir(consultar, que):
    """«un casco de Iron Man» → {"en": …, "piezas": …}, con Qwen todavía cargado."""
    for intento in range(2):
        try:
            d = json.loads(consultar(f"Pedido: {que}" + ("\nWrite «en» in English." if intento else ""), _SISTEMA, "planes", esquema=_TRADUCIR, largo=200))
            en = " ".join(str(d["en"]).split())
            if en and not (_ESPANOL.search(en) and intento == 0):      # el que dibuja solo entiende inglés
                return {"en": en, "piezas": min(8, max(2, int(d["piezas"]))), "mango": d.get("mango") if d.get("mango") in CLASES else None}
        except (ValueError, KeyError, TypeError) as e:
            logger.warning(f"Escultor: descripción de «{que}» no sirvió: {e}")
    raise ValueError("no pude describirlo para el modelo 3D")


class Motor:
    """
    El programa aparte. Se enciende antes de tener el pedido: mientras Qwen lo describe va cargando sus librerías,
    sin tocar la tarjeta de video. Si Éter se cierra, su entrada se corta y se apaga solo.
    """

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="eter3d_", ignore_cleanup_errors=True)
        self.carpeta = Path(self.tmp.name)
        entorno = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        try:
            self.p = subprocess.Popen([str(MOTOR / "env" / "python.exe"), "-u", str(MOTOR / "generar.py"), "exacto", self.tmp.name, str(self.carpeta / "pedido.json")],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(MOTOR),
                                      env={**entorno, "PYTHONIOENCODING": "utf-8"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            self.tmp.cleanup()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()
        self.tmp.cleanup()

    def generar(self, pedido, etapa=lambda nombre: None, parar=None):
        """Le entrega el pedido y devuelve [Pieza]. Al volver, ese programa ya está cerrado."""
        carpeta, p = self.carpeta, self.p
        (carpeta / "pedido.tmp").write_text(json.dumps({"figura": pedido}, ensure_ascii=False), encoding="utf-8")
        os.replace(carpeta / "pedido.tmp", carpeta / "pedido.json")         # aparece de golpe, nunca a medias
        fin, motivo = threading.Event(), []

        def vigilar():
            pasados = 0.0
            while not fin.wait(0.3):
                pasados += 0.3
                if (parar is not None and parar.is_set()) or pasados > MAX_ESPERA:
                    motivo.append("se canceló" if pasados <= MAX_ESPERA else "tardó demasiado")
                    p.kill()
                    return
        threading.Thread(target=vigilar, daemon=True, name="Escultor").start()
        ultimas = []
        try:
            for linea in p.stdout:
                linea = linea.decode("utf-8", "replace").strip()
                if linea.startswith("ETAPA "):
                    etapa(ETAPAS.get(linea[6:], linea[6:].upper()))
                elif linea:
                    ultimas = [*ultimas[-7:], linea]
                    logger.info(f"Escultor: {linea[:200]}")
            p.wait()
        finally:
            fin.set()
            if p.poll() is None:
                p.kill()
                p.wait()
        if motivo:
            raise RuntimeError(motivo[0])
        if p.returncode or not (carpeta / "figura.npz").is_file():
            texto = " ".join(ultimas)
            raise RuntimeError("no alcanzó la memoria de la tarjeta de video" if "out of memory" in texto.lower() else ultimas[-1][:160] if ultimas else "el modelo 3D se cerró sin avisar")
        with np.load(carpeta / "figura.npz", allow_pickle=False) as d:
            return a_piezas({k: d[k] for k in d.files})


def a_piezas(d):
    """
    v0,c0 (malla ligera, para verla) y V0,C0 (malla fina, para imprimirla) de cada pieza, con y hacia arriba.
    La más grande sostiene a las demás: desde ella se apartan al desarmar.
    """
    voltea = np.array([1, -1, -1], np.float32)              # media vuelta en x: aquí y va hacia abajo y z hacia el fondo
    crudas = []
    for i in range(sum(k[0] == "v" for k in d)):
        if len(d[f"c{i}"]):
            v = d[f"v{i}"] * voltea
            crudas.append((float(np.ptp(v, axis=0).prod()), v, d[f"c{i}"], (d[f"V{i}"] * voltea, d[f"C{i}"]) if f"V{i}" in d else None))
    if not crudas:
        raise ValueError("no salió ninguna pieza")
    crudas.sort(key=lambda p: -p[0])
    medio = lambda v: (v.min(axis=0) + v.max(axis=0)) / 2
    centro, piezas = medio(crudas[0][1]), []
    for i, (_, v, c, fina) in enumerate(crudas):
        hacia = medio(v) - centro
        n = float(np.linalg.norm(hacia))
        hacia = hacia / n if n > 1e-3 else np.array([0, -1, 0], np.float32)
        piezas.append(Pieza(f"pieza {i + 1}", v, c.tolist(), -1 if i == 0 else 0, (0, 0, 0) if i == 0 else hacia, fina))
    return encajar(piezas)
