"""
Encargos de varios pasos: Éter deduce la sucesión, nadie se la escribe.

herramientas.py  lo que sabe hacer, en piezas sueltas y con límites
autocodigo.py    revisa su propio código y propone mejoras probadas, sin aplicarlas
planificador.py  el modelo decide qué pieza sigue viendo lo que pasó con la anterior
"""

from .planificador import Agente

__all__ = ["Agente"]
