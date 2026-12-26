"""
Motor de voz de Éter, 100 % local.

- Oír: el micrófono se graba con SpeechRecognition (solo la detección de voz) y
  Whisper (faster-whisper, en la CPU) lo pasa a texto. Nada sale de la PC.
- Hablar: Piper genera la voz y sounddevice la reproduce; se puede cortar.
- Mientras habla sigue oyendo, pero solo para "Éter, para" / "cállate" / "silencio".
"""

import difflib
import os
import re
import threading
import time
import unicodedata

import numpy as np
import speech_recognition as sr
from PySide6.QtCore import QObject, Signal

from utils.logger import logger

try:
    import sounddevice as sd
    HAS_SD = True
except ImportError:
    HAS_SD = False

try:
    from piper_tts import PiperVoice, SynthesisConfig
    HAS_PIPER = True
except ImportError:
    try:
        from piper import PiperVoice, SynthesisConfig
        HAS_PIPER = True
    except ImportError:
        HAS_PIPER = False

try:
    from faster_whisper import WhisperModel
    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False

try:
    import pyttsx3
    HAS_PYTTSX3 = True
except ImportError:
    HAS_PYTTSX3 = False

RUTA_VOZ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "voz")
MODELO_WHISPER = os.path.join(RUTA_VOZ, "whisper-small")
VOZ_DEFECTO = "es_MX-claude-high"
PAUSA_MAXIMA = 120.0                # segundos sin respuesta antes de volver a escuchar

# "Éter, para", "cállate", "silencio"... (Whisper a veces escribe "Ether")
_NOMBRE = r"(?:oye )?(?:eter|ether|heter|eder|ete)"
_PARA = re.compile(
    rf"(?:{_NOMBRE} )?(?:detente|callate|silencio|basta|ya basta|stop|shh+)(?: ya)?"
    rf"|{_NOMBRE} (?:para|alto|deten|calla)(?: ya| de hablar)?|para de hablar|deja de hablar"
)
# "Éter, busca..." dicho mientras habla: lo interrumpe y se atiende
_LLAMADO = re.compile(rf"{_NOMBRE}\b.+")
# Solo su nombre: "Éter", "oye Éter", "Éter, espera" → pausa y escucha
_ATENCION = re.compile(rf"(?:oye |hey |ey )?{_NOMBRE}(?: (?:oye|espera|escucha(?:me)?|un momento|un segundo))?")
ESPERA_ATENCION = 7     # segundos que espera a que hables después de "Éter"


def es_llamado_de_atencion(texto):
    return bool(_ATENCION.fullmatch(_normalizar(texto)))


def me_hablan_por_nombre(texto):
    """'Éter, pausa la música' → True (empieza con su nombre)."""
    return bool(re.match(rf"{_NOMBRE}\b", _normalizar(texto)))


class _Medidor:
    """Cuánto suena la salida de audio de Windows (música, videos). Solo lee el nivel."""
    def __init__(self):
        self._m = None

    def pico(self, muestras=4):
        try:
            if self._m is None:
                import comtypes
                from ctypes import POINTER, cast
                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
                comtypes.CoInitialize()
                d = AudioUtilities.GetSpeakers()
                self._m = cast(d.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None),
                               POINTER(IAudioMeterInformation))
            valores = []
            for _ in range(muestras):
                valores.append(self._m.GetPeakValue())
                time.sleep(0.04)
            return max(valores)
        except Exception as e:
            logger.debug(f"Voz: no pude medir la salida de audio ({e})")
            return 0.0


UMBRAL_MUSICA = 0.02        # pico de salida a partir del cual "algo está sonando"
# Pistas para Whisper y órdenes cortas que se corrigen si se oyeron casi iguales
PISTAS = ("Éter, Jarvis, modo juego, modo cámara, modo ayudante, modo charla, tema actual, archivo local, dale clic, "
          "volumen, ventanas, pantalla, modelos, crea un holograma, cubo, pirámide, cilindro, prisma, octaedro")
