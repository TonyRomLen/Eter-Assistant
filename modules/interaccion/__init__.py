"""
Módulo de interacción: Éter usa tu mouse y teclado sobre lo que hay en pantalla.

1. Captura la pantalla (sin las ventanas de Éter).
2. Si pides un texto que tus algoritmos leen tal cual ("dale clic a Guardar"), va directo.
3. Si no, el modelo de visión ve la pantalla limpia, entiende a qué te refieres y
   dice dónde está; tus algoritmos afinan el punto al centro del texto o figura.
4. Se ejecutan los pasos. Lo peligroso (borrar, pagar, enviar...) solo si lo pediste.
"""

import time

from utils.logger import logger
from modules.vision import comun
from . import pantalla


class Interaccion:
    def __init__(self, capturar=None):
        self.capturar = capturar or (lambda: comun.capturar_pantalla())

    def ejecutar(self, instruccion, consultar_modelo=None, estado=lambda e: None) -> str:
        """
        consultar_modelo(prompt, imagenes, sistema, esquema) -> str JSON (bloquea).
        estado("actuando") mientras usa el mouse, estado("") al terminar.
        """
        frame = self.capturar()
        if frame is None:
            return "❌ No pude ver tu pantalla."
        lista = pantalla.detectados(frame)
        atajo = pantalla.objetivo_por_texto(instruccion, lista)
        if atajo:
            objetivo, accion = atajo
            pasos, respuesta = [(accion, objetivo, "")], ""
            logger.info(f"Interacción: atajo por texto → {accion} {objetivo.describir()}")
        elif consultar_modelo is None:
            return "🖱️ No encontré ese texto en tu pantalla y no hay modelo de visión para buscarlo."
        else:
            try:
                bruto = consultar_modelo(pantalla.pedido(instruccion), pantalla.imagenes(frame),
                                         pantalla.SISTEMA, pantalla.ESQUEMA)
                pasos, respuesta = pantalla.leer_plan(bruto, frame, lista)
            except Exception as e:
                logger.error(f"Interacción: {type(e).__name__}: {e}")
                return f"❌ El modelo no pudo decidir qué tocar: {e}"
            pasos = [(accion, self._precisar(objetivo, frame, lista, consultar_modelo), texto)
                     for accion, objetivo, texto in pasos]

        alto = frame.shape[0]
        pasos = [("clic" if accion == "doble_clic" and objetivo and pantalla.es_barra_de_tareas(objetivo.centro[1], alto)
                  else accion, objetivo, texto) for accion, objetivo, texto in pasos]
        for accion, objetivo, texto in pasos:
            logger.info(f"Interacción: {accion} {objetivo.describir() if objetivo else texto} "
                        f"en {objetivo.centro if objetivo else '-'}")

        if not pasos:
            return f"🖱️ No hice nada: {respuesta or 'no encontré eso en tu pantalla.'}"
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
            objetivo = pantalla.Objetivo((int(punto[0]), int(punto[1]), 1, 1), objetivo.texto, "punto")
        return pantalla.ajustar(objetivo, lista, frame)

    @staticmethod
    def _hacer(acciones, accion, objetivo, texto):
        import time
        donde = objetivo.describir() if objetivo else ""
        if accion in ("clic", "doble_clic", "clic_derecho"):
            x, y = objetivo.centro
            acciones.clic(x, y, boton="right" if accion == "clic_derecho" else "left",
                          veces=2 if accion == "doble_clic" else 1)
            hecho = {"clic": "clic", "doble_clic": "doble clic", "clic_derecho": "clic derecho"}[accion]
            resultado = f"{hecho} en {donde}"
        elif accion == "escribir":
            if objetivo:
                acciones.clic(*objetivo.centro)
                time.sleep(0.2)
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
