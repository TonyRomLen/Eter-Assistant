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

from modules.file_search import FileSearch
from modules.web_search import WebSearch
from modules.system_control import SystemControl
from modules.memory_db import MemoryDB
from modules.window_manager import WindowManager
from modules.vision.vision_controller import VisionController

from core import intent_router
from core.learning_engine import LearningEngine
from core.personality_engine import PersonalityEngine
from core.conversation_engine import ConversationEngine
from core.latex_engine import latex_engine
from core.smart_responder import ALCANCE, SmartResponder
from core.ollama_service import OllamaMode

from utils.logger import logger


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
    signal_modo = Signal()                  # cambió el modo de pensamiento o la charla

    def __init__(self, parent_window=None):
        super().__init__()
        self.parent_window = parent_window
        self.voice_engine = None
        self.memoria = deque(maxlen=50)
        self.presence_callback = None

        # ✅ Modo de pensamiento actual (fuente de verdad)
        self.modo_actual_cache = OllamaMode.INTELIGENTE
        self._modo_previo = OllamaMode.INTELIGENTE  # al que se vuelve al salir de CODIGO

        # 1. MemoryDB PRIMERO (fuente única de verdad)
        self.db = MemoryDB()

        # 2. Módulos base
        self.file_search = FileSearch()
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
        nombre_modo = intent_router.detectar_modo(text)
        if nombre_modo:
            return self._cambiar_modo_por_texto(nombre_modo)

        en_codigo = self._modo_actual() == OllamaMode.CODIGO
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
        comandos_mostrar_presencia = [
            "jarvis", "widget", "presencia", "despierta", "muéstrate",
            "muestrate", "aparece", "actívate jarvis", "activa jarvis"
        ]
        comandos_ocultar_presencia = [
            "ocúltate", "ocultate", "adiós jarvis", "adios jarvis",
            "cierra el widget", "duérmete jarvis", "duermete jarvis",
            "esconde la presencia", "oculta la presencia"
        ]

        if not es_pregunta and any(cmd in text_lower for cmd in comandos_mostrar_presencia):
            if self.presence_callback:
                self.presence_callback("¿Cómo puedo ayudarte?")
                return "🔮 Ahí estoy, bro."
            return "❌ PresenceWidget no conectado."

        if not es_pregunta and any(cmd in text_lower for cmd in comandos_ocultar_presencia):
            if self.parent_window and hasattr(self.parent_window, 'presence_widget'):
                pw = self.parent_window.presence_widget
                if pw:
                    pw.hide_presence()
                    return "🔮 Me oculto. Aquí ando si me necesitas."
            return "❌ No puedo ocultarme ahora."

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
        if not es_pregunta and any(cmd in text_lower for cmd in [
            "activa la escucha", "actívate", "activate",
            "oye", "pon atención", "pon atencion", "escúchame", "escuchame"
        ]):
            if self.voice_engine and not self.voice_engine.is_listening():
                self.voice_engine.start()
                self._enviar_al_chat("🎤 Escucha por voz **activada**", "system")
                return "🎤 Te escucho, bro."
            return "🎤 Ya estoy escuchando."

        if not es_pregunta and any(cmd in text_lower for cmd in [
            "deja de escuchar", "desactiva la escucha", "silencio",
            "ya no escuches", "duérmete", "duermete", "no escuches más",
            "no escuches mas", "cállate", "callate"
        ]):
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
        if any(cmd in text_lower for cmd in [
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

        if any(cmd in text_lower for cmd in [
            "detén el lector de pantalla", "deten el lector de pantalla",
            "para el lector de pantalla", "deja de leer la pantalla",
            "apaga el lector de pantalla"
        ]):
            return self._detener_lector_pantalla()

        if any(cmd in text_lower for cmd in [
            "describe mi pantalla", "describe la pantalla",
            "qué hay en mi pantalla", "qué hay en la pantalla",
            "mira la pantalla", "una foto de mi pantalla"
        ]):
            self._describir_pantalla_una_vez()
            return None

        if any(cmd in text_lower for cmd in [
            "qué ventanas hay", "lista las ventanas", "ventanas disponibles",
            "elegir ventana", "elegir ventanas", "seleccionar ventana",
            "selector de ventanas", "lista de ventanas"
        ]):
            return "__OPEN_VISION_SELECTOR__"

        if any(cmd in text_lower for cmd in [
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
        elif intencion == "buscar_web":
            return self._handle_web_search(text)
        elif intencion == "analizar_enlaces":
            return self._handle_analizar_enlaces(text)
        elif intencion == "abrir_url":
            return self._handle_open_url(text)
        elif intencion == "buscar_archivos":
            return self._handle_search(text)
        elif intencion == "ayuda":
            return self._show_help()
        elif intencion == "limpiar":
            return "__CLEAR__"
        elif intencion == "tema oscuro":
            return "THEME_DARK"
        elif intencion == "tema éter":
            return "THEME_ETER"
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
        elif self.modo_charla:
            self._responder_con_ollama(texto_original=text)
            return None
        elif intent_router.es_saludo(text):
            return ("👋 Aquí ando, bro. Pregúntame algo y lo investigo, "
                    "o escribe `modo charla` si quieres platicar.")
        else:
            return self._handle_web_search(text, query=intent_router.limpiar(text))

    # ============================================================
    # VISIÓN - LECTOR DE PANTALLA UNIFICADO
    # ============================================================
    def _iniciar_lector_pantalla(self, titulo_ventana):
        logger.info(f"ChatEngine._iniciar_lector_pantalla: titulo='{titulo_ventana}'")

        try:
            if self.vision.lector_activo():
                logger.info("ChatEngine: deteniendo lector previo...")
                self.vision.detener_lector_pantalla_si_activo()
        except Exception as e:
            logger.warning(f"No se pudo detener lector previo: {e}")

        def _on_descripcion(descripcion):
            logger.info(f"ChatEngine._on_descripcion: recibida descripción ({len(descripcion)} chars)")
            self._enviar_al_chat(
                "🔍 **ANÁLISIS DE PANTALLA — Por zonas**\n\n" + descripcion,
                "system"
            )
            self._procesar_descripcion_con_ollama(descripcion)

        msg = self.vision.iniciar_lector_pantalla(
            titulo_ventana=titulo_ventana,
            callback_descripcion=_on_descripcion
        )
        self._enviar_al_chat(msg, "system")
        self.lector_pantalla_activo = True
        self.lector_ventana_titulo = titulo_ventana or "Pantalla completa"

        logger.info("ChatEngine: lector iniciado con callback interno")

    def _detener_lector_pantalla(self):
        msg = self.vision.detener_lector_pantalla()
        self.lector_pantalla_activo = False
        self.lector_ventana_titulo = None
        return msg

    def _describir_pantalla_una_vez(self):
        self._activar_thinking()
        self._enviar_al_chat("👁️ Capturando pantalla...", "system")

        def _capturar():
            try:
                descripcion = self.vision.describir_pantalla_una_vez()
            except Exception as e:
                self._enviar_al_chat(f"❌ Error capturando: {e}", "eter")
                self._desactivar_thinking()
                return

            self._enviar_al_chat(
                "🔍 **ANÁLISIS DE PANTALLA — Por zonas**\n\n" + descripcion,
                "system"
            )
            self._procesar_descripcion_con_ollama(descripcion)

        hilo = threading.Thread(target=_capturar, daemon=True)
        hilo.start()

    # ============================================================
    # PROCESAMIENTO DE DESCRIPCIÓN CON OLLAMA
    # ============================================================
    def _procesar_descripcion_con_ollama(self, descripcion):
        self._activar_thinking()

        if not self.conversation.ollama_disponible:
            self.conversation.ollama_disponible = self.conversation._check_ollama()

        if not self.conversation.ollama_disponible:
            self._enviar_al_chat(
                "⚠️ Ollama no está corriendo. No puedo interpretar la pantalla.",
                "system"
            )
            self._desactivar_thinking()
            return

        prompt = (
            "El usuario tiene la siguiente descripción POR ZONAS de lo que hay en su pantalla ahora mismo "
            "(generada por visión por computadora + OCR):\n\n"
            "-----\n"
            f"{descripcion}\n"
            "-----\n\n"
            "Tu trabajo:\n"
            "1. Cuenta qué está viendo el usuario, zona por zona, en lenguaje natural.\n"
            "2. Identifica qué tipo de aplicación, web o contenido es (si puedes).\n"
            "3. Extrae TODOS los TÉRMINOS DESCONOCIDOS o conceptos que aparezcan en el texto detectado.\n"
            "4. Devuelve tu respuesta en DOS partes con este formato EXACTO:\n\n"
            "INTERPRETACIÓN:\n"
            "<tu interpretación aquí, máximo 4 párrafos>\n\n"
            "DESCONOCIDOS: término1 | término2 | término3\n\n"
            "5. Si no hay términos desconocidos, escribe 'DESCONOCIDOS: ninguno'.\n"
            "6. Habla como Éter: directo, con tuteo, sin rodeos.\n"
        )

        def _on_exito(respuesta):
            interpretacion = respuesta
            terminos = []

            match_int = re.search(r"INTERPRETACIÓN:\s*(.+?)(?=DESCONOCIDOS:|$)",
                                  respuesta, re.IGNORECASE | re.DOTALL)
            if match_int:
                interpretacion = match_int.group(1).strip()

            match_desc = re.search(r"DESCONOCIDOS:\s*(.+?)$",
                                   respuesta, re.IGNORECASE | re.DOTALL)
            if match_desc:
                lista = match_desc.group(1).strip()
                if lista.lower() not in ("ninguno", "none", ""):
                    terminos = [t.strip() for t in lista.split("|") if t.strip()]

            interpretacion = re.sub(r"\n?DESCONOCIDOS:.*$", "", interpretacion,
                                    flags=re.IGNORECASE | re.DOTALL).strip()

            if latex_engine.es_texto_cientifico(interpretacion):
                interpretacion = latex_engine.convertir_a_latex(interpretacion)

            if interpretacion:
                self._enviar_al_chat(
                    "🧠 **INTERPRETACIÓN**\n\n" + interpretacion,
                    "eter"
                )

            if terminos:
                self._definir_terminos(terminos)
            else:
                self._enviar_al_chat(
                    "✅ No detecté términos desconocidos que valga la pena definir.",
                    "eter"
                )

            self._desactivar_thinking()

        def _on_error(error):
            logger.error(f"Ollama (descripción pantalla): {error}")
            self._enviar_al_chat(
                f"❌ Ollama no pudo procesar la descripción: {error}",
                "eter"
            )
            self._desactivar_thinking()

        self.conversation.responder_async(
            prompt,
            callback_exito=_on_exito,
            callback_error=_on_error,
            contexto_extra="Estás interpretando una descripción de pantalla por zonas.",
            guardar_en_historial=False,
            modo=OllamaMode.VISION
        )

    # ============================================================
    # DEFINIR TÉRMINOS CON BRAVE SEARCH + OLLAMA
    # ============================================================
    def _definir_terminos(self, terminos):
        if not terminos:
            return

        vistos = set()
        limpios = []
        for t in terminos:
            t_clean = t.strip().strip('.,;:').strip()
            if len(t_clean) < 3:
                continue
            key = t_clean.lower()
            if key in vistos:
                continue
            vistos.add(key)
            limpios.append(t_clean)

        if not limpios:
            return

        self._enviar_al_chat(
            f"🔎 **Buscando {len(limpios)} término(s) en Brave Search:**\n"
            + "\n".join(f"  • `{t}`" for t in limpios),
            "system"
        )

        cola = deque(limpios)

        def _procesar_siguiente():
            if not cola:
                return

            termino = cola.popleft()
            logger.info(f"Términos: buscando '{termino}' ({len(cola)} pendientes)")

            def _on_info_recolectada(info_cruda):
                logger.info(f"Términos: info para '{termino}' ({len(info_cruda)} chars)")
                self._definir_con_ollama(termino, info_cruda)
                t = threading.Timer(1.5, _procesar_siguiente)
                t.daemon = True
                t.start()

            self.smart_responder.recolectar_info(
                query=termino,
                modo=OllamaMode.RAPIDO,
                callback=_on_info_recolectada,
            )

        _procesar_siguiente()

    def _definir_con_ollama(self, termino, texto_brave):
        if not self.conversation.ollama_disponible:
            self._enviar_al_chat(
                f"📚 **{termino}**\n\n{texto_brave[:800] if texto_brave else 'Sin info disponible.'}",
                "eter"
            )
            return

        contexto = (
            f"Contexto de la búsqueda:\n"
            f"-----\n"
            f"{texto_brave[:2000] if texto_brave else 'No se encontró info.'}\n"
            f"-----"
        )

        prompt_def = f"Define en 2-3 frases qué es «{termino}». Responde directo, sin rodeos."

        def _on_definicion(respuesta_def):
            parrafos = [p.strip() for p in respuesta_def.split("\n") if p.strip()]
            texto_limpio = "\n".join(parrafos[:3])
            bloque = f"📚 **{termino}**\n\n{texto_limpio}"
            self._enviar_al_chat(bloque, "eter")

        def _on_definicion_error(err):
            logger.error(f"Ollama definición '{termino}': {err}")
            self._enviar_al_chat(
                f"📚 **{termino}**\n\n"
                f"No pude generar una definición con IA, pero esto encontré:\n\n"
                f"{texto_brave[:800] if texto_brave else 'Sin info.'}",
                "eter"
            )

        self.conversation.responder_async(
            prompt_def,
            callback_exito=_on_definicion,
            callback_error=_on_definicion_error,
            contexto_extra=contexto,
            guardar_en_historial=False,
            modo=OllamaMode.RAPIDO
        )

    # ============================================================
    # RESPONDER CON OLLAMA (método unificado)
    # ============================================================
    def _responder_con_ollama(self, text=None, texto_original=None, contexto_extra="", modo=None, respaldo=""):
        """
        respaldo: resultado de una búsqueda. Si viene, la respuesta no usa ni
        guarda historial, y si Ollama falla se muestra ese texto tal cual.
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
        if not es_codigo and self.context.get("tema_actual"):
            contexto_completo += f"\nTema actual: {self.context['tema_actual']}. "
        if not es_codigo and self.context.get("entidad_actual"):
            contexto_completo += f"\nEntidad mencionada: {self.context['entidad_actual']}. "

        def _on_exito(respuesta):
            if not es_codigo and latex_engine.es_texto_cientifico(respuesta):
                respuesta = latex_engine.convertir_a_latex(respuesta)
            self._enviar_al_chat(respuesta, "eter")
            self._desactivar_thinking()

            # En modo código la lee ChatWindow, sin los bloques de código
            if self.voice_engine is not None and not es_codigo:
                try:
                    if self.voice_engine.is_listening():
                        self.voice_engine.leer_respuesta(respuesta)
                except Exception as e:
                    logger.error(f"Error leyendo con voz: {e}")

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
        )

    # ============================================================
    # X-RAY / VIDEO
    # ============================================================
    def _handle_xray(self, ruta):
        self._activar_thinking()
        self._enviar_al_chat(f"🔬 Analizando imagen con X-Ray: `{ruta}`", "system")

        def _cb(informe, txt, png):
            mensaje = "🔬 **Análisis X-Ray completado**\n\n"
            mensaje += informe[:2000]
            if len(informe) > 2000:
                mensaje += "\n\n...(informe completo en archivo)"
            if txt:
                mensaje += f"\n\n📄 Informe: `{txt}`"
            if png:
                mensaje += f"\n🖼️ Gráfico: `{png}`"
            self._enviar_al_chat(mensaje, "eter")
            self._desactivar_thinking()

        self.vision.analizar_imagen(ruta, callback=_cb)
        return None

    def _handle_video(self, ruta):
        self._activar_thinking()
        self._enviar_al_chat(f"🎬 Analizando video: `{ruta}`", "system")

        def _progreso(actual, total):
            if self.parent_window and hasattr(self.parent_window, 'status_label'):
                try:
                    pct = int(actual / max(total, 1) * 100)
                    self.parent_window.status_label.setText(f"◉ Procesando video... {pct}%")
                except Exception:
                    pass

        def _cb(informe, txt, mp4):
            mensaje = "🎬 **Análisis de video completado**\n\n"
            mensaje += informe[:2500]
            if len(informe) > 2500:
                mensaje += "\n\n...(informe completo en archivo)"
            if txt:
                mensaje += f"\n\n📄 Informe: `{txt}`"
            if mp4:
                mensaje += f"\n🎞️ Video: `{mp4}`"
            self._enviar_al_chat(mensaje, "eter")
            self._desactivar_thinking()

        self.vision.analizar_video(ruta, callback=_cb, progreso_callback=_progreso)
        return None

    # ============================================================
    # MANEJADORES (YOUTUBE, WEB, ETC.)
    # ============================================================
    def _handle_youtube(self, text):
        query = intent_router.extraer_youtube(text)
        if not query:
            return "❌ ¿Qué quieres buscar en YouTube?"
        if re.search(r"\bm[uú]sica\b", text.lower()):
            return self.system.play_music(query)
        return self.system.play_youtube(query)

    def _handle_web_search(self, text, query=None):
        """Busca, compara y resume. `query` evita interpretar `text` como comando."""
        motor = None
        if query is None:
            query, motor = intent_router.extraer_busqueda_web(text)
        if not query:
            return "🔍 ¿Qué quieres buscar en la web?"
        self.context["ultima_busqueda"] = query

        # Motor explícito ("en google"): abrirlo en el navegador del usuario
        if motor:
            return self.web_search.search(query, engine=motor)

        modo = self._modo_busqueda()
        # La búsqueda es un tema nuevo: no arrastrar el contexto anterior
        self.context["entidad_actual"] = None
        self.context["tema_actual"] = None

        self._activar_thinking()
        self._enviar_al_chat(
            f"🔍 **Buscando:** {query}\n🎛️ Modo {modo.name.capitalize().replace('Rapido', 'Rápido')}: "
            f"{ALCANCE[modo][0]} páginas", "system")

        def _on_info_recolectada(info_cruda):
            if not info_cruda or len(info_cruda.strip()) < 50:
                # Sin datos, Ollama solo podría inventar: abrir el navegador
                logger.warning("SmartResponder: sin info → búsqueda en navegador")
                self._enviar_al_chat(
                    f"⚠️ {self.smart_responder.ultimo_error or 'No encontré información útil en la web.'}\n"
                    + self.web_search.search(query, engine="google")
                    + "\n💡 Copia los enlaces que te gusten y escribe `analiza` seguido de ellos.",
                    "eter"
                )
                self._desactivar_thinking()
                return

            logger.info(f"SmartResponder: info recolectada ({len(info_cruda)} chars) → Ollama")
            contexto = (
                "DATOS RECOPILADOS DE BÚSQUEDA WEB "
                "(úsalos como fuente de verdad, no inventes):\n"
                "-----\n"
                f"{info_cruda}\n"
                "-----"
            )
            self._responder_con_ollama(
                texto_original=f"Usando solo los datos recopilados, responde y resume: {query}",
                contexto_extra=contexto,
                modo=modo,
                respaldo=info_cruda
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
            self._responder_con_ollama(
                texto_original=pregunta or "Resume lo más importante de estas páginas.",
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

        # Con nombre + tipo se filtra después, así que se piden más resultados
        filtrar = bool(datos["query"] and extensiones)
        limite = 500 if filtrar else 50
        try:
            if datos["carpeta"]:
                carpeta = (
                    self.context["current_path"] if datos["carpeta"] == "."
                    else intent_router.resolver_carpeta(datos["carpeta"])
                )
                if not os.path.isdir(carpeta):
                    return f"❌ No existe la carpeta: `{carpeta}`"
                results = self.file_search.search_in_path(query, carpeta, max_results=limite)
            elif datos["dias"] is not None:
                results = self.file_search.search_recent(query, days=datos["dias"], max_results=limite)
            else:
                results = self.file_search.search_files(query, max_results=limite)
        except Exception as e:
            return f"❌ Error: {str(e)}"

        if filtrar:
            results = [r for r in results if r.get("extension") in extensiones]

        self.context["last_search"] = results
        if not results:
            return f"🔍 No encontré archivos que coincidan con '{query or text}'."

        count = len(results)
        response = f"📁 Encontré **{count}** archivo(s):\n\n"
        for i, result in enumerate(results[:10], 1):
            name = result.get('name', 'Archivo')
            path = result.get('path', '')
            response += f"{i}. **{name}**\n   `{path}`\n\n"
        if count > 10:
            response += f"... y {count - 10} más.\n"
        return response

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
        results = self.file_search.find_file_by_name(objetivo, max_results=5)
        if results and self.file_search.open_file(results[0].get('path')):
            return f"📂 Abriendo: `{results[0].get('path')}`"
        return f"❌ No encontré ningún archivo llamado '{objetivo}'."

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

🔮 **Presencia:** `jarvis` / `despierta` / `ocúltate`
❓ **Preguntas:** escríbelas tal cual; busco, comparo y resumo
💬 **Charla con Ollama:** `modo charla` / `modo comandos`
🎤 **Voz:** `activa la escucha` / `deja de escuchar`
💻 **Código con Qwen:** `modo código` / `modo comandos` para salir
🎛️ **Nivel de búsqueda:** `modo rápido` (3 páginas) / `modo inteligente` (6) / `modo profundo` (15+)
🔊 **Volumen:** `subir volumen` / `bajar volumen` / `volumen 50`
▶️ **YouTube:** `reproduce [música]`
🎭 **Ventanas:** `ventanas` / `plantillas`
🌐 **Web:** `busca [término]` / `busca [término] en google` / `abre youtube` / `abre ejemplo.com`
🔬 **Visión:**
• `elegir ventana` — Selector visual
• `lector de pantalla` — Análisis continuo con Ollama
• `describe mi pantalla` — Análisis puntual
• `analiza imagen ruta.jpg` — X-Ray
• `analiza video ruta.mp4` — Video
• `detén el lector de pantalla`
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