ORDENES = (
    "modo jarvis", "adios jarvis", "modo juego", "quita el modo juego", "modo camara", "quita el modo camara", "eter ayudante", "modo ayudante", "modo charla", "modo comandos",
    "tema actual", "nuevo tema", "modelos", "ventanas", "plantillas", "describe mi pantalla",
    "sube el volumen", "baja el volumen", "silenciar", "deja de escuchar", "ayuda", "limpiar chat",
)
_JARVIS = re.compile(r"\b(?:hardis|hardys|jardys|jardis|jarbis|yarvis|harvis|jarvi|garvis|charvis|jarviz)\b")
# Lo que Whisper "oye" en el silencio o el ruido
_ALUCINACIONES = re.compile(
    r"(?:gracias(?: por ver(?: el video)?)?|suscribete.*|subtitulos .*|amara\.org.*|musica|"
    r"eter|eter jarvis ayudante|\.+|)"
)


def _normalizar(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.]", " ", texto)).strip(" .")


def corregir(texto):
    """'modo Hardis' -> 'modo jarvis', 'ema actual' -> 'tema actual'. Lo demás, igual."""
    norm = _normalizar(texto)
    arreglado = _JARVIS.sub("jarvis", norm)
    if len(arreglado.split()) <= 4:
        parecida = difflib.get_close_matches(arreglado, ORDENES, n=1, cutoff=0.8)
        if parecida:
            return parecida[0]
    return arreglado if arreglado != norm else texto


def es_orden_de_parar(texto, tolerante=False):
    """
    tolerante=True (mientras habla): también frases cortas que Whisper oyó un poco mal,
    como 'etente' (detente) o 'Eter, Lara' (Éter, para).
    """
    norm = _normalizar(texto)
    if _PARA.fullmatch(norm):
        return True
    if not tolerante or not 1 <= len(norm.split()) <= 3 or norm in ORDENES:
        return False
    return bool(difflib.get_close_matches(norm, _PARAR_FUZZY, n=1, cutoff=0.78))


_PARAR_FUZZY = ("detente", "callate", "silencio", "eter para", "eter detente", "eter callate", "eter alto",
                "ya basta", "eter basta", "para de hablar", "deja de hablar", "oye eter para")


def voces_instaladas():
    """Nombres de las voces de Piper que hay en data/voz."""
    if not os.path.isdir(RUTA_VOZ):
        return []
    return sorted(f[:-5] for f in os.listdir(RUTA_VOZ) if f.endswith(".onnx"))


