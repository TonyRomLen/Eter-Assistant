"""
Motor de Chat de Éter
Coordina los módulos y procesa comandos.

✅ v12.5: Modo pensamiento gestionado por ChatEngine (set_modo/_modo_actual).
✅ v12.4: ChatEngine es QObject con señales thread-safe.
"""

import os
import re
import threading
import time
from datetime import datetime
from collections import deque

from PySide6.QtCore import QObject, Signal, QMetaObject, Qt, Q_ARG, Slot

from modules import hologramas
from modules.agente import Agente
from modules.agente.autocodigo import Autocodigo
from modules.agente.herramientas import RAIZ, abrir_en_vscode
from modules.file_search import FileSearch
from modules.interaccion import Interaccion
from modules.web_search import WebSearch
from modules.system_control import SystemControl
from modules.memory_db import MemoryDB
from modules.window_manager import WindowManager
from modules.vision import contexto as contexto_vision
from modules.vision.vision_controller import VisionController

from core import intent_router
from core.context_analyzer import AnalizadorContexto
from core.learning_engine import LearningEngine
from core.personality_engine import PersonalityEngine
from core.conversation_engine import ConversationEngine
from core.latex_engine import latex_engine
from core.smart_responder import ALCANCE, SmartResponder
from core.ollama_service import MODELOS_DEFECTO, USOS, OllamaMode, ollama_service

from utils.logger import logger


LARGO = {
    OllamaMode.RAPIDO: "De 3 a 5 frases, con los datos más importantes.",
    OllamaMode.INTELIGENTE: "De 2 a 4 párrafos: qué es, cómo funciona y sus datos clave.",
    OllamaMode.PROFUNDO: "Respuesta extensa con secciones (### Título), cifras, contexto y contradicciones entre fuentes.",
}


