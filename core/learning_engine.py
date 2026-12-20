"""
Motor de Aprendizaje de Éter - Nueva Versión
Reemplaza el sistema de archivos JSON por SQLite
"""

import re
from datetime import datetime
from modules.memory_db import MemoryDB
from utils.logger import logger


class LearningEngine:
    """Motor de aprendizaje y reconocimiento de intenciones"""

    def __init__(self, db=None):
        # ✅ Inyección de dependencias: si nos pasan una DB, la usamos
        self.db = db if db is not None else MemoryDB()
        self.contexto_actual = {
            "nombre_usuario": self.db.obtener_contexto("nombre_usuario"),
            "ultimo_tema": self.db.obtener_contexto("ultimo_tema"),
            "estado_emocional": self.db.obtener_contexto("estado_emocional") or "neutral"
        }
        logger.info("LearningEngine (v2) inicializado con SQLite")

    def reconocer_intencion(self, texto):
        texto_limpio = texto.lower().strip()

        patrones_nombre = ["me llamo", "mi nombre es", "soy", "me dicen", "llámame"]
        for patron in patrones_nombre:
            if patron in texto_limpio:
                match = re.search(rf"{patron}\s+(\w+)", texto_limpio)
                if match:
                    nombre = match.group(1).capitalize()
                    self.contexto_actual["nombre_usuario"] = nombre
                    self.db.guardar_contexto("nombre_usuario", nombre)
                    logger.info(f"📝 Nombre de usuario aprendido: {nombre}")
                    return "nombre"

        emociones_positivas = ["feliz", "contento", "alegre", "genial", "bien", "excelente"]
        emociones_negativas = ["triste", "mal", "cansado", "enojado", "frustrado", "estresado"]

        for emo in emociones_positivas:
            if emo in texto_limpio:
                self.contexto_actual["estado_emocional"] = "positivo"
                self.db.guardar_contexto("estado_emocional", "positivo")
                break
        else:
            for emo in emociones_negativas:
                if emo in texto_limpio:
                    self.contexto_actual["estado_emocional"] = "negativo"
                    self.db.guardar_contexto("estado_emocional", "negativo")
                    break

        comando_info = self.db.buscar_comando_por_frase(texto_limpio)
        if comando_info:
            logger.info(f"🎯 Comando reconocido: {comando_info['comando']} desde '{texto}'")
            return comando_info["accion"]

        return "conversacion"

    # ============================================================
    # DETECCIÓN DE TEMA PERSISTENTE
    # ============================================================

    def detectar_tema(self, texto):
        """Detecta el tema de la conversación para mantener el contexto"""
        texto_limpio = texto.lower().strip()

        temas = {
            "programacion": ["python", "código", "codigo", "programa", "programar", "desarrollar", "bug", "software", "c++", "java", "javascript"],
            "videojuegos": ["juego", "juegos", "gamer", "playstation", "xbox", "steam", "nintendo", "minecraft", "fortnite", "gta", "roblox", "multijugador", "rpg"],
            "música": ["música", "musica", "canción", "cancion", "rock", "pop", "rap", "reggaeton", "banda", "concierto"],
            "películas": ["película", "pelicula", "cine", "serie", "netflix", "disney", "marvel", "dc", "actor", "actriz"],
            "tecnología": ["tecnología", "tecnologia", "celular", "iphone", "android", "computadora", "laptop", "tablet", "inteligencia artificial", "ia"],
            "deportes": ["fútbol", "futbol", "basketball", "béisbol", "beisbol", "tenis", "deporte", "mundial", "liga", "jugador"],
            "cocina": ["cocinar", "receta", "comida", "restaurante", "chef", "ingredientes", "desayuno", "cena", "almuerzo"],
            "viajes": ["viaje", "vacaciones", "playa", "montaña", "hotel", "avión", "avion", "turismo", "destino"],
            "ciencia": ["ciencia", "física", "fisica", "química", "quimica", "biología", "biologia", "universo", "planeta", "espacio"],
            "educación": ["escuela", "colegio", "universidad", "examen", "estudio", "estudiar", "clase", "profesor", "maestro", "tarea"],
            "finanzas": ["dinero", "inversión", "inversion", "bolsa", "criptomonedas", "bitcoin", "ahorrar", "banco", "impuestos"],
            "moda": ["ropa", "moda", "diseñador", "diseñadora", "tendencia", "zapatos", "camisa", "pantalón"]
        }

        for tema, palabras in temas.items():
            if any(p in texto_limpio for p in palabras):
                logger.info(f"📚 Tema detectado: {tema}")
                self.contexto_actual["ultimo_tema"] = tema
                self.db.guardar_contexto("ultimo_tema", tema)
                return tema

        # Si no detecta un tema nuevo, mantiene el último tema que había
        return self.contexto_actual.get("ultimo_tema")

    def aprender_palabra(self, palabra, contexto=""):
        palabra_limpia = palabra.lower().strip()
        if len(palabra_limpia) < 3:
            return False

        existente = self.db.obtener_palabra(palabra_limpia)
        if not existente:
            self.db.guardar_palabra(
                palabra=palabra_limpia,
                categoria="aprendida",
                contexto=contexto
            )
            logger.info(f"📖 Nueva palabra aprendida (sin definir): '{palabra_limpia}'")
            return True
        return False

    def aprender_sinonimo_comando(self, texto_usuario, comando_real):
        texto_limpio = texto_usuario.lower().strip()
        self.db.registrar_comando(comando_real, comando_real)
        self.db.aprender_sinonimo(texto_limpio, comando_real)
        logger.info(f"✅ Sinónimo aprendido: '{texto_limpio}' → '{comando_real}'")
        return True

    def obtener_nombre_usuario(self):
        return self.contexto_actual.get("nombre_usuario")

    def obtener_estado_emocional(self):
        return self.contexto_actual.get("estado_emocional", "neutral")

    def obtener_tema_actual(self):
        return self.contexto_actual.get("ultimo_tema")