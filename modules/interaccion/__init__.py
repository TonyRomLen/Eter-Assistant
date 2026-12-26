"""
Módulo de interacción: Éter usa tu mouse y teclado sobre lo que hay en pantalla.

1. Captura la pantalla (sin las ventanas de Éter).
2. Si pides un texto que tus algoritmos leen tal cual ("dale clic a Guardar"), va directo.
3. Si no, el modelo de visión ve la pantalla limpia, entiende a qué te refieres y
   dice dónde está; tus algoritmos afinan el punto al centro del texto o figura.
4. Se ejecutan los pasos. Lo peligroso (borrar, pagar, enviar...) solo si lo pediste.
"""

import json
import time

from utils.logger import logger
from modules.vision import comun
from . import pantalla


class Interaccion:
    def __init__(self, capturar=None, pulso=None):
        self.capturar = capturar or (lambda: comun.capturar_pantalla())
        self.pulso = pulso          # pulso(x, y) en coordenadas de pantalla: efecto visual del clic
        self._accesibles = []

    def ejecutar(self, instruccion, consultar_modelo=None, estado=lambda e: None, verificar=True,
                 evitar=None) -> str:
        """
        consultar_modelo(prompt, imagenes, sistema, esquema) -> str JSON (bloquea).
        estado("actuando") mientras usa el mouse, estado("") al terminar.
        verificar=False: no revisa de cerca antes de picar (p. ej. en resultados de YouTube).
        evitar: regex; si un texto (OCR) junto al punto elegido la cumple (p. ej. "Patrocinado"), busca otro.
        """
        frame = self.capturar()
        if frame is None:
            return "❌ No pude ver tu pantalla."
        from . import accesibles, acciones
        self._accesibles = accesibles.barra_de_tareas(acciones.DESPLAZAMIENTO)
        lista = pantalla.detectados(frame) + self._accesibles
        atajo = pantalla.objetivo_por_texto(instruccion, lista)
        if not atajo and consultar_modelo and self._accesibles and pantalla.pide_abrir_app(instruccion):
            atajo = self._app_de_la_barra(instruccion, consultar_modelo)
        if atajo:
            objetivo, accion = atajo
            pasos, respuesta = [(accion, objetivo, "")], ""
            logger.info(f"Interacción: atajo por texto → {accion} {objetivo.describir()}")
        elif consultar_modelo is None:
            return "🖱️ No encontré ese texto en tu pantalla y no hay modelo de visión para buscarlo."
        else:
            descartados = []            # [(x, y, que_es)] lo que resultó no ser
            for intento in range(2):
                try:
                    bruto = consultar_modelo(pantalla.pedido(instruccion, descartados, frame), pantalla.imagenes(frame),
                                             pantalla.SISTEMA, pantalla.ESQUEMA)
                    pasos, respuesta = pantalla.leer_plan(bruto, frame, lista)
                except Exception as e:
                    logger.error(f"Interacción: {type(e).__name__}: {e}")
                    return f"❌ El modelo no pudo decidir qué tocar: {e}"
                pasos = [(accion, self._precisar(objetivo, frame, lista, consultar_modelo), texto)
                         for accion, objetivo, texto in pasos]
                malo = pantalla.cerca_de(pasos, lista, evitar, frame) if evitar else None
                malo = malo or pantalla.en_titulo_y_no_portada(pasos, lista)
                if malo is None and verificar:
                    malo = self._verificar(instruccion, pasos, frame, consultar_modelo, self._accesibles, lista)
                if malo is None:
                    break
                descartados.append(malo)
                logger.info(f"Interacción: intento {intento + 1}: en {malo[:2]} hay «{malo[2]}», no es lo pedido")
            else:
                return (f"🖱️ No hice nada: no encontré eso en tu pantalla. Lo más parecido era «{descartados[0][2]}» "
                        "y no le piqué para no equivocarme. Dime dónde está o cómo se ve.")

        alto = frame.shape[0]
        pasos = [("clic" if accion == "doble_clic" and objetivo and pantalla.es_barra_de_tareas(objetivo.centro[1], alto)
                  else accion, objetivo, texto) for accion, objetivo, texto in pasos]
        for accion, objetivo, texto in pasos:
            logger.info(f"Interacción: {accion} {objetivo.describir() if objetivo else texto} "
                        f"en {objetivo.centro if objetivo else '-'}")

        if not pasos:
            # La "respuesta" del modelo a veces dice que sí lo hizo: no repetirla
            return "🖱️ No hice nada: no encontré eso en tu pantalla. Dime dónde está o cómo se ve."
        peligro = pantalla.riesgo_no_pedido(instruccion, pasos)
        if peligro:
            return (f"⚠️ Para eso tendría que tocar {peligro}, y no me lo pediste así. "
                    "Si de verdad quieres, dímelo con esas palabras.")

        from . import acciones
        hechos = []
        estado("actuando")
        try:
            for accion, objetivo, texto in pasos:
                hechos.append(self._hacer(acciones, accion, objetivo, texto))
        except acciones.pyautogui.FailSafeException:
            hechos.append("🛑 paré: llevaste el mouse a una esquina")
        finally:
            estado("")

        # ¿Pasó algo? (la captura no incluye las ventanas de Éter ni el cursor)
        time.sleep(1.2)
        movido = pantalla.cambio(frame, self.capturar())
        logger.info(f"Interacción: cambió {movido:.1%} de la pantalla")
        if movido < 0.003:
            return ("🖱️ " + "; ".join(hechos) + ", pero no vi que cambiara nada en tu pantalla. "
                    "Quizá no le atiné: dime el nombre exacto o dónde está (arriba, en la barra de tareas…).")
        return "🖱️ " + "; ".join(hechos) + "." + (f"\n\n{respuesta}" if respuesta else "")

    MAX_PASOS_TAREA = 8

    def tarea(self, instruccion, consultar_modelo, estado=lambda e: None, lanzar=None) -> str:
        """
        Tarea de varios pasos ("abre mi navegador y busca X"): mira la pantalla, decide UN paso,
        lo hace y vuelve a mirar, hasta que el modelo diga que quedó o se acaben los pasos.
        """
        import os
        from . import accesibles, acciones, apps
        from .musica import ruta_opera
        lanzar = lanzar or os.startfile
        hechos, aviso, repetidos = [], "", {}
        ruta = ruta_opera()
        navegador = os.path.basename(os.path.dirname(ruta)) if ruta else ""
        for _ in range(self.MAX_PASOS_TAREA):
            frame = self.capturar()
            if frame is None:
                return "❌ No pude ver tu pantalla."
            self._accesibles = accesibles.barra_de_tareas(acciones.DESPLAZAMIENTO)
            lista = pantalla.detectados(frame) + self._accesibles
            try:
                d = json.loads(consultar_modelo(pantalla.pedido_tarea(instruccion, hechos, aviso, navegador),
                                                pantalla.imagenes(frame), pantalla.SISTEMA_TAREA,
                                                pantalla.ESQUEMA_TAREA))
            except Exception as e:
                logger.error(f"Tarea: {type(e).__name__}: {e}")
                return self._resumen_tarea(hechos, f"el modelo falló ({e})")
            logger.info(f"Tarea: {d.get('nota', '')[:160]}")
            if d.get("terminado"):
                return self._resumen_tarea(hechos, None)
            paso = pantalla.leer_paso(d.get("paso") or {}, frame, pantalla.ACCIONES_TAREA)
            if paso is None:
                aviso = "ese paso no servía (un clic necesita su punto); di otro"
                continue
            accion, objetivo, texto = paso
            logger.info(f"Tarea: paso → {accion} «{texto or (objetivo.que if objetivo else '')}» "
                        f"{objetivo.centro if objetivo else ''}")
            clave =(accion, texto, objetivo.centro if objetivo else None)
            repetidos[clave] = repetidos.get(clave, 0) + 1
            if repetidos[clave] > 2:
                return self._resumen_tarea(hechos, "me quedé repitiendo el mismo paso")

            if accion == "esperar":
                time.sleep(1.5)
                hechos.append("esperé a que cargara")
                aviso = ""
                continue
            if accion == "abrir_app":
                hecho = apps.abrir(texto or (objetivo.que if objetivo else ""), self._accesibles,
                                   picar=lambda o: self._picar(acciones, *o.centro), lanzar=lanzar)
                if not hecho:
                    aviso = f"no encontré la app «{texto}»; búscala en la pantalla o usa otro nombre"
                    continue
                hechos.append(hecho)
                aviso = ""
                time.sleep(2.5)                 # que abra
                continue

            if accion == "escribir":
                correcto = pantalla.escribir_ajeno(instruccion, texto)
                if correcto:
                    logger.info(f"Tarea: iba a escribir «{texto}», pero lo pedido es «{correcto}»")
                    texto = correcto
            if objetivo is not None:
                objetivo = self._precisar(objetivo, frame, lista, consultar_modelo)
                malo = pantalla.en_titulo_y_no_portada([(accion, objetivo, texto)], lista)
                if malo:
                    aviso = f"en x={malo[0] / frame.shape[1] * 1000:.0f}, y={malo[1] / frame.shape[0] * 1000:.0f} hay {malo[2]}"
                    continue
                if accion == "doble_clic" and pantalla.es_barra_de_tareas(objetivo.centro[1], frame.shape[0]):
                    accion = "clic"
            peligro = pantalla.riesgo_no_pedido(instruccion, [(accion, objetivo, texto)])
            if peligro:
                return self._resumen_tarea(hechos, f"tendría que tocar {peligro} y no me lo pediste así")

            estado("actuando")
            try:
                hecho = self._hacer(acciones, accion, objetivo, texto)
            except acciones.pyautogui.FailSafeException:
                return self._resumen_tarea(hechos, "llevaste el mouse a una esquina")
            finally:
                estado("")
            time.sleep(1.2)
            movido = pantalla.cambio(frame, self.capturar())
            aviso = "" if movido >= 0.003 or accion == "escribir" else \
                f"después de «{hecho}» la pantalla no cambió; quizá no era ahí"
            hechos.append(hecho)
        return self._resumen_tarea(hechos, f"llegué al límite de {self.MAX_PASOS_TAREA} pasos")

    @staticmethod
    def _resumen_tarea(hechos, problema):
        lista = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(hechos))
        if problema is None:
            return "🖱️ Listo:\n" + lista if hechos else "🖱️ Ya estaba hecho."
        return (f"🖱️ Hice:\n{lista}\n\n" if hechos else "🖱️ No hice nada: ") + f"me detuve porque {problema}."

    def _app_de_la_barra(self, instruccion, consultar_modelo):
        """'abre minecraft' cuando en la barra se llama 'TLauncher': el modelo elige entre los nombres reales."""
        apps = [o for o in self._accesibles if not pantalla.ES_SISTEMA_BARRA.match(o.texto)]
        if not apps:
            return None
        try:
            nombre = pantalla.leer_app_barra(consultar_modelo(
                pantalla.pedido_app_barra(instruccion, [o.texto for o in apps]), [],
                pantalla.SISTEMA_APP_BARRA, pantalla.ESQUEMA_APP_BARRA))
        except Exception as e:
            logger.warning(f"Interacción: no pude elegir en la barra ({e})")
            return None
        elegido = next((o for o in apps if o.texto == nombre), None)
        if elegido:
            logger.info(f"Interacción: en la barra de tareas «{instruccion}» es «{elegido.texto}»")
            return elegido, "clic"
        return None

    @staticmethod
    def _verificar(instruccion, pasos, frame, consultar_modelo, accesibles_=(), lista_textos=()):
        """Revisa de cerca cada punto donde se va a picar. Devuelve (x, y, que_es) del primero que no es, o None."""
        from . import accesibles
        for accion, objetivo, texto in pasos:
            if objetivo is None or accion in ("tecla", "desplazar"):
                continue
            x, y = objetivo.centro
            # Solo con un nombre confiable: el de Windows o el texto que leen tus algoritmos.
            # (Reconocer un ícono por su dibujo es justo lo que el modelo hace mal.)
            nombre = accesibles.nombre_en(x, y, accesibles_)
            if nombre:
                que_es, aspecto = nombre, "botón de la barra de tareas"
            elif lista_textos and pantalla.texto_en(x, y, lista_textos):
                que_es, aspecto = pantalla.texto_en(x, y, lista_textos), "texto en pantalla (leído por OCR)"
            else:
                continue
            try:
                coincide = pantalla.leer_comparar(consultar_modelo(
                    pantalla.pedido_comparar(instruccion, objetivo.que or objetivo.texto, que_es, aspecto), [],
                    pantalla.SISTEMA_COMPARAR, pantalla.ESQUEMA_COMPARAR))
            except Exception as e:
                logger.warning(f"Interacción: no pude verificar ({e})")
                continue
            logger.info(f"Interacción: verificación en ({x}, {y}): «{que_es}» coincide={coincide}")
            if not coincide:
                return x, y, que_es or "otra cosa"
        return None

    @staticmethod
    def _precisar(objetivo, frame, lista, consultar_modelo):
        """Segundo vistazo con zoom alrededor del punto del modelo; luego tus algoritmos lo centran."""
        if objetivo is None or objetivo.tipo != "punto":
            return objetivo
        x, y = objetivo.centro
        caja = pantalla.recorte(frame, x, y)
        try:
            bruto = consultar_modelo(pantalla.pedido_zoom(objetivo.texto), pantalla.imagen_recorte(frame, caja),
                                     pantalla.SISTEMA_ZOOM, pantalla.ESQUEMA_ZOOM)
            punto = pantalla.leer_zoom(bruto, caja)
        except Exception as e:
            logger.warning(f"Interacción: el zoom falló ({e}); uso el primer punto")
            punto = None
        if punto:
            logger.info(f"Interacción: zoom {objetivo.texto!r}: ({x}, {y}) → ({punto[0]:.0f}, {punto[1]:.0f})")
            objetivo = pantalla.Objetivo((int(punto[0]), int(punto[1]), 1, 1), objetivo.texto, "punto", objetivo.que,
                                         objetivo.clase)
        return pantalla.ajustar(objetivo, lista, frame)

    def _picar(self, acciones, x, y, boton="left", veces=1):
        """Clic que no cae sobre una ventana de Éter, con su pulso de color."""
        from . import accesibles
        px, py = acciones.a_pantalla(x, y)
        escondidas = []
        try:
            if accesibles.ventana_de_eter_en(px, py):
                escondidas = accesibles.apartar_eter(px, py)
                time.sleep(0.25)        # que Windows termine de quitarla antes del clic
        except Exception as e:
            logger.debug(f"Interacción: no pude revisar las ventanas de Éter ({e})")
        acciones.clic(x, y, boton=boton, veces=veces)
        if self.pulso:
            self.pulso(px, py)
        if escondidas:
            time.sleep(0.4)
            accesibles.volver_a_mostrar(escondidas)

    def _hacer(self, acciones, accion, objetivo, texto):
        donde = objetivo.describir() if objetivo else ""
        if accion in ("clic", "doble_clic", "clic_derecho"):
            x, y = objetivo.centro
            self._picar(acciones, x, y, boton="right" if accion == "clic_derecho" else "left",
                        veces=2 if accion == "doble_clic" else 1)
            hecho = {"clic": "clic", "doble_clic": "doble clic", "clic_derecho": "clic derecho"}[accion]
            resultado = f"{hecho} en {donde}"
        elif accion == "escribir":
            if objetivo:
                self._picar(acciones, *objetivo.centro)
                time.sleep(0.2)
                if objetivo.clase == "campo_texto":
                    acciones.tecla("ctrl+a")        # si la barra ya tenía algo, se reemplaza
            acciones.escribir(texto)
            resultado = f"escribí «{texto}»" + (f" en {donde}" if donde else "")
        elif accion == "tecla":
            acciones.tecla(texto)
            resultado = f"tecla {texto}"
        else:
            x, y = objetivo.centro if objetivo else (960, 540)
            acciones.desplazar(x, y, "abajo" if "abajo" in texto.lower() else "arriba")
            resultado = f"desplacé hacia {'abajo' if 'abajo' in texto.lower() else 'arriba'}"
        time.sleep(0.35)
        return resultado