class ChatEngine(QObject):
    """
    Motor principal de chat.
    - QObject con señales para comunicarse con la UI (thread-safe).
    - Gestiona el modo de pensamiento actual (RÁPIDO/INTELIGENTE/PROFUNDO).
    """

    # Señales para comunicar a la UI (thread-safe)
    signal_mensaje = Signal(str, str)       # texto, sender
    signal_thinking_on = Signal()
    signal_thinking_off = Signal()
    signal_status = Signal(str)             # status ("conectado", "procesando", ...)
    signal_estado = Signal(str)             # "actuando" mientras usa el mouse, "" al terminar
    signal_pulso = Signal(int, int)         # dónde hizo clic (píxeles de pantalla): efecto visual
    signal_modo = Signal()                  # cambió el modo de pensamiento o la charla

    def __init__(self, parent_window=None):
        super().__init__()
        self.parent_window = parent_window
        self.voice_engine = None
        self.memoria = deque(maxlen=50)

        # ✅ Modo de pensamiento actual (fuente de verdad)
        self.modo_actual_cache = OllamaMode.INTELIGENTE
        self._modo_previo = OllamaMode.INTELIGENTE  # al que se vuelve al salir de CODIGO

        # 1. MemoryDB PRIMERO (fuente única de verdad)
        self.db = MemoryDB()

        # 2. Módulos base
        self.file_search = FileSearch()
        self.interaccion = Interaccion(pulso=self.signal_pulso.emit)
        self.web_search = WebSearch()
        self.system = SystemControl()
        self.window_manager = WindowManager()
        self.vision = VisionController(parent_window=parent_window)

        # 3. Motores del core con inyección de dependencias
        self.learning_engine = LearningEngine(db=self.db)
        self.personality = PersonalityEngine()

        # 4. SmartResponder con TODAS las dependencias inyectadas
        self.smart_responder = SmartResponder(
            personality_engine=self.personality,
            learning_engine=self.learning_engine,
            db=self.db
        )
        self.smart_responder.chat_engine = self

        # 5. ConversationEngine (Ollama) con personalidad inyectada
        self.conversation = ConversationEngine(personality_engine=self.personality)
        self.modo_charla = False
        self.agente = self._crear_agente()

        # Continuidad: tema sacado de los <h1> de las páginas leídas
        self.contexto = AnalizadorContexto()

        # Estado del lector de pantalla
        self.lector_pantalla_activo = False
        self.lector_ventana_titulo = None

        self.context = {
            "last_search": None,
            "last_command": None,
            "current_path": os.path.expanduser("~"),
            "tema_actual": None,
            "entidad_actual": None,
            "estado_entidad": None,
            "ultima_pregunta": None
        }

        self._conectar_senales_ui()

        logger.info("ChatEngine (v12.5 - set_modo) inicializado")

    def _conectar_senales_ui(self):
        """Conecta las señales con los métodos de la UI (si están disponibles)."""
        if not self.parent_window:
            logger.warning("ChatEngine: parent_window no disponible, no se conectan señales")
            return

        try:
            if hasattr(self.parent_window, 'add_message'):
                self.signal_mensaje.connect(self.parent_window.add_message)
                logger.info("ChatEngine: signal_mensaje → ChatWindow.add_message")
            if hasattr(self.parent_window, 'thinking_bar'):
                self.signal_thinking_on.connect(self.parent_window.thinking_bar.activar)
                self.signal_thinking_off.connect(self.parent_window.thinking_bar.desactivar)
                logger.info("ChatEngine: señales thinking → ThinkingBar")
            if hasattr(self.parent_window, 'set_status'):
                self.signal_status.connect(self.parent_window.set_status)
                logger.info("ChatEngine: signal_status → ChatWindow.set_status")
        except Exception as e:
            logger.error(f"ChatEngine: error conectando señales: {e}")

    # ============================================================
    # MODO DE PENSAMIENTO
    # ============================================================
    def set_modo(self, modo: OllamaMode):
        """Establece el modo de pensamiento actual."""
        if modo == self.modo_actual_cache:
            return
        if modo == OllamaMode.CODIGO:
            self._modo_previo = self.modo_actual_cache
            if self.modo_charla:
                self.toggle_modo_charla(False)
        self.modo_actual_cache = modo
        logger.info(f"🎛️ Modo de pensamiento cambiado a: {modo.name}")
        self.signal_modo.emit()

    def _modo_busqueda(self) -> OllamaMode:
        """Nivel para buscar en la web (el modo código no tiene uno propio)."""
        modo = self.modo_actual_cache
        return self._modo_previo if modo == OllamaMode.CODIGO else modo

    def _cambiar_modo_por_texto(self, nombre):
        if nombre == "charla":
            if self.modo_charla:
                return "💬 Ya estamos en modo charla."
            return self.toggle_modo_charla(True)

        if nombre in ("comandos", "salir_codigo"):
            if self._modo_actual() == OllamaMode.CODIGO:
                self.set_modo(self._modo_previo)
                return "🔍 Salí del modo código. Vuelvo a buscar y resumir."
            if nombre == "comandos" and self.modo_charla:
                return self.toggle_modo_charla(False)
            return "💬 Ya estamos en modo comandos."

        modo = OllamaMode[nombre.upper()]
        self.set_modo(modo)
        if modo == OllamaMode.CODIGO:
            return ("💻 **Modo código activado.** Responde Qwen Coder, sin buscar en la web.\n"
                    "Pega tu código o dime qué programar. Para salir: `modo comandos`.")
        return f"🎛️ Modo **{nombre.replace('rapido', 'rápido')}**: {ALCANCE[modo][0]} páginas por búsqueda."

    def get_modo(self) -> OllamaMode:
        """Devuelve el modo actual."""
        return self.modo_actual_cache

    def _modo_actual(self) -> OllamaMode:
        """Alias interno de get_modo()."""
        return self.modo_actual_cache

    # ============================================================
    # UTILIDAD: emitir señales (thread-safe, no usar QTimer)
    # ============================================================
    def _enviar_al_chat(self, texto, sender="eter"):
        """Emite señal para enviar mensaje al chat (thread-safe)."""
        logger.info(f"🔔 ChatEngine._enviar_al_chat: emitiendo señal (sender={sender}, len={len(texto)})")
        try:
            self.signal_mensaje.emit(texto, sender)
        except Exception as e:
            logger.error(f"Error emitiendo signal_mensaje: {e}")

    def _activar_thinking(self):
        """Emite señal para activar thinking (thread-safe)."""
        try:
            self.signal_thinking_on.emit()
        except Exception as e:
            logger.error(f"Error emitiendo signal_thinking_on: {e}")

    def _desactivar_thinking(self):
        """Emite señal para desactivar thinking (thread-safe)."""
        try:
            self.signal_thinking_off.emit()
            self.signal_status.emit("conectado")
        except Exception as e:
            logger.error(f"Error emitiendo signal_thinking_off: {e}")

    # ============================================================
    # HOLOGRAMAS (cámara, gestos y figuras por voz)
    # ============================================================
    def _comando_holograma(self, text, en_codigo=False):
        ventana = getattr(self.parent_window, "hologramas", None)
        if ventana is None:
            return None
        abierto = ventana.activo()
        if en_codigo and not abierto:
            return None
        orden = hologramas.interpretar(text, abierto)
        if orden is None:
            return None
        logger.info(f"🔷 Hologramas: {orden} ← '{text[:80]}'")
        ventana.consultar, ventana.prestar_gpu = self._consultar, ollama_service.prestar_gpu
        if orden["orden"] == "cerrar":
            ventana.close()
            return "🔷 Hologramas cerrados, cámara apagada."
        if orden["orden"] == "camara":
            ventana.set_camara(orden["ver"])
            if not orden["ver"]:
                return "📷 Modo cámara apagado: vuelven los gestos y los letreros."
        if orden["orden"] in ("abrir", "camara") or not abierto:
            try:
                ventana.abrir()
            except Exception as e:
                logger.exception(f"Hologramas: {e}")
                return f"❌ No pude abrir los hologramas: {e}"
            if orden["orden"] == "camara" or (ventana.camara and orden["orden"] == "abrir" and not abierto):
                return "📷 Modo cámara listo: imagen limpia y todo por voz. Prueba «ponme el casco» o «crea un cubo»."
            if orden["orden"] == "abrir":
                return ("🔷 Hologramas encendidos; mira a la cámara un segundo. Di «Éter, crea un cubo»."
                        if not abierto else "🔷 Ya están abiertos.")
        return ventana.ordenar(orden)

    # ============================================================
    # MODO CHARLA (legacy)
    # ============================================================
    def toggle_modo_charla(self, activo=None):
        if activo is None:
            self.modo_charla = not self.modo_charla
        else:
            self.modo_charla = activo

        if self.modo_charla:
            if not self.conversation.ollama_disponible:
                self.conversation.ollama_disponible = self.conversation._check_ollama()
                if not self.conversation.ollama_disponible:
                    self.modo_charla = False
                    return ("⚠️ Ollama no está corriendo.\n\n"
                            "Inicialo con `ollama serve` en una terminal, o abre la app de Ollama.")
            self.conversation.activar()
            if self._modo_actual() == OllamaMode.CODIGO:
                self.set_modo(self._modo_previo)
            self.signal_modo.emit()
            return "💬 Modo charla ACTIVADO. Ahora podemos conversar de verdad, bro."
        else:
            self.conversation.desactivar()
            self.conversation.limpiar_historial()
            self.signal_modo.emit()
            return "💬 Modo charla DESACTIVADO. Vuelvo al modo comandos."

    # ============================================================
    # PROCESAMIENTO PRINCIPAL
    # ============================================================
    def process_command(self, text, deep_mode=False):
        text = text.strip()
        if not text:
            return "¿En qué puedo ayudarte?"

        self.context["last_command"] = text
        text_lower = text.lower()

        # ============================================================
        # COMANDOS EXPLÍCITOS (antes que cualquier frase suelta u Ollama)
        # ============================================================
        if self.agente.activo:
            if re.fullmatch(r"(?:eter )?(?:para|parale|detente|cancela|cancelalo|alto|basta|ya no)(?: (?:el|ese|la|esa) (?:encargo|tarea))?",
                            intent_router.normalizar(intent_router.limpiar(text)).strip(" .!")):
                self.agente.cancelar()
                return "🛑 Va, paro en cuanto acabe este paso."
            if self.agente.esperando:       # contestó lo que le pregunté
                self.agente.responder(text)
                return None
        mejora = intent_router.orden_mejora(text)
        if mejora:
            return self._handle_mejora(*mejora)
        juego = intent_router.orden_juego(text)
        if juego and getattr(self.parent_window, "juego", None) is not None:
            modo_juego = self.parent_window.juego
            return modo_juego.activar(juego) if juego["orden"] == "poner" else modo_juego.desactivar()
        nombre_modo = intent_router.detectar_modo(text)
        if nombre_modo:
            return self._cambiar_modo_por_texto(nombre_modo)

        en_codigo = self._modo_actual() == OllamaMode.CODIGO
        respuesta = self._comando_holograma(text, en_codigo)    # antes que música y clics: «pon un cubo», «cierra…»
        if respuesta:
            return respuesta
        if intent_router.es_encargo(text, estricto=en_codigo):
            return self._handle_encargo(text)
        # Modo ayudante (sin charla): "cierra / presiona / toca / abre / pícale X" es usar el mouse
        if not self.modo_charla and not en_codigo and intent_router.es_tarea_por_pasos(text):
            logger.info(f"🎯 Ayudante → tarea por pasos ← '{text[:120]}'")
            return self._handle_interaccion(text, tarea=True)
        if not self.modo_charla and not en_codigo and intent_router.es_clic_directo(text):
            logger.info(f"🎯 Ayudante → clic directo ← '{text[:120]}'")
            return self._ejecutar_intencion("interactuar", text)
        comando = intent_router.detectar_comando(text)
        if comando and not (en_codigo and intent_router.es_programacion(text, comando)):
            logger.info(f"🎯 Comando: {comando} ← '{text[:120]}'")
            return self._ejecutar_intencion(comando, text)

        # En modo código todo lo demás es para Qwen: las frases sueltas de abajo
        # ("widget", "activate", "silencio"...) aparecen a menudo al programar
        if en_codigo:
            self._responder_con_ollama(texto_original=text, modo=OllamaMode.CODIGO)
            return None

        es_pregunta = intent_router.es_pregunta(text)

        # ============================================================
        # PRESENCIA
        # ============================================================
        frase = intent_router.normalizar(intent_router.limpiar(text))
        if re.fullmatch(r"(?:(?:activa(?:r)?|activate|enciende|pon|inicia)(?: el)?(?: modo)? jarvis|modo jarvis|jarvis)", frase):
            return "__JARVIS_ON__"
        if re.fullmatch(r"(?:(?:desactiva(?:r)?|apaga|quita|sal(?:ir)? del?)(?: el)?(?: modo)? jarvis|adios jarvis"
                        r"|duermete jarvis|modo normal)", frase):
            return "__JARVIS_OFF__"
        if re.fullmatch(r"(?:modo )?ayudante|(?:activa|pon)(?: el)? modo ayudante", frase):
            if self.modo_charla:
                self.toggle_modo_charla(False)
            return ("🛠️ **Modo ayudante.** Ya no platico: busco en la web y en tus archivos, abro cosas, "
                    "cambio el volumen, acomodo ventanas y le pico a lo que me digas en tu pantalla. "
                    "Para volver a platicar: `modo charla`.")

        # ============================================================
        # MODO PROFUNDO (comando de texto)
        # ============================================================
        if not es_pregunta and any(cmd in text_lower for cmd in [
            "modo profundo", "modo profundo activado", "busca profundo",
            "busca a fondo", "modo investigación", "modo investigacion",
            "búsqueda profunda", "busqueda profunda"
        ]):
            self.set_modo(OllamaMode.PROFUNDO)
            self._enviar_al_chat("🌊 **Modo Profundo ACTIVADO.** Éter leerá 15 páginas.", "system")
            return "🌊 Modo profundo activado, bro."

        if not es_pregunta and any(cmd in text_lower for cmd in [
            "modo profundo desactivado", "busca normal",
            "modo superficial",
            "búsqueda normal", "busqueda normal"
        ]):
            self.set_modo(OllamaMode.INTELIGENTE)
            self._enviar_al_chat("🟡 **Modo Inteligente ACTIVADO.** Éter leerá 6 páginas.", "system")
            return "🟡 Modo inteligente activado, bro."

        # ============================================================
        # VOZ
        # ============================================================
        if frase in ("activa la escucha", "activa la voz", "activate", "oye", "pon atencion", "escuchame"):
            if self.voice_engine and not self.voice_engine.is_listening():
                self.voice_engine.start()
                self._enviar_al_chat("🎤 Escucha por voz **activada**", "system")
                return "🎤 Te escucho, bro."
            return "🎤 Ya estoy escuchando."

        if frase in ("deja de escuchar", "desactiva la escucha", "desactiva la voz", "silencio",
                     "ya no escuches", "duermete", "no escuches mas", "callate"):
            if self.voice_engine and self.voice_engine.is_listening():
                self.voice_engine.stop()
                self._enviar_al_chat("🎤 Escucha por voz **desactivada**", "system")
                return "🎤 Ya no escucho, bro."
            return "🎤 No estaba escuchando."

        # ============================================================
        # MODO CHARLA
        # ============================================================
        if not es_pregunta and any(cmd in text_lower for cmd in [
            "modo charla", "hablemos", "conversemos", "charla",
            "plática", "platica", "conversación libre", "conversacion libre"
        ]):
            if not self.modo_charla:
                resultado = self.toggle_modo_charla(True)
                self._enviar_al_chat(resultado, "system")
                return resultado
            return "💬 Ya estamos en modo charla."

        if not es_pregunta and any(cmd in text_lower for cmd in [
            "modo comandos", "deja de charlar", "solo comandos",
            "basta de charla", "ya no hables"
        ]):
            if self.modo_charla:
                resultado = self.toggle_modo_charla(False)
                self._enviar_al_chat(resultado, "system")
                return resultado
            return "💬 Ya estamos en modo comandos."

        # ============================================================
        # VISIÓN - LECTOR DE PANTALLA
        # ============================================================
        texto_norm = intent_router.normalizar(text)

        def menciona(frases):       # sin importar acentos
            return any(intent_router.normalizar(f) in texto_norm for f in frases)

        if menciona([
            "inicia el lector de pantalla", "activa el lector de pantalla",
            "empieza a leer la pantalla", "lector de pantalla",
            "mira mi pantalla", "analiza mi pantalla",
            "describe lo que ves", "vigila mi pantalla"
        ]):
            match_ventana = re.search(r"ventana\s+['\"]?([^'\"]{3,})['\"]?$", text_lower)
            if match_ventana and "pantalla" not in match_ventana.group(1):
                titulo = match_ventana.group(1).strip()
                self._iniciar_lector_pantalla(titulo)
                return None
            return "__OPEN_VISION_SELECTOR__"

        if menciona([
            "detén el lector de pantalla", "deten el lector de pantalla",
            "para el lector de pantalla", "deja de leer la pantalla",
            "apaga el lector de pantalla"
        ]):
            return self._detener_lector_pantalla()

        if menciona([
            "describe mi pantalla", "describe la pantalla",
            "qué hay en mi pantalla", "qué hay en la pantalla",
            "qué ves en mi pantalla", "lee mi pantalla",
            "mira la pantalla", "una foto de mi pantalla"
        ]):
            self._describir_pantalla_una_vez()
            return None

        if menciona([
            "qué ventanas hay", "lista las ventanas", "ventanas disponibles",
            "elegir ventana", "elegir ventanas", "seleccionar ventana",
            "selector de ventanas", "lista de ventanas"
        ]):
            return "__OPEN_VISION_SELECTOR__"

        if menciona([
            "carpeta de visión", "dónde guardas los informes de visión",
            "carpeta de informes visión"
        ]):
            return f"📂 Los informes de visión están en:\n`{self.vision.carpeta_salida()}`"

        # ============================================================
        # VISIÓN - X-RAY IMAGEN
        # ============================================================
        match_xray = re.search(
            r"(?:analiza|analizar|xray|x-ray|escanea|escanear)\s+(?:la\s+)?(?:imagen\s+)?['\"]?([^'\"]+\.(?:png|jpg|jpeg|bmp|webp|tif|tiff))['\"]?",
            text, re.IGNORECASE
        )
        if match_xray:
            ruta = match_xray.group(1).strip()
            if not os.path.isabs(ruta):
                ruta = os.path.abspath(ruta)
            if not os.path.exists(ruta):
                return f"❌ No encontré la imagen:\n`{ruta}`"
            return self._handle_xray(ruta)

        # ============================================================
        # VISIÓN - VIDEO
        # ============================================================
        match_video = re.search(
            r"(?:analiza|analizar|procesa|procesar)\s+(?:el\s+)?(?:video\s+)?['\"]?([^'\"]+\.(?:mp4|avi|mov|mkv|webm))['\"]?",
            text, re.IGNORECASE
        )
        if match_video:
            ruta = match_video.group(1).strip()
            if not os.path.isabs(ruta):
                ruta = os.path.abspath(ruta)
            if not os.path.exists(ruta):
                return f"❌ No encontré el video:\n`{ruta}`"
            return self._handle_video(ruta)

        # ============================================================
        # DETECCIÓN DE ENTIDAD
        # ============================================================
        entidad = self._detectar_entidad(text)
        if entidad:
            self.context["entidad_actual"] = entidad
            logger.info(f"[ENTIDAD] Detectada: '{entidad}'")

        intencion = self.learning_engine.reconocer_intencion(text)
        if intencion == "conversacion":
            tema_detectado = self.learning_engine.detectar_tema(text)
            if tema_detectado:
                self.context["tema_actual"] = tema_detectado

        return self._ejecutar_intencion(intencion, text)

    # ============================================================
    # EJECUCIÓN SEGÚN INTENCIÓN
    # ============================================================
    def _ejecutar_intencion(self, intencion, text):
        if intencion == "nombre":
            nombre = self.learning_engine.obtener_nombre_usuario()
            if nombre:
                return f"👤 ¡Entendido! Te llamaré **{nombre}** de ahora en adelante."
            else:
                return "👤 No pude entender tu nombre. ¿Podrías repetirlo?"

        elif intencion == "subir volumen":
            return self.system.volume_up()
        elif intencion == "bajar volumen":
            return self.system.volume_down()
        elif intencion == "silenciar":
            return self.system.mute()
        elif intencion == "volumen":
            match = re.search(r"(\d+)", text)
            if match:
                return self.system.set_volume(int(match.group(1)))
            else:
                vol = self.system.get_volume()
                return f"🔊 Volumen actual: {vol}%" if vol is not None else "❌ No se pudo obtener el volumen"
        elif intencion == "youtube":
            return self._handle_youtube(text)
        elif intencion == "multimedia":
            return self._handle_multimedia(text)
        elif intencion == "buscar_web":
            consulta, _ = intent_router.extraer_busqueda_web(text)
            pregunta = intent_router.parece_pregunta(text) or intent_router.es_pregunta(consulta or "")
            if not self.modo_charla and not pregunta:
                # Modo ayudante: "busca X" abre tu navegador y lo busca ahí; solo las preguntas
                # (¿qué?, ¿cómo?, ¿dónde?…) se investigan y resumen
                return self._handle_interaccion(
                    f"Abre mi navegador y busca «{consulta or text}»", tarea=True)
            return self._handle_web_search(text)
        elif intencion == "analizar_enlaces":
            return self._handle_analizar_enlaces(text)
        elif intencion == "abrir_url":
            return self._handle_open_url(text)
        elif intencion == "buscar_archivos":
            return self._handle_search(text)
        elif intencion == "interactuar":
            return self._handle_interaccion(text)
        elif intencion == "ayuda":
            return self._show_help()
        elif intencion == "limpiar":
            return "__CLEAR__"
        elif intencion == "tema oscuro":
            return "THEME_DARK"
        elif intencion == "tema éter":
            return "THEME_ETER"
        elif intencion == "modelos":
            return self._show_modelos()
        elif intencion == "cambiar_modelo":
            return self._cambiar_modelo(*intent_router.extraer_modelo(text))
        elif intencion == "contexto_vision":
            return self._set_contexto_vision(intent_router.extraer_contexto_vision(text))
        elif intencion == "comparar_modelos":
            pregunta = intent_router.extraer_comparacion(text) or self.contexto.consulta
            if not pregunta:
                return "🧠 Dime con qué comparar: `compara modelos: qué es un turbofán`."
            return self._handle_web_search(text, query=pregunta, comparar=True)
        elif intencion == "nuevo_tema":
            self.contexto.olvidar()
            return "🧭 Listo, borrón y cuenta nueva. ¿De qué hablamos?"
        elif intencion == "tema_actual":
            tema = self.contexto.tema
            return (f"🧭 Vamos en: **{tema}**. Para soltarlo: `nuevo tema`." if tema
                    else "🧭 No hay ningún tema abierto.")
        elif intencion == "navegar":
            return self._handle_path(text)
        elif intencion == "abrir_archivo":
            return self._handle_open(text)
        elif intencion == "listar_ventanas":
            return self.window_manager.formatear_lista()
        elif intencion == "listar_plantillas":
            return self._show_plantillas()
        elif intencion == "ventana":
            return self._handle_window(text)
        elif intencion == "buscar_ventana":
            return self._handle_window_search(text)

        # SIN INTENCIÓN: en modo charla conversa Ollama; si no, buscar y resumir
        elif self.juego and intent_router.pregunta_de_datos(text):
            # De memoria, los modelos locales se inventan las recetas y los datos de los juegos
            return self._handle_web_search(text, query=self._con_juego(intent_router.limpiar(text)))
        elif self.modo_charla:
            self._responder_con_ollama(texto_original=text)
            return None
        elif intent_router.es_saludo(text):
            return ("👋 Aquí ando, bro. Pregúntame algo y lo investigo, "
                    "o escribe `modo charla` si quieres platicar.")
        elif intent_router.parece_pregunta(text):
            return self._handle_web_search(text, query=intent_router.limpiar(text))
        else:
            # Modo ayudante: solo se investiga lo que es pregunta (¿qué?, ¿cómo?, ¿dónde?…).
            # Así una frase suelta (o la letra de la canción que oyó el micrófono) no dispara búsquedas.
            return ("🛠️ No entendí qué hago con eso. Pídeme algo (`abre…`, `busca…`, `pícale a…`, `pon…`) "
                    "o pregúntame con ¿qué?, ¿cómo?, ¿dónde?… y lo investigo.")

    # ============================================================
    # MODO JUEGO (la ventana y OBS están en ui/modo_juego.py)
    # ============================================================
    juego = False

    def set_juego(self, activo):
        self.juego = self.conversation.juego = activo
        navegador = self.smart_responder.navegador
        navegador.discreto = activo
        if activo:
            navegador.preparar()

    def _con_juego(self, pregunta):
        """'cómo hago una mesa de encantamientos' -> '… Minecraft', si es lo que tienes en pantalla."""
        from ui.modo_juego import juego_en_pantalla
        nombre = juego_en_pantalla()
        return pregunta if not nombre or nombre.lower() in pregunta.lower() else f"{pregunta} {nombre}"

    # ============================================================
    # VISIÓN
    # ============================================================
    def _iniciar_lector_pantalla(self, titulo_ventana):
        if self.vision.lector_activo():
            self.vision.detener_lector_pantalla()

        def _on_captura(datos):
            if datos is None:
                self._enviar_al_chat("🎥 La ventana se cerró: detuve el lector de pantalla.", "system")
                self.lector_pantalla_activo = False
                return
            self._explicar_vision(
                datos, "Son datos de mi pantalla. Di en 2 o 3 frases qué estoy haciendo "
                "y avísame si hay un error o algo importante.",
                al_terminar=self.vision.lector_listo,
                vigente=self.vision.lector_activo,
            )

        msg = self.vision.iniciar_lector_pantalla(titulo_ventana, _on_captura)
        self._enviar_al_chat(msg, "system")
        self._desactivar_thinking()
        self.lector_pantalla_activo = self.vision.lector_activo()
        self.lector_ventana_titulo = titulo_ventana or "Pantalla completa"

    def vigilar_cambios_grandes(self):
        """Modo JARVIS: toda la pantalla, sin describir al empezar; solo si cambia más del 95 %."""
        def _on_captura(datos):
            if datos is None:
                return
            self._explicar_vision(
                datos, "Mi pantalla cambió casi por completo. Di en 1 o 2 frases qué hay ahora "
                "y si hay algo importante.",
                al_terminar=self.vision.lector_listo,
                vigente=self.vision.lector_activo,
            )

        if self.vision.lector_activo():
            self.vision.detener_lector_pantalla()
        msg = self.vision.iniciar_lector_pantalla(None, _on_captura, umbral=0.95, describir_al_empezar=False)
        self.lector_pantalla_activo = self.vision.lector_activo()
        self.lector_ventana_titulo = "Pantalla completa" if self.lector_pantalla_activo else None
        return self.lector_pantalla_activo or msg

    def _detener_lector_pantalla(self):
        self.lector_pantalla_activo = False
        self.lector_ventana_titulo = None
        return self.vision.detener_lector_pantalla()

    def _describir_pantalla_una_vez(self):
        self._activar_thinking()
        self._enviar_al_chat("👁️ Capturando pantalla...", "system")

        def _capturar():
            try:
                datos = self.vision.describir_pantalla_una_vez()
            except Exception as e:
                logger.error(f"Captura de pantalla: {type(e).__name__}: {e}")
                datos = None
            if datos is None:
                self._enviar_al_chat("❌ No pude capturar la pantalla.", "eter")
                self._desactivar_thinking()
                return
            self._explicar_vision(
                datos, "Son datos de mi pantalla ahora mismo. Explica qué aplicación o página "
                "parece, qué contenido tiene y qué es lo importante.")

        threading.Thread(target=_capturar, daemon=True).start()

    def _explicar_vision(self, analisis, tarea, nombrar=None, video=False, al_terminar=None, vigente=None):
        """
        Explica lo que midieron los algoritmos de visión. Con la capa de contexto, un
        modelo que ve la imagen dice además qué es cada figura; si está apagada o
        falla, se redacta solo con los datos.
        nombrar: función({número: qué es}) -> lista de figuras ya con su nombre.
        vigente: si devuelve False al llegar la respuesta, ya no interesa.
        """
        self._activar_thinking()

        def _mostrar(texto):
            if vigente is None or vigente():
                self._enviar_al_chat("👁️ " + texto, "eter")
                if self.modo_charla:    # para poder seguir platicando de la imagen
                    self.conversation.recordar("(Te mostré una imagen)", texto)
            self._desactivar_thinking()
            if al_terminar:
                al_terminar()

        modelo = ollama_service.modelos["vision"]
        if not modelo or not analisis.imagenes or "vision" not in ollama_service.capacidades(modelo):
            self._redactar_datos(analisis.datos, tarea, _mostrar)
            return

        def _on_contexto(respuesta):
            try:
                escena, comentario, nombres = contexto_vision.leer_respuesta(respuesta, analisis.numeros)
                texto = f"{escena}\n\n{comentario}".strip()
                if nombres and nombrar:
                    texto += f"\n\n**Tus figuras, con nombre:**\n```\n{nombrar(nombres)}\n```"
            except (ValueError, AttributeError, TypeError) as e:
                logger.warning(f"Contexto de visión inservible: {e}")
                self._redactar_datos(analisis.datos, tarea, _mostrar)
                return
            _mostrar(texto)

        def _on_error(error):
            logger.warning(f"Contexto de visión: {error}")
            self._redactar_datos(analisis.datos, tarea, _mostrar)

        instrucciones, formato = contexto_vision.pedido(analisis, tarea, video)
        ollama_service.encolar(
            prompt=instrucciones,
            callback_exito=_on_contexto,
            callback_error=_on_error,
            modo=OllamaMode.VISION,
            modelo=modelo,
            system_prompt=contexto_vision.SISTEMA,
            contexto_extra=f"DATOS MEDIDOS:\n-----\n{analisis.datos[:5000]}\n-----",
            imagenes=analisis.imagenes,
            formato=formato,
            etiqueta="contexto_vision",
        )

    def _redactar_datos(self, datos, tarea, mostrar):
        """Pone los datos en palabras sin ver la imagen; sin Ollama, los muestra tal cual."""
        datos = datos[:7000]
        self.conversation.responder_async(
            tarea,
            callback_exito=mostrar,
            callback_error=lambda error: mostrar(f"Esto es lo que detecté:\n```\n{datos}\n```"),
            contexto_extra=f"DATOS MEDIDOS:\n-----\n{datos}\n-----",
            guardar_en_historial=False,
            modo=OllamaMode.VISION,
        )

    def contexto_vision_activo(self):
        return bool(ollama_service.modelos["vision"])

    def _set_contexto_vision(self, activo):
        ollama_service.cambiar_modelo("vision", MODELOS_DEFECTO["vision"] if activo else "")
        if not activo:
            return "👁️ Contexto **apagado**: la visión usa solo tus algoritmos."
        modelo = ollama_service.modelos["vision"]
        if "vision" not in ollama_service.capacidades(modelo):
            return f"⚠️ Contexto activado, pero `{modelo}` no está disponible. Mientras, uso solo tus algoritmos."
        return f"👁️ Contexto **activado**: tus algoritmos detectan y miden, y `{modelo}` dice qué es cada figura."

    # ============================================================
    # RESPONDER CON OLLAMA (método unificado)
    # ============================================================
    def _responder_con_ollama(self, text=None, texto_original=None, contexto_extra="", modo=None, respaldo="", pregunta=""):
        """
        respaldo: resultado de una búsqueda. Si viene, la respuesta no usa ni
        guarda historial, y si Ollama falla se muestra ese texto tal cual.
        pregunta: lo que se buscó, para recordarlo junto con la respuesta.
        """
        self._activar_thinking()

        if not self.conversation.ollama_disponible:
            self.conversation.ollama_disponible = self.conversation._check_ollama()

        if not self.conversation.ollama_disponible:
            self._enviar_al_chat(
                "⚠️ Ollama no está corriendo. Inicia Ollama con `ollama serve`."
                + (f"\n\n{respaldo}" if respaldo else ""),
                "eter"
            )
            self._desactivar_thinking()
            return

        prompt = texto_original if texto_original else text
        if not prompt:
            logger.error("_responder_con_ollama: sin texto para enviar")
            self._desactivar_thinking()
            return

        modo_usado = modo if modo is not None else self._modo_actual()

        es_codigo = modo_usado == OllamaMode.CODIGO
        contexto_completo = contexto_extra
        if not es_codigo and not respaldo:
            contexto_completo += self.contexto.para_modelo()
        if not es_codigo and self.context.get("tema_actual"):
            contexto_completo += f"\nTema actual: {self.context['tema_actual']}. "
        if not es_codigo and self.context.get("entidad_actual"):
            contexto_completo += f"\nEntidad mencionada: {self.context['entidad_actual']}. "

        def _on_exito(respuesta):
            if pregunta:
                self.contexto.recordar_respuesta(pregunta, respuesta)
            if not es_codigo and latex_engine.es_texto_cientifico(respuesta):
                respuesta = latex_engine.convertir_a_latex(respuesta)
            self._enviar_al_chat(respuesta, "eter")
            self._desactivar_thinking()

        def _on_error(error):
            self._enviar_al_chat(
                f"Mira bro, algo falló: {error}" + (f"\n\nEsto encontré:\n\n{respaldo}" if respaldo else ""),
                "eter")
            self._desactivar_thinking()

        self.conversation.responder_async(
            texto_usuario=prompt,
            callback_exito=_on_exito,
            callback_error=_on_error,
            contexto_extra=contexto_completo,
            guardar_en_historial=not respaldo,
            modo=modo_usado,
            # Con datos en la mano, menos creatividad
            temperatura=0.4 if respaldo else None,
        )

    # ============================================================
    # MODELOS
    # ============================================================
    def _show_modelos(self):
        instalados = ollama_service.listar_modelos()
        if not instalados:
            return "⚠️ No pude consultar los modelos. ¿Está corriendo Ollama?"
        lineas = []
        for m in instalados:
            activo = ", ".join(USOS[r] for r, x in ollama_service.modelos.items() if x == m)
            lineas.append(f"• `{m}`" + (f" ← **{activo}**" if activo else ""))
        return ("🧠 **Modelos instalados**\n\n" + "\n".join(lineas)
                + "\n\nCambiar: `usa el modelo qwen3.5` / `usa el modelo X para código` / `... para visión` / "
                "`... para el modo profundo` / `... para encargos` / `... para música` / `... para relevo`"
                "\nProbar: `compara modelos: [pregunta]`")

    def _cambiar_modelo(self, nombre, rol):
        instalados = ollama_service.listar_modelos()
        exactos = [m for m in instalados if m.lower() in (nombre, f"{nombre}:latest")]
        opciones = exactos or [m for m in instalados if nombre in m.lower()]
        if not opciones:
            return (f"❌ No tienes `{nombre}`. Instalados: " + ", ".join(f"`{m}`" for m in instalados)
                    if instalados else "⚠️ No pude consultar los modelos. ¿Está corriendo Ollama?")
        if len(opciones) > 1:
            return "🧠 ¿Cuál de estos? " + ", ".join(f"`{m}`" for m in opciones)
        if rol in ("vision", "musica") and "vision" not in ollama_service.capacidades(opciones[0]):
            return f"❌ `{opciones[0]}` no puede ver imágenes."
        ollama_service.cambiar_modelo(rol, opciones[0])
        return f"🧠 Ahora uso **{opciones[0]}** para {USOS[rol]}. La primera respuesta tarda más, mientras carga."

    def _comparar_modelos(self, pedido, contexto, modo):
        """La misma pregunta y los mismos datos para cada modelo, uno tras otro."""
        modelos = [m for m in ollama_service.listar_modelos()
                   if "insert" not in ollama_service.capacidades(m)]     # los de código no resumen
        if not modelos:
            self._enviar_al_chat("⚠️ No pude consultar los modelos. ¿Está corriendo Ollama?", "eter")
            self._desactivar_thinking()
            return
        self._enviar_al_chat(
            "🧠 Comparando " + ", ".join(f"**{m}**" for m in modelos) + " con los mismos datos...", "system")
        inicio = [time.monotonic()]

        def _recibir(modelo):
            def _cb(texto):
                ahora = time.monotonic()
                self._enviar_al_chat(
                    f"🧠 **{modelo}** ({ahora - inicio[0]:.0f} s, incluye cargarlo)\n\n{texto}", "eter")
                inicio[0] = ahora
                if modelo == modelos[-1]:
                    self._desactivar_thinking()
            return _cb

        for m in modelos:
            self.conversation.responder_async(
                pedido, callback_exito=_recibir(m), callback_error=_recibir(m),
                contexto_extra=contexto, guardar_en_historial=False,
                modo=modo, modelo=m, temperatura=0.4)

    # ============================================================
    # IMAGEN / VIDEO
    # ============================================================
    def _handle_xray(self, ruta):
        self._activar_thinking()
        self._enviar_al_chat(f"🔬 Analizando imagen: `{ruta}`", "system")

        def _on_analisis(datos, txt, png):
            if datos is None:
                self._enviar_al_chat(f"❌ {txt}", "eter")
                self._desactivar_thinking()
                return
            self._enviar_al_chat(
                f"🔬 **Análisis X-Ray**\n```\n{datos.datos}\n```\n📄 `{txt}`" + (f"\n🖼️ `{png}`" if png else ""), "system")
            self._explicar_vision(datos, "Explica qué muestra esta imagen.",
                                  nombrar=self.vision.contexto_imagen)

        self.vision.analizar_imagen(ruta, _on_analisis)
        return None

    def _handle_video(self, ruta):
        if self.vision.video_en_proceso():
            return "🎬 Todavía estoy con el video anterior. Dame un momento."
        self._activar_thinking()
        self._enviar_al_chat(f"🎬 Analizando video: `{ruta}`", "system")

        def _on_analisis(datos, txt, mp4):
            self.signal_status.emit("conectado")
            if datos is None:
                self._enviar_al_chat(f"❌ {txt}", "eter")
                self._desactivar_thinking()
                return
            self._enviar_al_chat(
                f"🎬 **Movimiento y profundidad**\n{datos.datos}\n📄 `{txt}`\n🎞️ `{mp4}`", "system")
            self._explicar_vision(
                datos, "Son los objetos seguidos en un video. Cuenta qué pasa: qué se mueve, hacia dónde, "
                "qué se acerca o se aleja (Z) y qué hace la cámara.",
                nombrar=self.vision.contexto_video, video=True)

        self.vision.analizar_video(
            ruta, _on_analisis,
            progreso_callback=lambda n, total: self.signal_status.emit(
                f"◉ Procesando video... {int(n / max(total, 1) * 100)}%"))
        return None

    # ============================================================
    # MANEJADORES (YOUTUBE, WEB, ETC.)
    # ============================================================
    def _handle_multimedia(self, text):
        """Tecla multimedia de Windows: la entienden YouTube en el navegador, Spotify y casi cualquier reproductor."""
        import ctypes
        accion = intent_router.multimedia(text) or "pausa"
        tecla = {"pausa": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}[accion]   # VK_MEDIA_*
        ctypes.windll.user32.keybd_event(tecla, 0, 0, 0)
        ctypes.windll.user32.keybd_event(tecla, 0, 2, 0)                   # KEYEVENTF_KEYUP
        return {"pausa": "⏯️ Pausa / play.", "siguiente": "⏭️ Siguiente.", "anterior": "⏮️ Anterior."}[accion]

    def _handle_youtube(self, text):
        query = intent_router.extraer_youtube(text)
        if not query:
            return "❌ ¿Qué quieres buscar en YouTube?"
        return self._handle_interaccion(text, musica=query)

    def _handle_web_search(self, text, query=None, comparar=False):
        """
        Busca, compara y resume. `query` evita interpretar `text` como comando.
        comparar: en vez de un resumen, uno por cada modelo instalado.
        """
        motor = None
        if query is None:
            query, motor = intent_router.extraer_busqueda_web(text)
        if not query:
            return "🔍 ¿Qué quieres buscar en la web?"
        # "¿y cuánto cuesta?" -> "cuánto cuesta F-22 Raptor"
        original = query
        resuelta = self.contexto.resolver(query)
        query, sigue = resuelta.consulta, resuelta.seguimiento
        self.context["ultima_busqueda"] = query

        # Motor explícito ("en google"): abrirlo en el navegador del usuario
        if motor:
            return self.web_search.search(query, engine=motor)

        modo = OllamaMode.RAPIDO if self.juego else self._modo_busqueda()
        # La búsqueda es un tema nuevo: no arrastrar el contexto anterior
        self.context["entidad_actual"] = None
        self.context["tema_actual"] = None

        self._activar_thinking()
        self._enviar_al_chat(
            f"🔍 **Buscando:** {query}\n"
            + (f"🧭 Siguiendo con **{self.contexto.tema}** (`nuevo tema` para soltarlo)\n"
               if sigue and query != original else "") +
            f"🎛️ Modo {modo.name.capitalize().replace('Rapido', 'Rápido')}: "
            f"{ALCANCE[modo][0]} páginas", "system")

        def _on_info_recolectada(info_cruda):
            if not info_cruda or len(info_cruda.strip()) < 50:
                # Sin datos, Ollama solo podría inventar: abrir el navegador
                logger.warning("SmartResponder: sin info → búsqueda en navegador")
                if self.juego:          # abrir el navegador te sacaría de la partida
                    self._enviar_al_chat(f"No pude averiguarlo. {self.smart_responder.ultimo_error}".strip(), "eter")
                    self._desactivar_thinking()
                    return
                self._enviar_al_chat(
                    f"⚠️ {self.smart_responder.ultimo_error or 'No encontré información útil en la web.'}\n"
                    + self.web_search.search(query, engine="google")
                    + "\n💡 Copia los enlaces que te gusten y escribe `analiza` seguido de ellos.",
                    "eter"
                )
                self._desactivar_thinking()
                return

            logger.info(f"SmartResponder: info recolectada ({len(info_cruda)} chars) → Ollama")
            previo = self.contexto.para_modelo() if sigue else ""
            self.contexto.registrar(query, self.smart_responder.ultimos_titulos, sigue)
            logger.info(f"🧭 Tema: '{self.contexto.tema}' (seguimiento={sigue})")
            contexto = (
                f"{previo}\n"
                "DATOS RECOPILADOS DE BÚSQUEDA WEB "
                "(úsalos como fuente de verdad, no inventes):\n"
                "-----\n"
                f"{info_cruda}\n"
                "-----"
            )
            pedido = (f"Usando solo los datos recopilados, contesta en una o dos frases cortas, con las cantidades exactas: {query}"
                      if self.juego else f"Usando solo los datos recopilados, responde a fondo: {query}\n{LARGO[modo]}")
            if comparar:
                self._comparar_modelos(pedido, contexto, modo)
                return
            self._responder_con_ollama(
                texto_original=pedido,
                contexto_extra=contexto,
                modo=modo,
                respaldo=info_cruda,
                pregunta=query,
            )

        self.smart_responder.recolectar_info(
            query=query,
            modo=modo,
            callback=_on_info_recolectada,
        )
        return None

    def _handle_analizar_enlaces(self, text):
        urls = intent_router.extraer_urls(text)[:15]
        # Sin pregunta explícita se usa la última búsqueda web
        pregunta = (intent_router.extraer_pregunta_analisis(text)
                    or self.context.get("ultima_busqueda") or "")
        self.context["entidad_actual"] = None

        self._activar_thinking()
        tema = f" sobre _{pregunta}_" if pregunta else ""
        self._enviar_al_chat(f"🧮 **Analizando {len(urls)} página(s)**{tema}", "system")

        def _on_analisis(info):
            if not info:
                error = self.smart_responder.ultimo_error or "No encontré texto útil en esas páginas."
                self._enviar_al_chat(f"⚠️ {error}", "eter")
                self._desactivar_thinking()
                return
            self.contexto.registrar(pregunta, self.smart_responder.ultimos_titulos)
            self._responder_con_ollama(
                texto_original=(pregunta or "Resume lo más importante de estas páginas.")
                + "\n" + LARGO[self._modo_busqueda()],
                pregunta=pregunta or "resumen de las páginas",
                contexto_extra=(
                    "DATOS DE LAS PÁGINAS QUE ELIGIÓ EL USUARIO "
                    "(úsalos como fuente de verdad, no inventes):\n"
                    f"-----\n{info}\n-----"
                ),
                modo=self._modo_busqueda(),
                respaldo=info,
            )

        self.smart_responder.analizar_enlaces(urls, pregunta, _on_analisis)
        return None

    def _handle_open_url(self, text):
        url = intent_router.extraer_url(text)
        if url:
            return self.web_search.open_url(url)
        # "abre la página de X" con un sitio que no conocemos
        objetivo = intent_router.extraer_objetivo_abrir(text)
        if objetivo:
            return self.web_search.search(objetivo, engine="google")
        return "❌ ¿Qué página quieres abrir?"

    def _handle_window(self, text):
        t = intent_router.normalizar(intent_router.limpiar(text))
        for verbo, infinitivo in (("maximiza", "maximizar"), ("minimiza", "minimizar"), ("cierra", "cerrar")):
            t = re.sub(rf"^{verbo}\b", infinitivo, t)
        t = re.sub(r"\b(?:la|las) (?=ventanas?\b)", "", t)
        t = re.sub(r"^minimizar (?:todas (?:las )?ventanas|ventanas)$", "minimizar todas", t)

        # Comandos con número de ventana, modos y "minimizar todas"
        if re.search(r"\d", t) or t == "minimizar todas":
            return self.window_manager.procesar_comando_ventanas(t)

        if "izquierda" in t:
            return self.system.snap_window("left")
        elif "derecha" in t:
            return self.system.snap_window("right")
        elif "arriba" in t:
            return self.system.snap_window("top")
        elif "abajo" in t:
            return self.system.snap_window("bottom")
        elif t.startswith("maximizar"):
            return self.system.maximize_window()
        elif t.startswith("minimizar"):
            return self.system.minimize_window()
        return "🖥️ Dime qué ventana: escribe `ventanas` para ver los números y luego `cerrar ventana 2`."

    def _show_plantillas(self):
        return (
            "🎭 **Plantillas de ventanas:**\n\n"
            "• `modo 1 ventanas 3 y 1` — 2 ventanas 50/50\n"
            "• `modo 2 ventanas 1, 2, 3` — 3 columnas\n"
            "• `modo 3 ventanas 1, 2, 3, 4` — cuadrícula 2x2\n\n"
            "Escribe `ventanas` para ver los números."
        )

    def _handle_window_search(self, text):
        return "🚧 Búsqueda de ventanas por nombre próximamente."

    def _handle_search(self, text):
        datos = intent_router.extraer_busqueda_archivos(text)
        extensiones = datos["extensiones"]
        query = datos["query"] or datos["tipo"] or ""
        if not query and datos["dias"] is None and not datos["carpeta"]:
            return "🔍 ¿Qué archivo quieres buscar?"

        raices = None
        if datos["carpeta"]:
            carpeta = (
                self.context["current_path"] if datos["carpeta"] == "."
                else intent_router.resolver_carpeta(datos["carpeta"])
            )
            if not os.path.isdir(carpeta):
                return f"❌ No existe la carpeta: `{carpeta}`"
            raices = [carpeta]
        # Solo el tipo ("busca mis pdf"): la consulta vacía acepta cualquier nombre
        consulta = datos["query"]

        def _buscar():
            try:
                results = self.file_search.buscar(consulta, extensiones=extensiones, raices=raices,
                                                  dias=datos["dias"], max_results=50)
            except Exception as e:
                logger.error(f"Búsqueda de archivos: {e}")
                results = None
            self.context["last_search"] = results or []
            if results is None:
                texto = "❌ Algo falló buscando archivos."
            elif not results:
                texto = f"🔍 No encontré archivos que coincidan con '{query or text}'."
            else:
                texto = f"📁 Encontré **{len(results)}** archivo(s), los que más se parecen primero:\n\n"
                for i, r in enumerate(results[:10], 1):
                    texto += f"{i}. **{r.get('name')}** · {r.get('size')} · {r.get('modified')}\n   `{r.get('path')}`\n\n"
                if len(results) > 10:
                    texto += f"... y {len(results) - 10} más.\n"
                texto += "\nPara abrir uno: `abre 1`."
            self._enviar_al_chat(texto, "eter")
            self._desactivar_thinking()

        self._activar_thinking()
        threading.Thread(target=_buscar, daemon=True, name="BuscaArchivos").start()
        return None

    def _handle_interaccion(self, text, musica=None, tarea=False):
        """Usa el mouse sobre la pantalla; el modelo de visión elige qué tocar.
        musica="consulta": antes la busca en YouTube con Opera y luego le pica a un resultado.
        tarea=True: varios pasos seguidos (abrir app, entrar, escribir en la barra…), mirando cada vez."""
        modelo = ollama_service.modelos["musica"] if musica is not None else ""
        if not modelo or "vision" not in ollama_service.capacidades(modelo):
            modelo = ollama_service.modelos["vision"] or MODELOS_DEFECTO["vision"]
        tiene_vision = "vision" in ollama_service.capacidades(modelo)

        def consultar(prompt, imagenes, sistema, esquema):
            listo, caja = threading.Event(), {}
            ollama_service.encolar(
                prompt=prompt,
                callback_exito=lambda r: (caja.update(ok=r), listo.set()),
                callback_error=lambda e: (caja.update(error=e), listo.set()),
                modo=OllamaMode.VISION, modelo=modelo, system_prompt=sistema,
                imagenes=imagenes, formato=esquema, etiqueta="interaccion",
            )
            if not listo.wait(180):
                raise TimeoutError("el modelo tardó demasiado")
            if "error" in caja:
                raise RuntimeError(caja["error"])
            return caja["ok"]

        def _hacer():
            try:
                if musica is not None:
                    from modules.interaccion import musica as yt
                    if tiene_vision:
                        texto = yt.reproducir(musica, self.interaccion, consultar, estado=self.signal_estado.emit)
                    else:
                        texto = (f"🎵 Abrí la búsqueda de «{musica}» en YouTube con {yt.abrir(yt.url_busqueda(musica))}; "
                                 f"para picarle solo necesito un modelo de visión (`usa el modelo qwen3.5 para visión`).")
                elif tarea and tiene_vision:
                    texto = self.interaccion.tarea(text, consultar, estado=self.signal_estado.emit)
                elif tarea:
                    texto = "🖱️ Para hacer varios pasos en tu pantalla necesito un modelo de visión (`usa el modelo qwen3.5 para visión`)."
                else:
                    texto = self.interaccion.ejecutar(text, consultar if tiene_vision else None,
                                                      estado=self.signal_estado.emit)
            except Exception as e:
                logger.error(f"Interacción: {type(e).__name__}: {e}")
                texto = f"❌ No pude hacerlo: {e}"
            self._enviar_al_chat(texto, "eter")
            self._desactivar_thinking()

        self._activar_thinking()
        threading.Thread(target=_hacer, daemon=True, name="Interaccion").start()
        return None

    # ============================================================
    # ENCARGOS: Éter deduce los pasos
    # ============================================================
    def _consultar(self, prompt, sistema, rol="general", esquema=None, largo=None, imagenes=None):
        """
        Pregunta a un modelo y espera la respuesta. Nunca desde el hilo de la interfaz.
        rol "textos": los de un encargo; los escribe el mismo que lo planea, para no cambiar de modelo a medio camino.
        """
        quien = "planes" if rol == "textos" else rol
        modelo = ollama_service.modelos.get(quien) or MODELOS_DEFECTO[quien]
        modo = {"codigo": OllamaMode.CODIGO, "vision": OllamaMode.VISION, "planes": OllamaMode.VISION}.get(rol, OllamaMode.INTELIGENTE)
        listo, caja = threading.Event(), {}
        ollama_service.encolar(
            prompt=prompt, system_prompt=sistema, modo=modo, modelo=modelo, imagenes=imagenes, formato=esquema,
            largo=largo, etiqueta="encargo",
            callback_exito=lambda r: (caja.update(ok=r), listo.set()),
            callback_error=lambda e: (caja.update(error=e), listo.set()),
        )
        if not listo.wait(600):
            raise TimeoutError("el modelo tardó demasiado")
        if "error" in caja:
            raise RuntimeError(caja["error"])
        return caja["ok"]

    def _crear_agente(self):
        def pantalla(instruccion):
            if "vision" not in ollama_service.capacidades(ollama_service.modelos["vision"] or MODELOS_DEFECTO["vision"]):
                return "no pude: hace falta un modelo de visión"
            return self.interaccion.tarea(
                instruccion, lambda p, imagenes, sistema, esquema: self._consultar(p, sistema, "vision", esquema, imagenes=imagenes),
                estado=self.signal_estado.emit)

        def investigar(consulta):
            from core.smart_responder import RecolectorThread
            return RecolectorThread(query=consulta, modo=OllamaMode.RAPIDO, navegador=self.smart_responder.navegador)._recolectar()

        return Agente(self._consultar, self._enviar_al_chat, archivos=self.file_search, investigar=investigar, pantalla=pantalla)

    def _handle_mejora(self, accion, numero):
        """Lo que decides tú sobre las mejoras que Éter propuso a su código. El agente no puede llegar aquí."""
        auto = Autocodigo(self.agente.opciones.get("raiz", RAIZ), None)
        if accion == "lista":
            return auto.listar()
        if accion == "muestra":
            rutas = auto.rutas_para_ver(numero)
            if not rutas:
                return f"❌ No existe la mejora {numero}. Di `muestra las mejoras`."
            original, propuesta, informe = rutas
            threading.Thread(target=lambda: (abrir_en_vscode(informe), abrir_en_vscode("--diff", original, propuesta)), daemon=True).start()
            return f"🧪 Mejora {numero}: te abro el informe y la comparación en VSCode.\n📄 `{informe}`"
        try:
            return auto.decidir(accion, numero)
        except Exception as e:
            logger.error(f"Mejora {numero}: {type(e).__name__}: {e}")
            return f"❌ No pude: {e}"

    def _handle_encargo(self, text):
        if self.agente.activo:
            return "🧭 Sigo con el encargo anterior. Di `cancela` si quieres que lo deje."
        self.agente.activo = True           # desde ya: el hilo tarda un instante en arrancar
        logger.info(f"🎯 Encargo ← '{text[:120]}'")

        def _hacer():
            self._enviar_al_chat(self.agente.cumplir(text), "eter")
            self._desactivar_thinking()

        self._activar_thinking()
        threading.Thread(target=_hacer, daemon=True, name="Encargo").start()
        if self.voice_engine:               # que siga oyendo: puedes decirle "Éter, cancela" a la mitad
            self.voice_engine.reanudar_escucha()
        return None

    def _handle_path(self, text):
        match = re.search(r"cd ['\"]?([^'\"]+)['\"]?", text, re.IGNORECASE)
        if match:
            path = match.group(1)
            if path.startswith("~"):
                path = os.path.expanduser(path)
            if os.path.exists(path) and os.path.isdir(path):
                self.context["current_path"] = os.path.abspath(path)
                return f"📁 Directorio: `{self.context['current_path']}`"
            return f"❌ No existe: `{path}`"
        return f"📁 Directorio actual: `{self.context['current_path']}`"

    def _handle_open(self, text):
        objetivo = intent_router.extraer_objetivo_abrir(text)
        if not objetivo:
            return "❌ Especifica el archivo."

        # "abre 2" → resultado de la última búsqueda
        match = re.fullmatch(r"(?:n[uú]mero\s+|resultado\s+)?(\d+)", objetivo, re.IGNORECASE)
        if match and self.context.get("last_search"):
            idx = int(match.group(1)) - 1
            results = self.context["last_search"]
            if not 0 <= idx < len(results):
                return f"❌ Solo hay {len(results)} resultado(s) en la última búsqueda."
            path = results[idx].get('path')
            if path and os.path.exists(path) and self.file_search.open_file(path):
                return f"📂 Abriendo: `{path}`"
            return "❌ No se pudo abrir"

        path = os.path.expanduser(objetivo)
        if os.path.exists(path) and self.file_search.open_file(path):
            return f"📂 Abriendo: `{path}`"
        es_archivo = bool(re.search(r"\.\w{1,5}$", objetivo))

        def _abrir():
            # Solo un nombre que coincide de verdad (no una palabra suelta parecida)
            results = [r for r in self.file_search.buscar(objetivo, max_results=5, segundos=12)
                       if r.get("score", 0) >= 50]
            if results and self.file_search.open_file(results[0].get('path')):
                self._enviar_al_chat(f"📂 Abriendo: `{results[0].get('path')}`", "eter")
            elif es_archivo:
                self._enviar_al_chat(f"❌ No encontré ningún archivo llamado '{objetivo}'.", "eter")
            else:
                # No es un archivo: quizá es algo que se ve en la pantalla ("abre la papelera")
                logger.info(f"Abrir: '{objetivo}' no es un archivo; lo busco en la pantalla")
                self._handle_interaccion(text)
                return
            self._desactivar_thinking()

        self._activar_thinking()
        threading.Thread(target=_abrir, daemon=True, name="Abrir").start()
        return None

    def _detectar_entidad(self, texto):
        partes = texto.split(',')
        if len(partes) > 1:
            for parte in partes:
                if '?' in parte:
                    texto = parte.strip()
                    break
        texto_lower = texto.lower().strip()
        for nombre in ["beethoven", "mozart", "bach", "einstein", "newton", "tesla"]:
            if nombre in texto_lower:
                return nombre
        palabras = texto.split()
        for palabra in palabras:
            limpia = palabra.strip('.,;:!?()[]{}')
            if len(limpia) > 3 and limpia[0].isupper() and not limpia.isupper():
                return limpia
        return None

    def _show_help(self):
        return """
🌟 **Comandos:**

🔮 **Modo JARVIS:** `modo jarvis` / `adiós jarvis` — Minimiza el chat, escucha, charla y te avisa si la pantalla cambia más del 95 %
   • `Éter, para` / `detente` — Se calla  • `Éter` — Pausa la voz y te escucha  • `Éter ayudante` — Deja de platicar y solo hace lo que pides
🎮 **Modo juego (y OBS):** `modo juego` / `modo juego arriba a la izquierda` / `modo juego rápido` (usa la tarjeta de video) / `quita el modo juego` o Ctrl+Alt+J
🔷 **Hologramas (cámara):** `abre los hologramas` / `crea un cubo rojo` / `hazme una espada` / `arma una pistola de manera exacta` / `desármalo` / `expórtalo a STL` / `panel de música` / `pon gravedad` / `muestra las medidas` / `modo cámara` (limpios, para tu video) / `ayuda de hologramas` / `cierra los hologramas`
🧭 **Encargos (yo deduzco los pasos):** `crea un HTML y súbelo a tu carpeta de juegos` / `investiga X y guárdalo en un txt en mi escritorio` / `cancela`
🧪 **Mejorarme:** `analiza tu módulo de voz y mejóralo` / `muestra las mejoras` / `aplica la mejora 1` / `deshaz la mejora 1`
📁 **Archivos:** `archivo local V8` / `busca mis pdf de facturas` / `abre 1`
🖱️ **Pantalla:** `dale clic a Guardar` / `abre la carpeta Descargas en mi pantalla` / `escribe hola en el buscador`
❓ **Preguntas:** escríbelas tal cual; busco, comparo y resumo
💬 **Charla con Ollama:** `modo charla` / `modo comandos`
🎤 **Voz:** `activa la escucha` / `deja de escuchar`
🧭 **Seguir el tema:** pregunta `¿y cuánto cuesta?` / `tema actual` / `nuevo tema`
🧠 **Modelos:** `modelos` / `usa el modelo [nombre]` / `compara modelos: [pregunta]`
💻 **Código con Qwen:** `modo código` / `modo comandos` para salir
🎛️ **Nivel de búsqueda:** `modo rápido` (3 páginas) / `modo inteligente` (6) / `modo profundo` (15+)
🔊 **Volumen:** `subir volumen` / `bajar volumen` / `volumen 50`
▶️ **Música (YouTube en Opera, le pica a un resultado):** `pon [canción]` / `reproduce una playlist de [algo]` / `busca rolas de [artista]`
🎭 **Ventanas:** `ventanas` / `plantillas`
🌐 **Web:** `busca [término]` / `busca [término] en google` / `abre youtube` / `abre ejemplo.com`
🔬 **Visión:**
• `elegir ventana` — Selector visual
• `lector de pantalla` — Te avisa cuando algo cambia
• `describe mi pantalla` — Un vistazo
• `analiza imagen ruta.jpg` / `analiza video ruta.mp4` (o elígelos en 🧩 Módulos)
• `detén el lector de pantalla`
• `activa` / `desactiva el contexto de imágenes` — Que un modelo diga qué es cada figura que detectan tus algoritmos
• `carpeta de visión`
🧮 **Ciencia:** Pregúntame lo que sea
🧮 **Analizar páginas:** `analiza [enlaces] sobre [tema]`
🔍 **Archivos:** `busca archivo [nombre]` / `busca pdf en descargas` / `abre 1` / `abre [nombre]`
🎨 **Temas:** `tema oscuro` / `tema éter`
🛠️ **Sistema:** `limpiar` / `ayuda`
"""

    def add_to_history(self, text, sender):
        self.memoria.append({
            "rol": sender,
            "mensaje": text,
            "timestamp": datetime.now().isoformat()
        })
        if sender == "usuario":
            self.db.guardar_conversacion(
                usuario="usuario",
                mensaje=text,
                respuesta="",
                intencion="pendiente"
            )

    def iniciar_lector_con_ventana(self, titulo_ventana):
        self._iniciar_lector_pantalla(titulo_ventana)