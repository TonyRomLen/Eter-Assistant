"""
Área de chat con renderizado de LaTeX (MathJax) para Éter.
Con soporte para iframes (minijuegos) y apertura en ventana grande.

✅ v3.1: base_url apunta a ui/games/ → iframes con file:// funcionan.
✅ v3.1: iframe con altura responsive (55vh) + botón "abrir en ventana grande".
✅ v3.1: _CustomWebPage captura console.log para eventos especiales.
"""

import json
import os

from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEnginePage
from PySide6.QtCore import QUrl, QTimer

from utils.logger import logger


HTML_BASE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<script>
window.MathJax = {
  tex: {
    inlineMath: [['$', '$'], ['\\(', '\\)']],
    displayMath: [['$$', '$$'], ['\\[', '\\]']],
    processEscapes: true,
    processEnvironments: true
  },
  options: {
    skipHtmlTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
    ignoreHtmlClass: 'no-mathjax'
  },
  svg: { fontCache: 'global' },
  startup: { typeset: false }
};
</script>
<script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-svg.js" id="MathJax-script"></script>
<style>
  * { box-sizing: border-box; }
  html, body {
    background: __BG__;
    color: __TEXT__;
    font-family: 'Segoe UI', 'Roboto', sans-serif;
    font-size: 14px;
    line-height: 1.6;
    padding: 12px 16px;
    margin: 0;
    overflow-x: hidden;
    word-break: break-word;
    overflow-wrap: anywhere;
  }
  #chat-container { padding-bottom: 8px; }
  .msg {
    border-radius: 12px;
    padding: 10px 14px;
    margin: 4px 0;
    animation: fadeIn 0.2s ease-out;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(4px); }
    to   { opacity: 1; transform: translateY(0); }
  }
  .user-message {
    background: __USER_BG__;
    border: 2px solid __BORDER_COLOR1__;
    margin-left: 40px;
    text-align: right;
  }
  .eter-message {
    background: __ETER_BG__;
    border: 2px solid __BORDER_COLOR2__;
    margin-right: 40px;
  }
  .system-message {
    background: linear-gradient(135deg, rgba(255, 215, 0, 0.18), rgba(255, 200, 0, 0.10));
    border: 2px solid rgba(255, 215, 0, 0.55);
    border-left: 5px solid #ffd700;
    margin: 8px 20px;
    padding: 12px 16px;
    text-align: left;
    color: #ffe680;
    font-size: 13px;
    font-style: normal;
    border-radius: 12px;
    box-shadow: 0 0 12px rgba(255, 215, 0, 0.15);
  }
  .system-message::before {
    content: "⚙️ ";
    font-style: normal;
    margin-right: 4px;
  }
  .error-message {
    background: __ERROR_BG__;
    border: 1px solid __ERROR_BORDER__;
    margin: 4px 40px;
    color: #ff6666;
  }
  code {
    background: rgba(255,255,255,0.06);
    padding: 2px 6px;
    border-radius: 4px;
    font-family: 'Cascadia Code', 'Consolas', monospace;
    font-size: 13px;
  }
  .multilinea {
    white-space: pre-wrap;
    text-align: left;
    font-family: 'Cascadia Code', 'Consolas', monospace;
    font-size: 13px;
  }
  .codigo {
    margin: 8px 0;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 8px;
    overflow: hidden;
    background: rgba(0,0,0,0.35);
  }
  .codigo-barra {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 4px 10px;
    font-size: 12px;
    background: rgba(255,255,255,0.06);
  }
  .btn-copiar {
    background: rgba(255,255,255,0.08);
    color: inherit;
    border: none;
    border-radius: 5px;
    padding: 3px 9px;
    font-size: 12px;
    cursor: pointer;
  }
  .btn-copiar:hover { background: rgba(255,255,255,0.18); }
  .codigo pre {
    margin: 0;
    padding: 10px 12px;
    overflow-x: auto;
    white-space: pre;
    word-break: normal;
    overflow-wrap: normal;
    line-height: 1.45;
  }
  .codigo code { background: none; padding: 0; }
  mjx-container:not([display="true"]) {
    color: __TEXT__ !important;
    display: inline !important;
    margin: 0 2px !important;
    vertical-align: middle;
  }
  mjx-container[display="true"] {
    color: __TEXT__ !important;
    display: block !important;
    margin: 10px 0 !important;
    padding: 6px 0;
    overflow-x: auto;
    overflow-y: hidden;
    max-width: 100%;
    text-align: center;
  }
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb {
    background: __SCROLLBAR__;
    border-radius: 4px;
  }
