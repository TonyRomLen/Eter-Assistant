"""
Navegador de búsqueda de Éter (web scraping de Brave Search).

Usa una sola ventana visible que se queda minimizada entre búsquedas. Si Brave
pide verificar que hay una persona, Éter no la resuelve: muestra la ventana,
avisa en el chat y espera a que el usuario responda.
"""

import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
from urllib.parse import quote_plus, urlparse

from utils.logger import logger

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False
    logger.warning("Playwright no instalado. No se podrá buscar en la web.")

URL_BUSQUEDA = "https://search.brave.com/search?q={q}&source=web"
PERFIL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "navegador"
)
ESPERA_RESULTADOS = 12      # segundos
ESPERA_USUARIO = 120        # segundos para responder la verificación
ESPERA_PAGINA = 12          # segundos por lote de pestañas
PESTANAS = 5                # resultados abiertos a la vez
MAX_HOJAS = 4               # hojas de resultados de Brave (~20 por hoja)

_VERIFICACION = re.compile(
    r"not a (?:ro)?bot|captcha|verify(?:ing)? (?:that )?you|no eres un (?:ro)?bot|"
    r"verifica(?:r|ndo)? que (?:eres|no eres)|eres human[oa]",
    re.IGNORECASE,
)


# Sitios que muestran su propia verificación en vez del contenido
_BLOQUEADA = re.compile(r"<title>\s*(?:just a moment|un momento|access denied|attention required)",
                        re.IGNORECASE)


def _es_brave(url: str) -> bool:
    sitio = urlparse(url).netloc.lower()
    return sitio == "brave.com" or sitio.endswith(".brave.com")


class ErrorBusqueda(Exception):
    """Error que se le puede mostrar tal cual al usuario."""


