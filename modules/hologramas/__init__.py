"""
Hologramas: cámara con figuras de luz que creas con la voz y mueves con las manos.

vn_act.py   tu VnAct (YuNet, seguimiento, identidad, manos)
texturas.py texturas matemáticas · luz.py modelo de energía y color · figuras.py mallas
modelos.py  figuras de varias piezas: armar, abrir, guardar, STL · disenador.py las inventa con Qwen · escultor.py modo exacto, con el modelo 3D
fisica.py   gravedad y choques · medidas.py cotas y estirar · paneles.py hora, sistema, música y respuestas
gestos.py   señales con las manos · mirada.py pupila y flechas
permisos.py de quién es cada mano y a quién obedecer · rostro.py la firma de una cara, con pura matemática
cuerpo.py   dónde están tu cabeza, pecho y manos: anclar figuras y qué va delante · fichas.py qué se pone dónde · mango.py por dónde se agarra
comandos.py frases → órdenes · sistema.py une todo en un hilo

sistema.py se importa al abrir los hologramas (carga mediapipe); aquí solo lo ligero.
"""

from .comandos import interpretar

__all__ = ["interpretar"]
