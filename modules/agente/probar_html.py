"""
Abre un HTML en una ventana invisible y cuenta qué le pasa, para que Éter corrija lo que programó.
Corre en su propio proceso, sin internet y sin acceso a tus archivos:  python -m modules.agente.probar_html ruta

Primero lo mira quieto (¿se reinicia o avisa sin que nadie toque nada?) y luego pica sus botones y teclas.
"""

import json
import os
import sys
import time

QUIETO, JUGANDO = 4.0, 3.5
TOCAR = """(() => {
  document.querySelectorAll('button, input[type=button]').forEach((b, i) => { if (i < 8) b.click(); });
  for (const k of ['Enter', ' ', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'a', 'd', 'w', 's'])
    for (const t of ['keydown', 'keyup'])
      (document.activeElement || document.body).dispatchEvent(new KeyboardEvent(t, {key: k, code: k === ' ' ? 'Space' : k, bubbles: true}));
  const c = document.querySelector('canvas');
  if (c) for (const t of ['mousemove', 'mousedown', 'mouseup', 'click'])
    c.dispatchEvent(new MouseEvent(t, {clientX: c.offsetLeft + 40, clientY: c.offsetTop + 40, bubbles: true}));
})()"""
VACIA = "(document.body && (document.body.innerText.trim().length + document.querySelectorAll('canvas,svg,img,button,input,video').length)) || 0"


def main(ruta):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QUrl
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    visto = {"errores": [], "cargas": 0, "avisos": 0, "internet": [], "contenido": None}

    class SinInternet(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            url = info.requestUrl()
            es_la_pagina = url.isLocalFile() and os.path.normcase(url.toLocalFile().replace("/", "\\")) == os.path.normcase(ruta)
            if not es_la_pagina and url.scheme() not in ("data", "blob", "about"):
                info.block(True)
                if not url.path().endswith("favicon.ico"):
                    visto["internet"].append(url.toString()[:120])

    class Pagina(QWebEnginePage):
        def javaScriptConsoleMessage(self, nivel, mensaje, linea, _):
            texto = f"línea {linea}: {mensaje}"[:220]
            if nivel == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel and texto not in visto["errores"]:
                visto["errores"].append(texto)

        def javaScriptAlert(self, *_):
            visto["avisos"] += 1

        def javaScriptConfirm(self, *_):
            visto["avisos"] += 1
            return True

        def javaScriptPrompt(self, *_):
            visto["avisos"] += 1
            return False, ""

    perfil = QWebEngineProfile()            # sin nombre: no guarda nada
    filtro = SinInternet()
    perfil.setUrlRequestInterceptor(filtro)
    pagina = Pagina(perfil)
    pagina.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)     # el filtro ya bloquea todo lo demás
    pagina.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    pagina.loadFinished.connect(lambda ok: visto.update(cargas=visto["cargas"] + 1))
    pagina.load(QUrl.fromLocalFile(ruta))

    def esperar(segundos, hasta=lambda: False):
        fin = time.time() + segundos
        while time.time() < fin and not hasta():
            app.processEvents()
            time.sleep(0.01)

    esperar(15, lambda: visto["cargas"])
    esperar(QUIETO)
    quieto = {"recargas_solo": max(0, visto["cargas"] - 1), "avisos_solo": visto["avisos"]}
    pagina.runJavaScript(VACIA, lambda n: visto.update(contenido=int(n or 0)))
    antes = visto["cargas"], visto["avisos"]
    pagina.runJavaScript(TOCAR)
    esperar(JUGANDO)
    visto.update(quieto, recargas_jugando=visto["cargas"] - antes[0], avisos_jugando=visto["avisos"] - antes[1])
    print("RESULTADO " + json.dumps(visto), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main(os.path.realpath(sys.argv[1]))