class NavegadorBusqueda:
    """Todas las operaciones corren en un único hilo, como exige Playwright."""

    def __init__(self):
        self._hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Navegador")
        self._cancelar = threading.Event()
        self._pw = self._contexto = self._pagina = None
        self.discreto = False           # modo juego: la ventana no sale de minimizada, para no sacarte del juego

    # ----- API pública (desde cualquier hilo) -----
    def recolectar(self, consulta: str, objetivo: int, leer: Callable, avisar: Callable[[str], None]) -> list:
        """
        Busca y abre resultados hasta tener `objetivo` páginas útiles.
        `leer(html, url)` devuelve el contenido extraído, o algo vacío si no sirve.
        Devuelve [(url, contenido)]. Lanza ErrorBusqueda si no se puede buscar.
        """
        if not HAS_PLAYWRIGHT:
            raise ErrorBusqueda("Falta Playwright: `pip install playwright` y `playwright install chromium`.")
        return self._hilo.submit(self._recolectar, consulta, objetivo, leer, avisar).result()

    def preparar(self):
        """Abre la ventana de una vez y la minimiza: así la primera búsqueda ya no te quita el foco."""
        def _listo():
            try:
                self._abrir()
                self._ventana("minimized")
            except Exception as e:
                logger.warning(f"Navegador: no lo pude dejar listo: {e}")
        if HAS_PLAYWRIGHT:
            self._hilo.submit(_listo)

    def cerrar(self):
        """Cierra la ventana al salir de Éter."""
        self._cancelar.set()
        try:
            self._hilo.submit(self._cerrar).result(timeout=8)
        except Exception as e:
            logger.warning(f"Navegador: no cerró limpio: {e}")
        self._hilo.shutdown(wait=False, cancel_futures=True)

    # ----- Hilo del navegador -----
    def _abrir(self):
        if self._pagina is not None and not self._pagina.is_closed():
            return
        self._cerrar()          # el usuario cerró la ventana: empezar de nuevo
        os.makedirs(PERFIL, exist_ok=True)
        self._pw = sync_playwright().start()
        # Perfil propio: conserva las cookies de una verificación ya respondida
        self._contexto = self._pw.chromium.launch_persistent_context(
            PERFIL, headless=False, no_viewport=True, args=["--window-size=1000,760"]
        )
        self._pagina = self._contexto.pages[0] if self._contexto.pages else self._contexto.new_page()
        logger.info("🌐 Navegador de búsqueda abierto")

    def _cerrar(self):
        for objeto, metodo in ((self._contexto, "close"), (self._pw, "stop")):
            if objeto is not None:
                try:
                    getattr(objeto, metodo)()
                except Exception:
                    pass
        self._pw = self._contexto = self._pagina = None

    def _ventana(self, estado: str):
        """estado: 'normal' o 'minimized'."""
        try:
            cdp = self._contexto.new_cdp_session(self._pagina)
            ventana = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds",
                     {"windowId": ventana, "bounds": {"windowState": estado}})
            cdp.detach()
            if estado == "normal":
                self._pagina.bring_to_front()
        except Exception as e:
            logger.debug(f"Navegador: no pude cambiar la ventana a {estado}: {e}")

    def _nueva_pestana(self):
        if not self.discreto:
            return self._contexto.new_page()
        # new_page() saca la ventana de minimizada y toma el foco; una pestaña de fondo no
        cdp = self._contexto.new_cdp_session(self._pagina)
        try:
            with self._contexto.expect_page(timeout=5000) as nueva:
                cdp.send("Target.createTarget", {"url": "about:blank", "background": True})
            return nueva.value
        finally:
            cdp.detach()

    def _recolectar(self, consulta, objetivo, leer, avisar):
        if self._cancelar.is_set():
            raise ErrorBusqueda("Éter se está cerrando.")
        utiles, vistos = [], set()
        try:
            self._abrir()
            for hoja in range(MAX_HOJAS):
                try:
                    enlaces = [e for e in self._buscar_hoja(consulta, hoja, avisar)
                               if e["sitio"] not in vistos]
                except ErrorBusqueda:
                    if utiles:
                        break       # ya hay material: usar lo que se tenga
                    raise
                vistos.update(e["sitio"] for e in enlaces)
                self._ventana("minimized")
                while enlaces and len(utiles) < objetivo:
                    lote, enlaces = enlaces[:PESTANAS], enlaces[PESTANAS:]
                    utiles += self._leer_lote(lote, leer)
                if len(utiles) >= objetivo:
                    break
            return utiles
        except ErrorBusqueda:
            raise
        except Exception as e:
            if self._pagina is None or self._pagina.is_closed():
                raise ErrorBusqueda("Se cerró la ventana de búsqueda.") from e
            logger.error(f"Navegador: {type(e).__name__}: {e}")
            raise ErrorBusqueda("No pude abrir Brave. Revisa tu internet.") from e
        finally:
            if self._pagina is not None and not self._pagina.is_closed():
                self._ventana("minimized")

    def _buscar_hoja(self, consulta, hoja, avisar):
        url = URL_BUSQUEDA.format(q=quote_plus(consulta)) + (f"&offset={hoja}" if hoja else "")
        self._pagina.goto(url, timeout=20000, wait_until="domcontentloaded")
        return self._esperar_enlaces(avisar)

    def _leer_lote(self, lote, leer):
        """Abre varios resultados en pestañas, los lee y las cierra."""
        pestanas, utiles = [], []
        for enlace in lote:
            if self._cancelar.is_set():
                break
            try:
                p = self._nueva_pestana()
                pestanas.append((p, enlace))
                p.goto(enlace["href"], timeout=10000, wait_until="commit")
            except Exception as e:
                logger.debug(f"Navegador: no abrió {enlace['sitio']}: {type(e).__name__}")

        pendientes = list(pestanas)
        limite = time.monotonic() + ESPERA_PAGINA
        while pendientes and time.monotonic() < limite and not self._cancelar.is_set():
            for par in list(pendientes):
                p, enlace = par
                try:
                    # Los resultados pasan por un redirector de Brave: esperar al destino
                    if _es_brave(p.url) or not p.url.startswith("http"):
                        continue
                    if p.evaluate("document.readyState") == "loading":
                        continue
                    html, url = p.content(), p.url
                except Exception:
                    if p.is_closed():
                        pendientes.remove(par)
                    continue        # todavía está navegando
                pendientes.remove(par)
                if _BLOQUEADA.search(html[:5000]):
                    logger.debug(f"Navegador: {url} pide verificación, se omite")
                    continue
                contenido = leer(html, url)
                if contenido:
                    utiles.append((url, contenido))
            self._pagina.wait_for_timeout(150)

        for p, _ in pestanas:
            try:
                p.close()
            except Exception:
                pass
        logger.info(f"📄 Lote: {len(utiles)} útiles de {len(lote)}")
        return utiles

    def _esperar_enlaces(self, avisar):
        avisado, transcurrido, limite = False, 0.0, ESPERA_RESULTADOS
        while transcurrido < limite:
            if self._cancelar.is_set():
                raise ErrorBusqueda("Búsqueda cancelada.")
            enlaces = self._leer_enlaces()
            if enlaces:
                # Dar tiempo a que termine de cargar la lista
                self._pagina.wait_for_timeout(800)
                enlaces = self._leer_enlaces() or enlaces
                logger.info(f"🔗 Brave: {len(enlaces)} enlaces")
                return enlaces
            if not avisado and self._pide_verificacion():
                if self.discreto:       # la respondes tú, pero no a media partida
                    raise ErrorBusqueda("Brave quiere verificar que eres humano. Cuando salgas del modo juego "
                                        "vuelve a pedírmelo y te muestro la ventana.")
                avisado, transcurrido, limite = True, 0.0, ESPERA_USUARIO
                logger.info("🛑 Brave pide verificación: esperando al usuario")
                self._ventana("normal")
                avisar("🛑 **Brave quiere verificar que eres humano.** "
                       "Respóndelo en la ventana que abrí y yo sigo solo. "
                       f"Te espero {ESPERA_USUARIO // 60} minutos.")
            self._pagina.wait_for_timeout(500)
            transcurrido += 0.5
        if avisado:
            raise ErrorBusqueda("Se acabó el tiempo y Brave no mostró resultados.")
        raise ErrorBusqueda("Brave no mostró resultados para esa búsqueda.")

    def _pide_verificacion(self) -> bool:
        try:
            texto = self._pagina.title() + "\n" + self._pagina.inner_text("body", timeout=2000)
            return bool(_VERIFICACION.search(texto[:3000]))
        except Exception as e:
            if self._pagina.is_closed():
                raise
            logger.debug(f"Navegador: página cambiando: {e}")
            return False

    def _leer_enlaces(self) -> list:
        """Resultados orgánicos: [{href, sitio}]. `sitio` es la dirección que muestra Brave."""
        try:
            crudos = self._pagina.eval_on_selector_all("[data-type='web']", """
                els => els.map(d => {
                    const a = d.querySelector("a[href]"), c = d.querySelector("cite");
                    return a && {href: a.href, sitio: (c ? c.innerText : a.href).trim()};
                }).filter(Boolean)""")
        except Exception:
            if self._pagina.is_closed():
                raise
            return []           # la página está navegando
        enlaces, vistos = [], set()
        for e in crudos:
            if (e["sitio"] in vistos or not e["href"].startswith("http")
                    or e["sitio"].lower().endswith(".pdf")):
                continue
            vistos.add(e["sitio"])
            enlaces.append(e)
        return enlaces
