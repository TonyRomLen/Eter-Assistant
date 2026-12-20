"""
Módulo de Búsqueda Web para Éter
Abre el navegador y realiza búsquedas
"""

import os
import sys
import subprocess
import webbrowser
from urllib.parse import quote_plus
from utils.logger import logger


class WebSearch:
    """Motor de búsqueda web para Éter"""

    # Motores de búsqueda disponibles
    SEARCH_ENGINES = {
        "google": "https://www.google.com/search?q={query}",
        "bing": "https://www.bing.com/search?q={query}",
        "duckduckgo": "https://duckduckgo.com/?q={query}",
        "youtube": "https://www.youtube.com/results?search_query={query}",
        "wikipedia": "https://es.wikipedia.org/wiki/{query}",
        "github": "https://github.com/search?q={query}",
        "amazon": "https://www.amazon.com/s?k={query}",
        "twitter": "https://twitter.com/search?q={query}",
        "reddit": "https://www.reddit.com/search/?q={query}"
    }

    def __init__(self):
        self.default_engine = "google"
        self.browser = None  # None = navegador por defecto
        logger.info("WebSearch inicializado")

    def set_default_engine(self, engine):
        """Cambia el motor de búsqueda por defecto"""
        if engine in self.SEARCH_ENGINES:
            self.default_engine = engine
            logger.info(f"Motor de búsqueda cambiado a: {engine}")
            return True
        return False

    def set_browser(self, browser_path):
        """Establece un navegador específico"""
        if os.path.exists(browser_path):
            self.browser = browser_path
            logger.info(f"Navegador configurado: {browser_path}")
            return True
        return False

    def search(self, query, engine=None):
        """
        Realiza una búsqueda en el navegador

        Args:
            query: Término de búsqueda
            engine: Motor de búsqueda (opcional)
        """
        if not query:
            return "❌ ¿Qué quieres buscar?"

        # Detectar motor en la consulta, solo si no se indicó uno
        detected_engine = self._detect_engine(query) if engine is None else None
        if detected_engine:
            # Remover el nombre del motor de la consulta
            query = self._remove_engine_from_query(query, detected_engine)
            engine = detected_engine

        # Usar motor por defecto si no se especificó
        if engine is None:
            engine = self.default_engine

        # Verificar que el motor existe
        if engine not in self.SEARCH_ENGINES:
            return f"❌ Motor de búsqueda '{engine}' no disponible.\nUsa: {', '.join(self.SEARCH_ENGINES.keys())}"

        # Construir URL
        url = self.SEARCH_ENGINES[engine].format(query=quote_plus(query))

        # Abrir en navegador
        success = self._open_url(url)

        if success:
            return f"🌐 Buscando **'{query}'** en **{engine}**"
        else:
            return f"❌ No se pudo abrir el navegador para buscar '{query}'"

    def open_url(self, url):
        """Abre una URL directamente en el navegador"""
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url

        success = self._open_url(url)
        if success:
            return f"🌐 Abriendo: {url}"
        else:
            return f"❌ No se pudo abrir: {url}"

    def _open_url(self, url):
        """Abre una URL en el navegador"""
        try:
            # Si hay un navegador específico configurado
            if self.browser:
                subprocess.Popen([self.browser, url])
                return True

            # Usar navegador por defecto
            webbrowser.open(url)
            return True

        except Exception as e:
            logger.error(f"Error abriendo URL: {e}")
            return False

    def _detect_engine(self, query):
        """Detecta si la consulta especifica un motor de búsqueda"""
        query_lower = query.lower()
        for engine in self.SEARCH_ENGINES:
            if engine in query_lower:
                return engine
        return None

    def _remove_engine_from_query(self, query, engine):
        """Remueve el nombre del motor de la consulta"""
        query = query.replace(engine, "", 1).strip()
        # Remover palabras comunes que pueden acompañar
        words = ["en", "busca", "buscar", "encontrar", "dame", "muestra"]
        for word in words:
            if query.startswith(word + " "):
                query = query[len(word):].strip()
        return query

    def get_engines(self):
        """Retorna la lista de motores de búsqueda disponibles"""
        return list(self.SEARCH_ENGINES.keys())