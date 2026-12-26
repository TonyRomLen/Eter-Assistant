"""
Quién puede usar las manos. Las caras las detecta y sigue tu VnAct; aquí se decide quién es cada una (rostro.py),
de quién es cada mano, y se dejan pasar solo las de personas autorizadas.

Es para que un curioso no te mueva los hologramas, no una cerradura: una foto tuya la engaña.
"""

import base64
import json
import math
import threading
from pathlib import Path

import numpy as np

from core.intent_router import normalizar
from utils.logger import logger
from . import rostro

RUTA = Path(__file__).resolve().parents[2] / "data" / "personas.json"
# Parecido desde el que es esa persona, el que se le pide a quien ya salió como desconocido, y debajo del que no lo es.
# Medidos con 60 personas inventadas que no se usaron para aprender: a 0.54 se cuela 1 de cada 500 lecturas
SI, CONVENCE, NO = 0.54, 0.60, 0.36
SEGURO = 0.62                   # solo de lecturas así de claras se aprende: de una dudosa se aprendería a otro
FIRMAS = 4                      # lecturas de frente antes de decidir
MAX_FIRMAS = 60                 # las que se guardan de cada persona
CONOCER = 4.0                   # segundos que se le aprende la cara a alguien recién autorizado, mientras no se pierda
AUSENTE = 8.0                   # segundos que tus manos siguen valiendo si volteas o te tapas la cara
CARA, PALMA = 150.0, 95.0       # mm: ancho de la caja de YuNet y de muñeca a nudillo medio
HOMBRO = np.array([170.0, 250.0])
ANTEBRAZO, CODO, BRAZO = 250.0, 330.0, 780.0       # de la muñeca al codo, del hombro al codo y el brazo estirado
LENTE = 0.8                     # distancia focal de una cámara web común, en anchos de imagen

DUDA, PASA, FUERA = "duda", "pasa", "fuera"
ORDENES = ("registrar", "autorizar", "desautorizar", "quienes", "filtro")


class Persona:
    def __init__(self, nombre, firmas=(), manda=False, guardada=False):
        self.nombre, self.manda, self.guardada = nombre, manda, guardada
        self.firmas = [np.asarray(f, np.float32) for f in firmas]

    def aprender(self, f):
        """Se queda con lecturas distintas entre sí; llena, sale la más repetida."""
        if self.firmas and float(np.max(np.stack(self.firmas) @ f)) > 0.95:
            return
        self.firmas.append(f)
        if len(self.firmas) > MAX_FIRMAS:
            F = np.stack(self.firmas)
            S = F @ F.T - 2 * np.eye(len(F))
            self.firmas.pop(int(S.max(axis=1).argmax()))


class Visto:
    """Una cara en seguimiento."""

    def __init__(self, t):
        self.estado, self.persona = DUDA, None
        self.nacio = self.ultima = t
        self.lecturas = []          # las últimas firmas de frente
        self.leida = -1.0
        self.firme = False          # ya se comprobó con su cara; si no, solo lo heredó del que estaba ahí
        self.contra = 0
        self.conocer = -1.0         # hasta cuándo se le aprende
        self.centro, self.ancho = np.zeros(2), 1.0


