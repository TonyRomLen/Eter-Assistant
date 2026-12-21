"""
Módulo de interacción: Éter usa tu mouse y teclado sobre lo que hay en pantalla.

1. Captura la pantalla (sin las ventanas de Éter).
2. Tus algoritmos de visión encuentran los objetivos: texto (OCR) y figuras.
3. Si pides un texto que se ve tal cual ("dale clic a Guardar"), va directo.
   Si no, el modelo de visión ve los objetivos numerados y elige cuáles usar.
4. Se ejecutan los pasos. Lo peligroso (borrar, pagar, enviar...) solo si lo pediste.
"""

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
        lista = pantalla.objetivos(frame)
        if not lista:
            return "🖱️ No encontré nada que se pueda tocar en tu pantalla."

        atajo = pantalla.objetivo_por_texto(instruccion, lista)
        if atajo:
            objetivo, accion = atajo
            pasos, respuesta = [(accion, objetivo, "")], ""
            logger.info(f"Interacción: atajo por texto → {accion} {objetivo.describir()}")
        elif consultar_modelo is None:
            return "🖱️ No encontré ese texto en tu pantalla y no hay modelo de visión para buscarlo."
        else:
            try:
                bruto = consultar_modelo(pantalla.pedido(instruccion, lista), pantalla.imagenes(frame, lista),
                                         pantalla.SISTEMA, pantalla.ESQUEMA)
                pasos, respuesta = pantalla.leer_plan(bruto, lista)
            except Exception as e:
                logger.error(f"Interacción: {type(e).__name__}: {e}")
                return f"❌ El modelo no pudo decidir qué tocar: {e}"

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
        return "🖱️ " + "; ".join(hechos) + "." + (f"\n\n{respuesta}" if respuesta else "")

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