class VoiceEngine(QObject):
    """Escucha, emite lo que oyó y lee las respuestas en voz alta."""

    texto_reconocido = Signal(str)
    estado = Signal(str)        # "escuchando", "entendiendo", "hablando", "apagado"
    interrumpido = Signal()     # le dijeron "Éter, para"
    frase = Signal(str)         # la que empieza a decir ahora (subtítulos del modo juego)

    def __init__(self, chat_engine=None, chat_window=None):
        super().__init__()
        self.chat_engine = chat_engine
        self.chat_window = chat_window

        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone(sample_rate=16000)
        self.recognizer.pause_threshold = 0.8
        self.recognizer.non_speaking_duration = 0.5
        self.recognizer.energy_threshold = 300
        self.recognizer.dynamic_energy_threshold = True
        self._umbral_base = 300

        self.VOZ = VOZ_DEFECTO
        self.VELOCIDAD = "+15%"
        self._cargar_preferencias()

        self._is_listening = False
        self._processing = False
        self._speaking = False
        self._pausada_desde = 0.0
        self._lock = threading.Lock()
        self.thread = None

        self._whisper = None
        self._piper = {}                # nombre -> PiperVoice
        self._tts_thread = None
        self._tts_stop_event = None
        self._estado = "apagado"
        self._ultimo_dicho = ""
        self._pausa = threading.Event()     # puesta: la voz espera (le dijiste "Éter")
        self._medidor = _Medidor()
        self._fin_habla = 0.0               # cuándo dejó de hablar (el eco tarda en irse)
        self._llamado_hasta = 0.0           # tras un "Éter" a secas, lo siguiente va sin nombre
        self.solo_por_nombre = False        # modo juego: narras un video, solo cuenta lo que empieza con "Éter"

        logger.info(f"VoiceEngine local: whisper={HAS_WHISPER}, piper={HAS_PIPER}, voz={self.VOZ}")

    # ============================================================
    # PREFERENCIAS
    # ============================================================
    def _cargar_preferencias(self):
        try:
            from modules.memory_db import MemoryDB
            db = MemoryDB()
            voz, vel = db.obtener_contexto("tts_voz"), db.obtener_contexto("tts_velocidad")
            if voz and voz in voces_instaladas():       # las de edge-tts ya no aplican
                self.VOZ = voz
            if vel:
                self.VELOCIDAD = vel
        except Exception as e:
            logger.warning(f"No se pudieron cargar preferencias de voz: {e}")

    def _emitir(self, estado):
        if estado != self._estado:
            self._estado = estado
            self.estado.emit(estado)

    def estado_actual(self):
        return self._estado

    # ============================================================
    # HABLAR (Piper)
    # ============================================================
    def _voz_piper(self, nombre):
        if nombre not in self._piper:
            ruta = os.path.join(RUTA_VOZ, nombre + ".onnx")
            if not os.path.exists(ruta):
                ruta = os.path.join(RUTA_VOZ, VOZ_DEFECTO + ".onnx")
            self._piper[nombre] = PiperVoice.load(ruta)
        return self._piper[nombre]

    def _factor_velocidad(self):
        try:
            return max(0.5, 1 + int(str(self.VELOCIDAD).replace("%", "").replace("+", "")) / 100)
        except ValueError:
            return 1.15

    def leer_respuesta(self, text):
        if not text or not text.strip():
            return
        self.detener_lectura()
        limpio = self._clean_text_for_tts(text)
        if not limpio:
            return
        self._ultimo_dicho = limpio
        self._speaking = True
        self._emitir("hablando")
        stop = self._tts_stop_event = threading.Event()
        destino = self._hablar_piper if (HAS_PIPER and HAS_SD) else self._hablar_pyttsx3
        self._tts_thread = threading.Thread(target=destino, args=(limpio, stop), daemon=True, name="Habla")
        self._tts_thread.start()

    def _hablar_piper(self, texto, stop):
        try:
            voz = self._voz_piper(self.VOZ)
            config = SynthesisConfig(length_scale=1 / self._factor_velocidad())
            # Frase por frase: empieza a hablar sin esperar a todo el texto
            tasa = voz.config.sample_rate
            for frase in re.split(r"(?<=[.!?;:])\s+", texto):
                if stop.is_set():
                    break
                trozos = [c.audio_int16_array for c in voz.synthesize(frase, config)]
                if not trozos or stop.is_set():
                    continue
                self.frase.emit(frase)
                audio, desde = np.concatenate(trozos), 0
                while desde < len(audio) and not stop.is_set():
                    # Espera mientras está en pausa ("Éter": te está escuchando)
                    while self._pausa.is_set() and not stop.is_set():
                        time.sleep(0.05)
                    if stop.is_set():
                        break
                    sd.play(audio[desde:], tasa)
                    inicio = time.monotonic()
                    fin = inicio + (len(audio) - desde) / tasa + 0.3
                    while time.monotonic() < fin and not stop.is_set() and not self._pausa.is_set():
                        time.sleep(0.03)
                    if stop.is_set() or self._pausa.is_set():
                        sd.stop()
                    if self._pausa.is_set():
                        # Al seguir, retoma un poco antes de donde se quedó
                        desde = max(0, desde + int((time.monotonic() - inicio - 0.5) * tasa))
                    else:
                        desde = len(audio)
        except Exception as e:
            logger.error(f"Voz (Piper): {e}")
            if HAS_PYTTSX3 and not stop.is_set():
                self._hablar_pyttsx3(texto, stop)
                return
        finally:
            self._fin_de_habla(stop)

    def _hablar_pyttsx3(self, texto, stop):
        try:
            engine = pyttsx3.init()
            engine.setProperty('rate', int(165 * self._factor_velocidad()))
            engine.say(texto)
            engine.runAndWait()
        except Exception as e:
            logger.error(f"Voz (pyttsx3): {e}")
        finally:
            self._fin_de_habla(stop)

    def _fin_de_habla(self, stop):
        if stop is self._tts_stop_event and not stop.is_set():
            self._speaking = False
            self._emitir("escuchando" if self._is_listening else "apagado")

    def detener_lectura(self):
        self._pausa.clear()
        if self._tts_stop_event is not None:
            self._tts_stop_event.set()
            self._tts_stop_event = None
        if HAS_SD:
            try:
                sd.stop()
            except Exception:
                pass
        if self._tts_thread is not None and self._tts_thread is not threading.current_thread():
            self._tts_thread.join(timeout=2.0)
        self._tts_thread = None
        if self._speaking:
            self._speaking = False
            self._emitir("escuchando" if self._is_listening else "apagado")

    # ============================================================
    # OÍR (Whisper)
    # ============================================================
    def _cargar_whisper(self):
        if self._whisper is None and HAS_WHISPER:
            hilos = max(2, (os.cpu_count() or 4) // 2)
            self._whisper = WhisperModel(MODELO_WHISPER if os.path.isdir(MODELO_WHISPER) else "small",
                                         device="cpu", compute_type="int8", cpu_threads=hilos)
            logger.info("Voz: Whisper cargado")
        return self._whisper

    def transcribir(self, audio) -> str:
        """sr.AudioData -> texto. Vacío si no hay nada claro."""
        modelo = self._cargar_whisper()
        if modelo is None:
            return ""
        pcm = np.frombuffer(audio.get_raw_data(convert_rate=16000, convert_width=2), np.int16)
        segmentos, _ = modelo.transcribe(pcm.astype(np.float32) / 32768, language="es", beam_size=1,
                                         vad_filter=True, condition_on_previous_text=False, hotwords=PISTAS)
        partes = [s.text for s in segmentos if s.no_speech_prob < 0.6 and s.avg_logprob > -1.2]
        texto = " ".join(partes).strip()
        norm = _normalizar(texto)
        # "Éter" a secas a veces lo inventa del silencio (por las pistas); mientras habla sí cuenta:
        # en el peor caso pausa unos segundos y sigue
        if es_llamado_de_atencion(texto) and self._hay_sonido(False):
            return texto            # con sonido de fondo, "Éter" es la llave para que te escuche
        return "" if _ALUCINACIONES.fullmatch(norm) else corregir(texto)

    def start(self):
        if self._is_listening:
            return
        if not HAS_WHISPER:
            logger.error("Voz: falta faster-whisper")
            return
        self._is_listening = True
        self._processing = False
        self.thread = threading.Thread(target=self._listen_loop, daemon=True, name="Escucha")
        self.thread.start()
        self._emitir("escuchando")
        logger.info("Voz: escucha activada (local)")

    def stop(self):
        self._is_listening = False
        self._processing = False
        self.detener_lectura()
        if self.thread and self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join(timeout=1)
        self._emitir("apagado")
        logger.info("Voz: escucha desactivada")

    def is_listening(self):
        return self._is_listening

    def pausar_escucha(self):
        """Mientras Éter procesa lo que dijiste. reanudar_escucha() la vuelve a abrir."""
        with self._lock:
            self._processing = True
            self._pausada_desde = time.monotonic()

    def reanudar_escucha(self):
        with self._lock:
            self._processing = False

    def _es_eco(self, texto):
        """¿Lo que se oyó es lo que Éter acaba de decir?"""
        oido, dicho = _normalizar(texto).split(), set(_normalizar(self._ultimo_dicho).split())
        return not oido or sum(p in dicho for p in oido) / len(oido) >= 0.6

    def _procesando(self):
        """Una pausa que nadie cerró se suelta sola."""
        if self._processing and time.monotonic() - self._pausada_desde > PAUSA_MAXIMA:
            logger.warning("Voz: la respuesta no llegó; vuelvo a escuchar.")
            self.reanudar_escucha()
        return self._processing

    def _atender_llamado(self, llamado):
        """
        Le dijiste "Éter" mientras hablaba: pausa la voz y te escucha un momento.
        Devuelve lo que dijiste para procesarlo, o "" (silencio: sigue hablando; "para": se calla).
        """
        logger.info(f"Voz: '{llamado}' → pauso y escucho")
        self._pausa.set()
        if HAS_SD:
            try:
                sd.stop()
            except Exception:
                pass
        self._emitir("escuchando")
        self.recognizer.energy_threshold = self._umbral_base      # ya no suena su voz
        texto = ""
        try:
            with self.microphone as source:
                audio = self.recognizer.listen(source, timeout=ESPERA_ATENCION, phrase_time_limit=20)
            self._emitir("entendiendo")
            texto = self.transcribir(audio)
        except sr.WaitTimeoutError:
            pass
        except Exception as e:
            logger.error(f"Voz: error escuchando tras el llamado: {e}")
        if texto and (es_orden_de_parar(texto, True) or es_orden_de_parar("eter " + _normalizar(texto), True)):   # "Éter… para"
            logger.info(f"Voz: '{texto}' → me callo")
            self.detener_lectura()
            self.interrumpido.emit()
            return ""
        if texto and not es_llamado_de_atencion(texto):
            self.detener_lectura()          # lo nuevo reemplaza lo que estaba diciendo
            return texto
        logger.info("Voz: no dijiste nada más; sigo hablando")
        self._pausa.clear()
        if self._speaking:
            self._emitir("hablando")
        return ""

    @property
    def _speaking(self):
        return self.__speaking

    @_speaking.setter
    def _speaking(self, valor):
        if getattr(self, "_VoiceEngine__speaking", False) and not valor:
            self._fin_habla = time.time()
        self.__speaking = valor

    COLA_ECO = 2.5          # segundos tras hablar en que el micrófono aún puede oír su voz

    def _hay_sonido(self, hablando):
        """¿Éter habla, acaba de hablar o suena algo (música, video) por las bocinas?"""
        return (hablando or self._speaking or time.time() - self._fin_habla < self.COLA_ECO
                or self._medidor.pico() > UMBRAL_MUSICA)

    def _listen_loop(self):
        try:
            self._cargar_whisper()
            with self.microphone as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
            self._umbral_base = self.recognizer.energy_threshold
        except Exception as e:
            logger.error(f"Voz: no pude preparar el micrófono: {e}")
        estaba_hablando = False
        while self._is_listening:
            try:
                if self._procesando() and not self._speaking:
                    time.sleep(0.1)
                    continue
                hablando = self._speaking
                if estaba_hablando and not hablando:
                    # Su propia voz subió el umbral: se vuelve al del cuarto
                    self.recognizer.energy_threshold = self._umbral_base
                estaba_hablando = hablando
                with self.microphone as source:
                    audio = self.recognizer.listen(source, timeout=4, phrase_time_limit=4 if hablando else 25)
                if not self._is_listening:
                    break
                if not hablando and not self._speaking:
                    self._emitir("entendiendo")
                texto = self.transcribir(audio)
                if not hablando and not self._speaking:
                    self._emitir("escuchando")
                if not texto:
                    continue
                llamado_abierto = time.time() < self._llamado_hasta
                if not llamado_abierto and not me_hablan_por_nombre(texto) and (self.solo_por_nombre or self._hay_sonido(hablando)):
                    # Habla ella, acaba de hablar o suena música: el micrófono oye las bocinas.
                    # Sin "Éter" al principio no cuenta (ni "detente" suelto, que podría ser su voz).
                    logger.info(f"Voz: ignoré '{texto[:40]}' (hay sonido y no empezó con «Éter»)")
                    continue
                self._llamado_hasta = 0.0
                if not (hablando or self._speaking) and es_llamado_de_atencion(texto):
                    # "Éter" a secas sin que ella hable (p. ej. con música): te escucha lo que sigue
                    logger.info("Voz: 'Éter' → te escucho")
                    self._llamado_hasta = time.time() + ESPERA_ATENCION
                    self._emitir("escuchando")
                    continue
                if es_orden_de_parar(texto, tolerante=hablando or self._speaking):
                    logger.info(f"Voz: '{texto}' → me callo")
                    if self._speaking:
                        self.detener_lectura()
                    self.interrumpido.emit()
                    continue
                if (hablando or self._speaking) and es_llamado_de_atencion(texto):
                    texto = self._atender_llamado(texto)
                    if not texto:
                        continue                # no dijiste nada más: siguió hablando o ya se calló
                    logger.info(f"Voz: oí '{texto}'")
                    self.pausar_escucha()
                    self.texto_reconocido.emit(texto)
                    continue
                if (hablando or self._speaking) and _LLAMADO.match(_normalizar(texto)):
                    logger.info(f"Voz: me hablaron por mi nombre mientras hablaba: '{texto}'")
                    self.detener_lectura()      # "Éter, busca...": se calla y atiende
                    self.reanudar_escucha()
                elif self._speaking or self._procesando() or (hablando and self._es_eco(texto)):
                    # Se oyó a sí mismo, o aún responde lo anterior. Si empezaste a hablar
                    # justo cuando terminó, lo tuyo no se parece a lo que dijo: sí pasa.
                    logger.info(f"Voz: ignoré '{texto[:40]}' (hablando={hablando or self._speaking})")
                    continue
                logger.info(f"Voz: oí '{texto}'")
                self.pausar_escucha()
                self.texto_reconocido.emit(texto)
            except sr.WaitTimeoutError:
                pass
            except Exception as e:
                logger.error(f"Voz: error en la escucha: {e}")
                time.sleep(1.0)         # p. ej. micrófono ocupado: reintenta sin saturar
                self.reanudar_escucha()
            time.sleep(0.05)

    # ============================================================
    # TEXTO PARA LEER
    # ============================================================
    def _clean_text_for_tts(self, text):
        text = self._latex_a_texto(text)

        text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
        text = re.sub(r'\*(.*?)\*', r'\1', text)
        text = re.sub(r'`([^`]+)`', r'\1', text)
        text = re.sub(r'#+\s*', '', text)

        text = re.sub(r'https?://\S+', 'enlace', text)

        emoji_pattern = re.compile("["
            u"\U0001F600-\U0001F64F"
            u"\U0001F300-\U0001F5FF"
            u"\U0001F680-\U0001F6FF"
            u"\U0001F1E0-\U0001F1FF"
            u"\U00002702-\U000027B0"
            u"\U000024C2-\U0001F251"
            u"\U0001F900-\U0001F9FF"
            u"\U00002600-\U000026FF"
            "]+", flags=re.UNICODE)
        text = emoji_pattern.sub(r'', text)

        text = re.sub(r'\n+', '. ', text)
        text = re.sub(r'\.+', '.', text)
        return text.strip()

    def _latex_a_texto(self, text):
        text = re.sub(r'\$\$(.+?)\$\$', r' \1 ', text, flags=re.DOTALL)
        text = re.sub(r'\$(.+?)\$', r' \1 ', text, flags=re.DOTALL)
        text = re.sub(r'\\\[(.+?)\\\]', r' \1 ', text, flags=re.DOTALL)
        text = re.sub(r'\\\((.+?)\\\)', r' \1 ', text, flags=re.DOTALL)

        reemplazos = {
            r'\\frac\{(.+?)\}\{(.+?)\}': r'\1 sobre \2',
            r'\\sqrt\{(.+?)\}': r'raiz de \1',
            r'\\int': 'integral',
            r'\\sum': 'sumatoria',
            r'\\prod': 'producto',
            r'\\infty': 'infinito',
            r'\\partial': 'parcial',
            r'\\nabla': 'nabla',
            r'\\alpha': 'alfa',
            r'\\beta': 'beta',
            r'\\gamma': 'gamma',
            r'\\delta': 'delta',
            r'\\theta': 'theta',
            r'\\lambda': 'lambda',
            r'\\mu': 'mu',
            r'\\pi': 'pi',
            r'\\sigma': 'sigma',
            r'\\phi': 'fi',
            r'\\omega': 'omega',
            r'\\Delta': 'Delta',
            r'\\Omega': 'Omega',
            r'\\times': ' por ',
            r'\\cdot': ' por ',
            r'\\div': ' dividido entre ',
            r'\\pm': ' mas menos ',
            r'\\leq': ' menor o igual que ',
            r'\\geq': ' mayor o igual que ',
            r'\\neq': ' distinto de ',
            r'\\approx': ' aproximadamente igual a ',
            r'\\rightarrow': ' tiende a ',
            r'\\to': ' tiende a ',
            r'\\in': ' pertenece a ',
            r'\\forall': ' para todo ',
            r'\\exists': ' existe ',
            r'\\hbar': ' h barra ',
            r'\\hat\{(.+?)\}': r'\1 sombrero',
            r'\\vec\{(.+?)\}': r'vector \1',
            r'\\text\{(.+?)\}': r'\1',
            r'\\mathrm\{(.+?)\}': r'\1',
            r'\\mathbf\{(.+?)\}': r'\1',
            r'\\begin\{[^}]+\}': '',
            r'\\end\{[^}]+\}': '',
            r'\\left': '',
            r'\\right': '',
        }
        for patron, reemplazo in reemplazos.items():
            text = re.sub(patron, reemplazo, text)

        text = re.sub(r'\^\{?2\}?', ' al cuadrado ', text)
        text = re.sub(r'\^\{?3\}?', ' al cubo ', text)
        text = re.sub(r'\^\{?(\d+)\}?', r' a la \1 ', text)
        text = re.sub(r'\^\{?(.+?)\}?', r' elevado a \1 ', text)
        text = re.sub(r'_\{?(.+?)\}?', r' sub \1 ', text)

        text = re.sub(r'[{}\\]', ' ', text)
        text = re.sub(r'\s+', ' ', text)

        return text.strip()