</style>
</head>
<body>
<div id="chat-container"></div>
<script>
  window.__mathjax_ready = false;
  window.__page_ready = false;

  window.addEventListener('load', () => {
    window.__page_ready = true;
    if (window.MathJax && window.MathJax.startup) {
      MathJax.startup.promise.then(() => {
        window.__mathjax_ready = true;
        MathJax.typesetPromise();
      });
    }
  });

  window.addMessage = function (html, sender) {
    const container = document.getElementById('chat-container');
    if (!container) return;
    const div = document.createElement('div');
    div.className = 'msg ' + sender + '-message';
    div.innerHTML = html;
    container.appendChild(div);
    window.scrollTo(0, document.body.scrollHeight);
    if (window.MathJax && MathJax.typesetPromise) {
      MathJax.typesetPromise([div]).catch(err => console.warn('MathJax:', err));
    }
  };

  // Botón "Copiar" de los bloques de código
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('.btn-copiar');
    if (!btn) return;
    const sel = window.getSelection();
    const rango = document.createRange();
    rango.selectNodeContents(btn.closest('.codigo').querySelector('code'));
    sel.removeAllRanges();
    sel.addRange(rango);
    const ok = document.execCommand('copy');
    sel.removeAllRanges();
    btn.textContent = ok ? '✅ Copiado' : '❌ No se pudo';
    setTimeout(() => { btn.textContent = '📋 Copiar'; }, 1500);
  });

  window.clearChat = function () {
    const c = document.getElementById('chat-container');
    if (c) c.innerHTML = '';
  };

  window.rebuild = function (mensajesJSON) {
    const container = document.getElementById('chat-container');
    if (!container) return;
    container.innerHTML = '';
    const mensajes = JSON.parse(mensajesJSON);
    for (const m of mensajes) {
      const div = document.createElement('div');
      div.className = 'msg ' + m.sender + '-message';
      div.innerHTML = m.html;
      container.appendChild(div);
    }
    window.scrollTo(0, document.body.scrollHeight);
    if (window.MathJax && MathJax.typesetPromise) {
      MathJax.typesetPromise().catch(err => console.warn('MathJax:', err));
    }
  };
</script>
</body>
</html>
"""


class _CustomWebPage(QWebEnginePage):
    """Subclase para capturar console.log y detectar eventos especiales."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.callback_open_game = None

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        # Solo procesamos mensajes especiales
        if message.startswith("OPEN_GAME_LARGE::"):
            try:
                partes = message.split("::", 2)
                if len(partes) >= 3:
                    url = partes[1]
                    titulo = partes[2]
                    logger.info(f"🎮 Solicitud abrir juego en ventana: {titulo}")
                    if self.callback_open_game:
                        self.callback_open_game(url, titulo)
            except Exception as e:
                logger.error(f"Error parseando OPEN_GAME_LARGE: {e}")
        elif "error" in message.lower():
            logger.debug(f"[JS] {message}")


