"""
Motor de Voz de Eter
Reconocimiento de voz en tiempo real con emision de texto (senal Qt).
TTS: edge-tts (voces neuronales de Microsoft Edge, mas organicas).
"""

import threading
import time
import re
import os
import tempfile
import subprocess
import asyncio
import speech_recognition as sr

from PySide6.QtCore import QObject, Signal

from utils.logger import logger

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False
    logger.warning("edge-tts no instalado. Ejecuta: pip install edge-tts")

try:
    import pyttsx3
    HAS_PYTTSX3 = True
except ImportError:
    HAS_PYTTSX3 = False
    logger.warning("pyttsx3 no instalado. El fallback de TTS no funcionara.")


PAUSA_MAXIMA = 120.0                # segundos


class VoiceEngine(QObject):
    """Motor de voz simplificado: solo escucha, emite texto y lee."""

    texto_reconocido = Signal(str)

    VOZ_EDGE = "es-MX-DaliaNeural"
    VELOCIDAD_EDGE = "+15%"

    def __init__(self, chat_engine=None, chat_window=None):
        super().__init__()

        self.chat_engine = chat_engine
        self.chat_window = chat_window
        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone()

        self.recognizer.pause_threshold = 0.8
        self.recognizer.non_speaking_duration = 0.5
        self.recognizer.energy_threshold = 300
        self.recognizer.dynamic_energy_threshold = True

        self._is_listening = False
        self._processing = False
        self._speaking = False
        self._pausada_desde = 0.0        # para no quedarse pausada para siempre
        self._lock = threading.Lock()

        self.thread = None
        self._tts_thread = None
        self._tts_stop_event = None
        self._tts_process = None
        self._tts_tmp_path = None

        self._tts_voice_id = None
        if HAS_PYTTSX3:
            self._init_pyttsx3()

        # Cargar preferencias guardadas
        self._cargar_preferencias()

        if HAS_EDGE_TTS:
            logger.info(f"TTS principal: edge-tts (voz: {self.VOZ_EDGE})")
        else:
            logger.warning("edge-tts no disponible, usando pyttsx3 como TTS principal")

        logger.info("VoiceEngine inicializado")

    def _cargar_preferencias(self):
        """Carga voz y velocidad guardadas en SQLite."""
        try:
            from modules.memory_db import MemoryDB
            db = MemoryDB()
            voz_guardada = db.obtener_contexto("tts_voz")
            vel_guardada = db.obtener_contexto("tts_velocidad")
            if voz_guardada:
                self.VOZ_EDGE = voz_guardada
            if vel_guardada:
                self.VELOCIDAD_EDGE = vel_guardada
            logger.info(f"Voz cargada: {self.VOZ_EDGE}, velocidad: {self.VELOCIDAD_EDGE}")
        except Exception as e:
            logger.warning(f"No se pudieron cargar preferencias de voz: {e}")

    def _init_pyttsx3(self):
        try:
            engine = pyttsx3.init()
            voices = engine.getProperty('voices')
            for voice in voices:
                name_lower = voice.name.lower()
                id_lower = voice.id.lower()
                if ('spanish' in name_lower or 'espanol' in name_lower
                        or 'es-' in id_lower or 'es_' in id_lower
                        or 'spanish' in id_lower):
                    self._tts_voice_id = voice.id
                    logger.info(f"Voz pyttsx3 en espanol: {voice.name}")
                    break
            if not self._tts_voice_id and voices:
                self._tts_voice_id = voices[0].id
            del engine
        except Exception as e:
            logger.error(f"Error inicializando pyttsx3: {e}")

    def leer_respuesta(self, text):
        if not text or not text.strip():
            return

        self.detener_lectura()
        self._speaking = True
        self._tts_stop_event = threading.Event()
        stop_event = self._tts_stop_event

        if HAS_EDGE_TTS:
            self._leer_con_edge_tts(text, stop_event)
        elif HAS_PYTTSX3:
            self._leer_con_pyttsx3(text, stop_event)
        else:
            logger.error("No hay motor TTS disponible.")
            self._speaking = False

    def _leer_con_edge_tts(self, text, stop_event):
        def _speak_thread():
            tmp_path = None
            try:
                clean_text = self._clean_text_for_tts(text)
                if not clean_text.strip():
                    return

                num_palabras = len(clean_text.split())
                t_min = min(60.0, max(0.5, num_palabras * 1.0))

                logger.info(f"TTS edge: {num_palabras} palabras")

                tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
                tmp_path = tmp.name
                tmp.close()
                self._tts_tmp_path = tmp_path

                async def _generar():
                    communicate = edge_tts.Communicate(
                        clean_text,
                        self.VOZ_EDGE,
                        rate=self.VELOCIDAD_EDGE
                    )
                    await communicate.save(tmp_path)

                asyncio.run(_generar())

                if stop_event.is_set():
                    logger.info("Lectura cancelada antes de reproducir.")
                    return

                tmp_ps = tmp_path.replace("\\", "\\\\").replace("'", "''")
                ps_play = f"""
                Add-Type -AssemblyName presentationCore;
                $player = New-Object System.Windows.Media.MediaPlayer;
                $player.Open([uri]'{tmp_ps}');
                Start-Sleep -Milliseconds 300;
                $player.Play();
                while ($player.NaturalDuration.HasTimeSpan -eq $false) {{ Start-Sleep -Milliseconds 100 }};
                $duracion = $player.NaturalDuration.TimeSpan.TotalSeconds;
                Start-Sleep -Seconds $duracion;
                $player.Close();
                """

                self._tts_process = subprocess.Popen(
                    ["powershell", "-Command", ps_play],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
                self._tts_process.wait()
                self._tts_process = None

            except Exception as e:
                logger.error(f"Error en edge-tts: {e}")
                if HAS_PYTTSX3 and not stop_event.is_set():
                    logger.info("Fallback a pyttsx3 por error en edge-tts.")
                    self._leer_con_pyttsx3(text, stop_event)
                    return
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except:
                        pass
                self._tts_tmp_path = None
                if not stop_event.is_set():
                    self._speaking = False
                    logger.debug("TTS edge termino.")

        self._tts_thread = threading.Thread(target=_speak_thread, daemon=True)
        self._tts_thread.start()

    def _leer_con_pyttsx3(self, text, stop_event):
        def _speak_thread():
            engine = None
            try:
                clean_text = self._clean_text_for_tts(text)
                if not clean_text.strip():
                    return

                engine = pyttsx3.init()
                engine.setProperty('rate', 175)
                engine.setProperty('volume', 1.0)
                if self._tts_voice_id:
                    engine.setProperty('voice', self._tts_voice_id)

                engine.say(clean_text)
                engine.runAndWait()

            except Exception as e:
                logger.error(f"Error en pyttsx3: {e}")
            finally:
                try:
                    if engine is not None:
                        engine.stop()
                        del engine
                except:
                    pass
                self._speaking = False
                logger.debug("TTS pyttsx3 termino.")

        self._tts_thread = threading.Thread(target=_speak_thread, daemon=True)
        self._tts_thread.start()

    def detener_lectura(self):
        if self._tts_stop_event is not None:
            self._tts_stop_event.set()
            self._tts_stop_event = None

        if self._tts_process is not None:
            try:
                self._tts_process.terminate()
                self._tts_process.wait(timeout=1)
            except Exception as e:
                logger.debug(f"No se pudo terminar PowerShell: {e}")
            self._tts_process = None

        if self._tts_tmp_path is not None:
            try:
                os.unlink(self._tts_tmp_path)
            except:
                pass
            self._tts_tmp_path = None

        if self._tts_thread is not None and self._tts_thread.is_alive():
            self._tts_thread.join(timeout=2.0)
            self._tts_thread = None

        self._speaking = False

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

    def start(self):
        if self._is_listening:
            logger.warning("Ya se esta escuchando.")
            return

        self._is_listening = True
        self._processing = False
        self.thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.thread.start()
        logger.info("Voz: Escuchando activada")

    def stop(self):
        self._is_listening = False
        self._processing = False
        self.detener_lectura()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1)
        logger.info("Voz: Escuchando desactivada")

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

    def _ocupada(self):
        """Procesando o hablando. Una pausa que nadie cerró se suelta sola."""
        if self._processing and time.monotonic() - self._pausada_desde > PAUSA_MAXIMA:
            logger.warning("Voz: la respuesta no llegó; vuelvo a escuchar.")
            self.reanudar_escucha()
        return self._processing or self._speaking

    def _listen_loop(self):
        while self._is_listening:
            try:
                if self._ocupada():
                    time.sleep(0.1)
                    continue

                with self.microphone as source:
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.2)
                    logger.debug("Voz: Escuchando...")

                    audio = self.recognizer.listen(
                        source,
                        timeout=5,
                        phrase_time_limit=None
                    )

                # Si mientras grababa empezó a hablar Éter, se estaría oyendo a sí mismo
                if self._ocupada() or not self._is_listening:
                    continue
                try:
                    text = self.recognizer.recognize_google(audio, language="es-ES")
                    logger.info(f"Voz: Detectado: '{text}'")

                    self.pausar_escucha()
                    self.texto_reconocido.emit(text)

                except sr.UnknownValueError:
                    pass
                except sr.RequestError as e:
                    logger.error(f"Voz: Error de conexion a Google: {e}")
                    with self._lock:
                        self._processing = False

            except sr.WaitTimeoutError:
                pass
            except Exception as e:
                if "listening" not in str(e):
                    logger.error(f"Voz: Error en bucle: {e}")
                    time.sleep(1.0)         # p. ej. micrófono ocupado: reintenta sin saturar
                self.reanudar_escucha()

            time.sleep(0.1)