class Permisos:
    def __init__(self, avisar=lambda texto: None, ruta=None):
        self.avisar, self.ruta = avisar, Path(ruta or RUTA)
        self.candado = threading.RLock()
        self.activo = True
        self.personas, self.extraños = [], []       # extraños: de los que ya avisé
        self.vistos, self.idos = {}, []             # por id de tu seguimiento · los que acaban de perderse
        self.manos = []                             # [muñeca, t, {dueño: costo suavizado}]
        self.ignoradas = []                         # [(landmarks, t)] para taparlas y marcarlas
        self.suelta = -1.0                          # cuándo se vio, estando tú, una mano que no es de nadie con permiso
        self.registro = None                        # (persona, id) que se está registrando
        self._cargar()

    # ---------------- guardar ----------------
    def _cargar(self):
        if not self.ruta.is_file():
            return
        try:
            with open(self.ruta, encoding="utf-8") as a:
                for d in json.load(a)["personas"]:
                    F = np.frombuffer(base64.b64decode(d["firmas"]), np.float16).reshape(-1, d["largo"]).astype(np.float32)
                    self.personas.append(Persona(d["nombre"], F, d["manda"], True))
            logger.info(f"Permisos: conozco a {[p.nombre for p in self.personas]}")
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning(f"Permisos: no pude leer {self.ruta.name}: {e}")

    def _guardar(self):
        datos = [{"nombre": p.nombre, "manda": p.manda, "largo": len(p.firmas[0]),
                  "firmas": base64.b64encode(np.stack(p.firmas).astype(np.float16).tobytes()).decode()}
                 for p in self.personas if p.guardada and p.firmas]
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            nueva = self.ruta.with_suffix(".tmp")
            nueva.write_text(json.dumps({"personas": datos}, ensure_ascii=False), encoding="utf-8")
            nueva.replace(self.ruta)
            return True
        except OSError as e:
            logger.warning(f"Permisos: no pude guardar: {e}")
            return False

    # ---------------- quién es cada cara (hilo de la cara) ----------------
    def dueño(self):
        return next((p for p in self.personas if p.manda), None)

    def ver(self, tracks, frame, k, t):
        """tracks: los de tu seguimiento, en píxeles de análisis. frame: la imagen grande. k: grande / análisis."""
        nuevas = {}
        for i, tr in tracks.items():                    # la firma se saca sin candado: es lo que tarda
            v = self.vistos.get(i)
            espera = 0.1 if v is None or v.estado == DUDA or not v.firme or v.contra or self.registro else 0.5
            if tr.frames_sin_rostro == 0 and tr.puntos_clave is not None and (v is None or t - v.leida >= espera):
                nuevas[i] = rostro.firma(frame, np.asarray(tr.puntos_clave) * k)
        with self.candado:
            if self.registro and t > self._limite:
                self.registro = None
                self.avisar("👤 No alcancé a registrarte: te perdí de vista. Ponte de frente y me lo repites.")
            for i in [i for i in self.vistos if i not in tracks]:
                self.idos.append(self.vistos.pop(i))
            self.idos = [v for v in self.idos if t - v.ultima < AUSENTE]
            for i, tr in tracks.items():
                v = self.vistos.get(i)
                centro, ancho = np.array(tr.centro_rostro, float) * k, max(1.0, tr.bbox_rostro[2] * k)
                if v is None:
                    v = self.vistos[i] = Visto(t)
                    v.centro, v.ancho = centro, ancho
                    self._heredar(v, centro, ancho, t)
                if tr.frames_sin_rostro == 0:
                    v.centro, v.ancho, v.ultima = centro, ancho, t
                if nuevas.get(i) is not None:
                    v.leida = t
                    if v.lecturas and t > v.conocer and rostro.parecido(nuevas[i], v.lecturas[-6:]) < NO:
                        v.lecturas, v.firme = [], False         # la cara cambió de golpe: quizá alguien tomó su lugar, a comprobar de nuevo
                    v.lecturas = v.lecturas[-11:] + [nuevas[i]]
                    self._juzgar(i, v, nuevas[i], t)
            if self.dueño() is None and not self.registro:
                self._primero(t)

    def _heredar(self, v, centro, ancho, t):
        """Si alguien se perdió ahí mismo hace un instante, es él mientras su cara no diga otra cosa."""
        cerca = [w for w in self.idos if t - w.ultima < 2.0 and w.estado != DUDA and
                 np.linalg.norm(w.centro - centro) < 1.2 * w.ancho and 0.6 < ancho / w.ancho < 1.7]
        if cerca:
            w = min(cerca, key=lambda w: np.linalg.norm(w.centro - centro))
            v.estado, v.persona = w.estado, w.persona
            self.idos.remove(w)

    def _primero(self, t):
        """Todavía no conozco a nadie: mando le toca a quien está al frente al abrir."""
        listos = [v for v in self.vistos.values() if len(v.lecturas) >= FIRMAS]
        if not listos:
            return
        v = max(listos, key=lambda v: v.ancho)
        yo = Persona("tú", v.lecturas, True)
        self.personas.append(yo)
        v.estado, v.persona, v.firme, v.conocer = PASA, yo, True, t + CONOCER
        self.avisar("👤 Todavía no tengo guardada tu cara: por ahora solo obedezco las manos de quien está al frente. "
                    "Di «regístrame como » y tu nombre para reconocerte siempre.")

    def _quien(self, lecturas):
        """(persona que más se parece, cuánto)."""
        hay = [(rostro.parecido(lecturas, p.firmas), p) for p in self.personas if p.firmas]
        return max(hay, key=lambda q: q[0], default=(-1.0, None))[::-1]

    def _juzgar(self, i, v, f, t):
        if self.registro and self.registro[1] == i:
            return self._registrando(v, f, t)
        if v.conocer > 0 and v.persona is not None:
            v.persona.aprender(f)
            if t > v.conocer:
                v.conocer = -1.0
                if v.persona.guardada:
                    self._guardar()
            return
        if len(v.lecturas) < FIRMAS or not self.personas:
            return
        quien, s = self._quien(v.lecturas[-6:])
        if s >= (CONVENCE if v.estado == FUERA and v.firme else SI):
            if v.estado != PASA or v.persona is not quien:
                self._reconocer(v, quien)
            v.firme, v.contra = True, 0
            if rostro.parecido(f, quien.firmas) > SEGURO:
                quien.aprender(f)                       # otra luz u otro gesto; en el archivo solo entra al registrarte
        elif v.estado == PASA and v.firme and s >= NO:
            v.contra = 0                                # quizá la luz: a quien ya pasó no se le quita por una duda
        elif s < NO or len(v.lecturas) >= 12:
            v.contra += 1
            # a quien ya se había comprobado hay que verlo distinto un buen rato
            if v.estado != FUERA and v.contra >= (8 if v.firme and v.estado == PASA else 2):
                self._extraño(v, t)

    def _reconocer(self, v, quien):
        antes, v.estado, v.persona = v.estado, PASA, quien
        logger.info(f"Permisos: es {quien.nombre}")
        if not quien.manda and antes != PASA:
            self.avisar(f"👤 Llegó **{quien.nombre}**; puede usar las manos.")

    def _extraño(self, v, t):
        v.estado, v.persona, v.firme, v.contra = FUERA, None, True, 0
        for x in self.extraños:                         # el mismo que entra y sale no se anuncia cada vez
            if rostro.parecido(v.lecturas[-6:], x.firmas) >= SI:
                x.aprender(v.lecturas[-1])
                return
        self.extraños = self.extraños[-9:] + [Persona("desconocido", v.lecturas[-6:])]
        logger.info("Permisos: entró alguien que no conozco")
        self.avisar("👤 Entró alguien que no conozco; ignoro sus manos. Si le das permiso, di «autorízalo» o «autoriza a » y su nombre.")

    def _registrando(self, v, f, t):
        persona, _ = self.registro
        persona.aprender(f)
        if len(persona.firmas) < self._meta and (t < self._limite - 13 or len(persona.firmas) < FIRMAS):
            return                                      # quieto casi no hay poses nuevas: a los 7 segundos basta con las que haya
        self.registro = None
        v.estado, v.persona, v.firme = PASA, persona, True
        persona.guardada = True
        bien = self._guardar()
        self.avisar(f"✅ Listo, ya te reconozco como **{persona.nombre}**." + ("" if bien else " Ojo: no pude guardarlo en el archivo."))

    # ---------------- de quién es cada mano (hilo del video) ----------------
    @staticmethod
    def _costo(lm, v, W, H, dicho=None):
        """
        Qué tan raro sería que esa mano saliera de los hombros de esa persona, en milímetros y con su profundidad
        (por tamaño). Hasta ~2 es normal; más de 4, imposible.
        """
        muñeca, medio = lm[0], lm[9]
        u = v.ancho / CARA
        um = max(float(np.linalg.norm(medio - muñeca)), 1.15 * float(np.linalg.norm(lm[5] - lm[17])), 1.0) / PALMA
        if um < 0.88 * u:
            um = min(u, um * 1.14)                      # de canto se ve chica: parece atrás sin estarlo
        medio_px, fondo = np.array([W / 2, H / 2]), 0.6 * LENTE * W         # la profundidad es lo que peor se mide: pesa menos
        en = lambda p, k: np.append((p - medio_px) / k, fondo / k)
        hacia = (muñeca - medio) / (float(np.linalg.norm(muñeca - medio)) + 1e-6)
        mano = en(muñeca, um)
        codo = mano + np.append(hacia, 0) * ANTEBRAZO   # el antebrazo sigue más o menos la línea de la mano
        mejor = 12.0
        for s in (-1, 1):
            hombro = en(v.centro + HOMBRO * [s, 1] * u, u)
            dobla, estira = float(np.linalg.norm(codo - hombro)) / CODO, float(np.linalg.norm(mano - hombro)) / BRAZO
            c = dobla + 4 * max(0.0, dobla - 2.0) + 8 * max(0.0, estira - 1.1) + 0.8 * max(0.0, (hombro[1] - codo[1]) / CODO)
            # en el espejo tu mano izquierda («Right» para el detector) sale del hombro izquierdo; a veces se equivoca, por eso solo encarece
            mejor = min(mejor, c + (1.2 if dicho in ("Left", "Right") and (dicho == "Right") != (s < 0) else 0.0))
        return mejor

    def pasan(self, landmarks, W, H, t, lados=None):
        """[bool] por mano: si es de alguien autorizado."""
        if not self.activo:
            self.ignoradas = []
            return [True] * len(landmarks)
        with self.candado:
            gente = [*self.vistos.values(), *(v for v in self.idos if v.estado == PASA or t - v.ultima < 2.0)]
            manos, salida = [], []
            for datos, dicho in zip(landmarks, lados or [None] * len(landmarks)):
                if len(datos) < 21:
                    salida.append(False)
                    continue
                lm = np.array(datos, np.float32)[:, :2] * [W, H]
                antes = min((m for m in self.manos if t - m[1] < 0.5), key=lambda m: np.linalg.norm(m[0] - lm[0]), default=None)
                if antes is not None and np.linalg.norm(antes[0] - lm[0]) > 0.15 * W:
                    antes = None
                costos = {}
                for v in gente:
                    c = self._costo(lm, v, W, H, dicho)
                    viejo = antes[2].get(v) if antes else None
                    costos[v] = c if viejo is None else 0.8 * viejo + 0.2 * c
                manos.append([lm[0], t, costos])
                salida.append(self._pasa(costos))
            if not all(salida) and any(v.estado == PASA for v in gente):
                self.suelta = t
            vivas = [m for m in self.manos if t - m[1] < 0.5 and all(np.linalg.norm(m[0] - n[0]) > 0.15 * W for n in manos)]
            self.manos = manos + vivas
            self.ignoradas = [q for q in self.ignoradas if t - q[1] < 0.3] + [(d, t) for d, ok in zip(landmarks, salida) if not ok]
            return salida

    def _pasa(self, costos):
        if not costos:                                  # nadie a la vista: solo si todavía no hay a quién cuidarle las manos
            return not self.personas
        de = min(costos, key=costos.get)
        if costos[de] > 4.0:                            # sale de donde no hay nadie: una mano que se asoma por la orilla
            return False
        if de.estado == PASA:
            return True
        return False

    def hay_ajenos(self, t):
        """¿Hay que buscar más de dos manos? Sí, con alguien sin permiso a la vista, o manos que no son de nadie que lo tenga."""
        if not self.activo:
            return False
        with self.candado:
            return any(v.estado == FUERA for v in self.vistos.values()) or 0 <= t - self.suelta < 0.3

    def cara_que_manda(self):
        """id de la cara que lleva puestas las cosas: la del dueño, o la del autorizado más cercano. None si no hay."""
        with self.candado:
            pasan = [(v.persona.manda, v.ancho, i) for i, v in self.vistos.items() if v.estado == PASA]
            return max(pasan)[2] if pasan else None

    def rotulo(self, i):
        """(estado, nombre) de una cara, para el video."""
        with self.candado:
            v = self.vistos.get(i)
            if v is None or not self.activo:
                return DUDA, ""
            return v.estado, {PASA: v.persona.nombre if v.persona else "", FUERA: "SIN PERMISO", DUDA: "VERIFICANDO"}[v.estado]

    # ---------------- órdenes ----------------
    def _manda_aqui(self, t):
        """Nadie se autoriza solo: el dueño tiene que estar a la vista, o haberlo estado hace nada."""
        return any(v.estado == PASA and v.persona is not None and v.persona.manda and t - v.ultima < AUSENTE
                   for v in [*self.vistos.values(), *self.idos])

    def _llamada(self, nombre):
        c = normalizar(nombre).strip()
        return next((p for p in self.personas if normalizar(p.nombre) == c), None)

    _NADIE = ("👤 Eso solo te lo acepto a ti, y no te estoy reconociendo. Ponte de frente a la cámara con buena luz y repítelo. "
              "Si de plano no te reconozco, borra `data/personas.json` y vuelve a registrarte.")

    def ordenar(self, o, t):
        with self.candado:
            return getattr(self, "_" + o["orden"])(o, t)

    def _registrar(self, o, t):
        dueño, vistos = self.dueño(), {i: v for i, v in self.vistos.items() if t - v.ultima < 1.0}
        if not vistos:
            return "👤 No te veo en la cámara."
        i, v = max(vistos.items(), key=lambda q: (q[1].persona is not None and q[1].persona.manda, q[1].ancho))
        soy = v.persona is not None and v.persona.manda
        if dueño is not None and dueño.guardada and not soy:
            return self._NADIE
        nombre = o["nombre"] or (dueño.nombre if dueño and dueño.nombre != "tú" else "Yo")
        otro = self._llamada(nombre)
        if otro is not None and otro is not dueño:
            return f"👤 Ya tengo a otra persona como **{otro.nombre}**. Dime otro nombre."
        if not soy and dueño is not None:               # el mando provisional era de otra cara
            self.personas.remove(dueño)
            dueño = None
        if dueño is None:
            dueño = Persona(nombre, v.lecturas, True)
            self.personas.append(dueño)
        dueño.nombre = nombre
        self._meta = min(MAX_FIRMAS, len(dueño.firmas) + 14)
        self.registro, self._limite = (dueño, i), t + 20
        return f"👤 Va, **{nombre}**. Mira a la cámara y mueve un poco la cabeza: a los lados, arriba, sonríe."

    def _autorizar(self, o, t):
        if not self._manda_aqui(t):
            return self._NADIE
        nombre = o.get("nombre")
        conocido = self._llamada(nombre) if nombre else None
        ajenos = [v for v in self.vistos.values() if v.estado != PASA and v.lecturas]
        if not ajenos:
            if conocido is not None:
                return f"👤 **{conocido.nombre}** ya tiene permiso."
            return "👤 No veo a nadie más. Que se ponga frente a la cámara y me lo repites."
        if nombre and len(ajenos) > 1:
            return "👤 Veo a varias personas nuevas y no sé quién es. Que se quede solo uno a la vista y me lo repites."
        for v in sorted(ajenos, key=lambda v: -v.ancho):
            p = conocido or Persona(nombre or self._invitado(), manda=False)
            for f in v.lecturas:
                p.aprender(f)
            if all(q is not p for q in self.personas):
                self.personas.append(p)
            p.guardada = p.guardada or bool(nombre)
            self.extraños = [x for x in self.extraños if rostro.parecido(v.lecturas[-6:], x.firmas) < SI]
            v.estado, v.persona, v.firme, v.contra, v.conocer = PASA, p, True, 0, t + CONOCER
        if nombre:
            self._guardar()
            return f"👤 Listo, **{p.nombre}** ya puede usar las manos. Lo voy a reconocer la próxima vez."
        return "👤 Listo, " + ("ya puede" if len(ajenos) == 1 else "ya pueden") + " usar las manos hasta que cierres los hologramas."

    def _invitado(self):
        n = 1
        while self._llamada(f"invitado {n}"):
            n += 1
        return f"invitado {n}"

    def _desautorizar(self, o, t):
        if not self._manda_aqui(t):
            return self._NADIE
        if o.get("nombre"):
            p = self._llamada(o["nombre"])
            if p is None:
                return f"👤 No tengo a nadie autorizado como **{o['nombre']}**."
            if p.manda:
                return "👤 Ese eres tú; a ti no te quito el permiso."
            fuera = [p]
        else:
            fuera = [v.persona for v in self.vistos.values() if v.estado == PASA and not v.persona.manda]
            if not fuera:
                return "👤 Va, sigo ignorando sus manos." if any(v.estado != PASA for v in self.vistos.values()) else "👤 No hay nadie más con permiso a la vista."
        guardadas = any(p.guardada for p in fuera)
        self.personas = [p for p in self.personas if all(p is not q for q in fuera)]
        for v in [*self.vistos.values(), *self.idos]:
            if any(v.persona is p for p in fuera):
                v.estado, v.persona, v.firme, v.conocer = FUERA, None, True, -1.0
        self.extraños += [Persona("desconocido", p.firmas) for p in fuera]
        if guardadas:
            self._guardar()
        return "👤 Listo, ya ignoro las manos de " + ", ".join(f"**{p.nombre}**" for p in fuera) + (" y borré su cara." if guardadas else ".")

    def _quienes(self, o, t):
        a = [p.nombre + (" (tú)" if p.manda and p.nombre != "tú" else "") for p in self.personas]
        aqui = [v.persona.nombre if v.persona else "alguien sin permiso" if v.estado == FUERA else "alguien que estoy verificando"
                for v in self.vistos.values()]
        return ("👤 Tienen permiso: " + ", ".join(a) + "." if a else "👤 Todavía no hay nadie autorizado.") + \
               (" Ahorita veo a: " + ", ".join(aqui) + "." if aqui else " Ahorita no veo a nadie.") + \
               ("" if self.activo else " Pero estoy obedeciendo a cualquiera.")

    def _filtro(self, o, t):
        if not o["ver"] and self.personas and not self._manda_aqui(t):
            return self._NADIE
        self.activo = o["ver"]
        return "👤 Listo, solo obedezco las manos de quien tenga tu permiso." if self.activo else \
            "👤 Va, ahorita obedezco las manos de cualquiera. Para volver: «obedéceme solo a mí»."
