"""
Motor de Recolección de Información de ÉTER.
✅ v31: scraping de Brave en ventana visible + analizador matemático propio.
SOLO recolecta info: la respuesta final siempre la da Ollama.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import requests
from PySide6.QtCore import QThread, Signal

from core import text_analyzer
from core.personality_engine import PersonalityEngine
from core.learning_engine import LearningEngine
from core.ollama_service import OllamaMode
from modules.memory_db import MemoryDB
from modules.navegador_busqueda import ErrorBusqueda, NavegadorBusqueda
from utils.logger import logger

MAX_BYTES_PAGINA = 2_000_000

# Nivel de inteligencia -> (páginas leídas, secciones elegidas, caracteres)
ALCANCE = {
    OllamaMode.RAPIDO: (3, 3, 1500),
    OllamaMode.INTELIGENTE: (6, 5, 2800),
    OllamaMode.PROFUNDO: (15, 8, 4800),
}


# ============================================================
# HILO DE BÚSQUEDA
# ============================================================
class RecolectorThread(QThread):
    """Obtiene enlaces, descarga las páginas y emite el análisis en texto."""
    info_recolectada = Signal(str)

    aviso = Signal(str)             # mensajes para el chat durante la búsqueda

    def __init__(self, query: str, modo: OllamaMode, navegador=None, urls=None):
        super().__init__()
        self.query = query
        self.modo = modo
        self.navegador = navegador
        self.urls = urls            # enlaces dados por el usuario: no se busca
        self.error = ""
        self.titulos = []           # [(sitio, h1, subtítulos)] para el contexto

    def run(self):
        """Ejecuta la búsqueda. SIEMPRE emite algo (texto o vacío)."""
        info = ""
        try:
            info = self._recolectar()
            logger.info(f"✅ Búsqueda: info recolectada ({len(info)} chars)")
        except ErrorBusqueda as e:
            self.error = str(e)
            logger.error(f"❌ Búsqueda: {e}")
        except Exception as e:
            self.error = "Falló la búsqueda web."
            logger.error(f"❌ Error en RecolectorThread: {type(e).__name__}: {e}")
        self.info_recolectada.emit(info)

    def _recolectar(self) -> str:
        paginas, secciones, caracteres = ALCANCE.get(self.modo, ALCANCE[OllamaMode.INTELIGENTE])
        if self.urls:
            with ThreadPoolExecutor(max_workers=8) as pool:
                leidas = list(pool.map(self._leer_pagina, self.urls))
            utiles = [(u, s) for u, s in zip(self.urls, leidas) if s]
            if len(utiles) < len(self.urls):
                fallidas = "\n".join(f"• {u[:120]}" for u, s in zip(self.urls, leidas) if not s)
                self.aviso.emit(f"⚠️ No pude leer estas páginas:\n{fallidas}")
        else:
            utiles = self.navegador.recolectar(
                self.query, paginas, text_analyzer.extraer_secciones, self.aviso.emit)

        logger.info(f"📄 Páginas leídas: {len(utiles)} (modo={self.modo.name})")
        if not utiles:
            raise ErrorBusqueda("Ninguna de las páginas se dejó leer.")
        if not self.urls:
            self.aviso.emit(f"📄 Leí **{len(utiles)} páginas**. Comparando y resumiendo...")

        self.titulos = [
            (secs[0].sitio, list(secs[0].h1), [s.titulo for s in secs if s.nivel > 1])
            for _, secs in utiles]
        analisis = text_analyzer.analizar(
            [s for _, secs in utiles for s in secs], self.query, caracteres, secciones)
        if not analisis:
            return ""
        # Primero las fuentes de los fragmentos elegidos
        utiles.sort(key=lambda u: f"[{u[1][0].sitio};" not in analisis)
        fuentes = "\n".join(f"- {u[:120]}" for u, _ in utiles[:secciones])
        return f"FRAGMENTOS CON MÁS COINCIDENCIA ENTRE FUENTES:\n{analisis}\n\nFUENTES:\n{fuentes}"

    def _leer_pagina(self, url):
        """Descarga una página y la divide en secciones. [] si no se puede."""
        if not self._es_url_segura(url):
            return []
        try:
            with requests.get(
                url, timeout=6, stream=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            ) as r:
                tipo = r.headers.get("Content-Type", "").lower()
                if r.status_code != 200 or "html" not in tipo:
                    return []
                datos = b""
                for trozo in r.iter_content(65536):
                    datos += trozo
                    if len(datos) >= MAX_BYTES_PAGINA:
                        break
                m = re.search(r"charset=([\w-]+)", tipo) or re.search(
                    r"charset=[\"']?([\w-]+)", datos[:4096].decode("ascii", "ignore"))
            try:
                texto = datos.decode(m.group(1) if m else "utf-8", errors="ignore")
            except LookupError:
                texto = datos.decode("utf-8", errors="ignore")
            return text_analyzer.extraer_secciones(texto, url)
        except Exception as e:
            logger.debug(f"No se pudo leer {url}: {e}")
            return []

    def _es_url_segura(self, url: str) -> bool:
        if not url.startswith(("http://", "https://")):
            return False
        if any(x in url for x in ["localhost", "127.0.0.1", "192.168."]):
            return False
        prohibidos = ["doubleclick.net", "googlesyndication.com", "tracking", "analytics"]
        return not any(p in url for p in prohibidos)


# ============================================================
# SMART RESPONDER (solo recolecta)
# ============================================================
class SmartResponder:
    """
    ✅ v29: Solo recolecta información.
    NUNCA genera respuesta final.
    """

    def __init__(self, personality_engine=None, learning_engine=None, db=None):
        self.personality = personality_engine if personality_engine is not None else PersonalityEngine()
        self.learning_engine = learning_engine if learning_engine is not None else LearningEngine()
        self.db = db if db is not None else MemoryDB()

        self.chat_engine = None
        self._hilos = []
        self.ultimo_error = ""
        self.ultimos_titulos = []
        self.navegador = NavegadorBusqueda()

        logger.info("SmartResponder (v31 - scraping + análisis matemático) inicializado")

    # ============================================================
    # API PÚBLICA: SOLO RECOLECTAR
    # ============================================================
    def recolectar_info(
        self,
        query: str,
        modo: OllamaMode,
        callback: Callable[[str], None],
    ):
        """
        Recolecta info de internet para pasar a Ollama.
        Llama a callback con el texto CRUDO (o "" si no hay info).
        """
        hilo = RecolectorThread(query=query, modo=modo, navegador=self.navegador)
        self._lanzar(hilo, callback)

    def analizar_enlaces(self, urls: list, query: str, callback: Callable[[str], None]):
        """Analiza páginas elegidas por el usuario, sin buscar nada."""
        self._lanzar(RecolectorThread(query=query, modo=OllamaMode.INTELIGENTE, urls=urls), callback)

    def cerrar(self):
        """Llamar al salir de la aplicación."""
        self.navegador.cerrar()

    def _lanzar(self, hilo, callback):
        def _on_info(texto):
            self.ultimo_error = hilo.error
            self.ultimos_titulos = hilo.titulos
            try:
                callback(texto)
            except Exception as e:
                logger.error(f"Error en callback de recolección: {e}")

        hilo.info_recolectada.connect(_on_info)
        hilo.aviso.connect(self._avisar)
        # Conservar la referencia: Qt se cae si se destruye un hilo en marcha
        self._hilos = [h for h in self._hilos if not h.isFinished()] + [hilo]
        hilo.start()

    def _avisar(self, texto):
        if self.chat_engine:
            self.chat_engine._enviar_al_chat(texto, "system")

    # ============================================================
    # UTILIDAD: ¿Necesita búsqueda externa?
    # ============================================================
    @staticmethod
    def necesita_busqueda(texto: str) -> bool:
        """Heurística para saber si la pregunta necesita datos externos."""
        texto_lower = texto.lower()

        triggers = [
            "quién es", "quien es", "quiénes son", "quienes son",
            "qué es", "que es", "qué son", "que son",
            "cómo funciona", "como funciona",
            "cuándo fue", "cuando fue", "cuándo ocurrió", "cuando ocurrio",
            "dónde está", "donde esta", "dónde queda", "donde queda",
            "explícame", "explicame", "cuéntame sobre", "cuentame sobre",
            "háblame de", "hablame de",
            "historia de", "origen de",
            "diferencia entre", "comparación entre",
            "qué significa", "que significa",
            "investiga", "busca info", "búscame",
        ]
        if any(t in texto_lower for t in triggers):
            return True

        negativos = [
            "hola", "hey", "buenas", "gracias", "adiós", "adios",
            "cómo estás", "como estas", "qué tal", "que tal",
            "cuéntame un chiste", "cuentame un chiste",
            "qué hora es", "que hora es",
        ]
        if any(n in texto_lower for n in negativos):
            return False

        return False