class MathChatArea(QWebEngineView):
    def __init__(self, theme_data=None, parent=None):
        super().__init__(parent)
        self._historial = []
        self._cola_pendiente = []
        self._pagina_lista = False
        self._load_finished_conectado = False
        self.theme_data = theme_data or self._tema_default()

        # Callback que ChatWindow puede asignar para abrir juegos en ventana grande
        self._on_game_large_callback = None

        # Ruta base para que los iframes puedan leer archivos de ui/games/
        self._base_games_dir = self._resolver_games_dir()

        # Usar página personalizada para capturar console.log
        self._custom_page = _CustomWebPage(self)
        self._custom_page.callback_open_game = self._on_open_game_request
        self.setPage(self._custom_page)

        settings = self.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)

        self._cargar_html()
        logger.info("MathChatArea inicializada (MathJax)")

    # ============================================================
    # Callbacks de "abrir en ventana grande"
    # ============================================================
    def set_on_game_large(self, callback):
        """ChatWindow asigna un callback que recibe (url, titulo)."""
        self._on_game_large_callback = callback

    def _on_open_game_request(self, url, titulo):
        """Llamado cuando el usuario pulsa 'Abrir en ventana grande'."""
        if self._on_game_large_callback:
            self._on_game_large_callback(url, titulo)
        else:
            logger.warning("No hay callback para abrir juego en ventana")

    # ============================================================
    # Resolución de carpeta games/
    # ============================================================
    def _resolver_games_dir(self):
        """Devuelve la ruta absoluta de ui/games/, creándola si no existe."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        games_dir = os.path.join(base_dir, "games")
        if not os.path.isdir(games_dir):
            try:
                os.makedirs(games_dir, exist_ok=True)
                logger.info(f"MathChatArea: creada carpeta {games_dir}")
            except Exception as e:
                logger.warning(f"No se pudo crear {games_dir}: {e}")
        return games_dir

    # ============================================================
    # Tema
    # ============================================================
    def _tema_default(self):
        return {
            "bg": "#0A0A0F", "text": "#e0e0e0",
            "user_bg": "rgba(108, 99, 255, 0.12)",
            "eter_bg": "rgba(255, 255, 255, 0.04)",
            "system_bg": "rgba(255, 200, 0, 0.06)",
            "system_border": "rgba(255, 200, 0, 0.12)",
            "error_bg": "rgba(255, 50, 50, 0.08)",
            "error_border": "rgba(255, 50, 50, 0.15)",
            "border_color1": "#6c63ff", "border_color2": "#00ff88",
            "scrollbar": "rgba(108, 99, 255, 0.3)",
        }

    def actualizar_tema(self, theme_data):
        self.theme_data = theme_data
        historial_backup = list(self._historial)
        self._pagina_lista = False
        self._cargar_html()
        self._historial = historial_backup

    # ============================================================
    # Carga del HTML base
    # ============================================================
    def _desconectar_load_finished(self):
        if self._load_finished_conectado:
            try:
                self.loadFinished.disconnect(self._on_load_finished)
            except Exception:
                pass
            self._load_finished_conectado = False

    def _cargar_html(self):
        t = self.theme_data
        html = HTML_BASE
        reemplazos = {
            "__BG__": t.get("bg", "#0A0A0F"),
            "__TEXT__": t.get("text", "#e0e0e0"),
            "__USER_BG__": t.get("user_bg", "rgba(108, 99, 255, 0.12)"),
            "__ETER_BG__": t.get("eter_bg", "rgba(255, 255, 255, 0.04)"),
            "__SYSTEM_BG__": t.get("system_bg", "rgba(255, 200, 0, 0.06)"),
            "__SYSTEM_BORDER__": t.get("system_border", "rgba(255, 200, 0, 0.12)"),
            "__ERROR_BG__": t.get("error_bg", "rgba(255, 50, 50, 0.08)"),
            "__ERROR_BORDER__": t.get("error_border", "rgba(255, 50, 50, 0.15)"),
            "__BORDER_COLOR1__": t.get("border_color1", "#6c63ff"),
            "__BORDER_COLOR2__": t.get("border_color2", "#00ff88"),
            "__SCROLLBAR__": t.get("scrollbar", "rgba(108, 99, 255, 0.3)"),
        }
        for placeholder, valor in reemplazos.items():
            html = html.replace(placeholder, valor)

        self._desconectar_load_finished()
        self.loadFinished.connect(self._on_load_finished)
        self._load_finished_conectado = True

        # base_url apunta a ui/games/ para permitir iframes con file://
        base_url = QUrl.fromLocalFile(self._base_games_dir + os.sep)
        logger.info(f"MathChatArea: base_url = {base_url.toString()}")
        super().setHtml(html, base_url)

    def _on_load_finished(self, ok):
        self._desconectar_load_finished()

        if not ok:
            logger.warning("MathChatArea: loadFinished con ok=False")
            return

        QTimer.singleShot(150, self._verificar_listo)

    def _verificar_listo(self):
        self.page().runJavaScript(
            "typeof window.addMessage === 'function'",
            self._on_verificacion
        )

    def _on_verificacion(self, resultado):
        if resultado is True:
            self._pagina_lista = True
            logger.info("MathChatArea: página lista.")
            # El historial ya incluye los pendientes: reenviarlos los duplicaría
            self._cola_pendiente = []
            self._re_renderizar_historial()
        else:
            QTimer.singleShot(200, self._verificar_listo)

    def _re_renderizar_historial(self):
        if not self._historial:
            return
        mensajes = [{"html": h, "sender": s} for h, s in self._historial]
        data = json.dumps(mensajes, ensure_ascii=False)
        data_escaped = data.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
        self.page().runJavaScript(f"window.rebuild('{data_escaped}');")

    def _enviar_js_add(self, html, sender):
        html_js = json.dumps(html, ensure_ascii=False)
        sender_js = json.dumps(sender)
        self.page().runJavaScript(f"window.addMessage({html_js}, {sender_js});")

    # ============================================================
    # API pública
    # ============================================================
    def add_message(self, html, sender):
        self._historial.append((html, sender))
        if self._pagina_lista:
            self._enviar_js_add(html, sender)
        else:
            self._cola_pendiente.append((html, sender))

    def add_game_iframe(self, game_url: str, height: int = 460, titulo: str = "Juego"):
        """
        Añade un iframe con el juego, con altura responsive (55vh) y botón
        para abrir en ventana grande.
        """
        # Comillas correctas alrededor de los atributos data-*
        url_attr = game_url.replace('"', '&quot;')
        titulo_attr = titulo.replace('"', '&quot;')
        titulo_escapado = titulo.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        html = (
            '<div class="game-wrapper" style="margin: 10px 0; border-radius: 12px; overflow: hidden; '
            'border: 1px solid rgba(108,99,255,0.4); box-shadow: 0 0 20px rgba(108,99,255,0.3); '
            'max-width: 100%; background: #0A0A0F;">'

            # Barra superior con título y botón
            '<div style="display:flex; align-items:center; justify-content:space-between; '
            'padding: 8px 12px; background: rgba(108,99,255,0.12); '
            'border-bottom: 1px solid rgba(108,99,255,0.25);">'
            f'<span style="color:#e0e0e0; font-weight:600; font-size:13px;">🎮 {titulo_escapado}</span>'
            f'<button class="btn-abrir-grande" data-url="{url_attr}" data-titulo="{titulo_attr}" '
            'style="background: rgba(108,99,255,0.25); color:#e0e0e0; border: 1px solid rgba(108,99,255,0.4); '
            'border-radius: 6px; padding: 4px 10px; cursor:pointer; font-size: 12px; font-weight:500;">'
            '🔲 Abrir en ventana grande</button>'
            '</div>'

            # Contenedor del iframe con altura responsive
            '<div style="position: relative; width: 100%; height: 55vh; min-height: 320px; max-height: 600px;">'
            f'<iframe src="{game_url}" '
            'style="position:absolute; top:0; left:0; width:100%; height:100%; '
            'border:none; background:#0A0A0F; display:block;">'
            '</iframe>'
            '</div>'

            '</div>'

            # Script para que el botón emita un evento que Python captura
            '<script>'
            '(function() {'
            '  var btns = document.querySelectorAll(".btn-abrir-grande");'
            '  var lastBtn = btns[btns.length - 1];'
            '  if (lastBtn && !lastBtn.dataset.bound) {'
            '    lastBtn.dataset.bound = "1";'
            '    lastBtn.addEventListener("click", function() {'
            '      console.log("OPEN_GAME_LARGE::" + this.dataset.url + "::" + this.dataset.titulo);'
            '    });'
            '  }'
            '})();'
            '</script>'
        )

        self._historial.append((html, "eter"))
        if self._pagina_lista:
            self._enviar_js_add(html, "eter")
        else:
            self._cola_pendiente.append((html, "eter"))

    def clear_chat(self):
        self._historial = []
        self._cola_pendiente = []
        self.page().runJavaScript("window.clearChat();")

    def moveCursor(self, *args, **kwargs):
        pass

    def ensureCursorVisible(self):
        pass