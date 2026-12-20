"""
Módulo de Base de Datos Unificada para Éter
Persistencia con SQLite
"""

import os
import sys
import sqlite3
import json
from datetime import datetime
from contextlib import contextmanager
from utils.logger import logger


class MemoryDB:
    """Gestor de base de datos SQLite unificado para Éter"""

    def __init__(self, db_path: str = "data/eter.db"):
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        self.db_path = os.path.join(base_dir, db_path)

        self._ensure_db_dir()
        self._init_tables()
        logger.info(f"MemoryDB inicializado en: {self.db_path}")

    def _ensure_db_dir(self):
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)

    @contextmanager
    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.error(f"Error en DB: {e}")
            raise
        finally:
            conn.close()

    def _init_tables(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS palabras (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    palabra TEXT UNIQUE,
                    categoria TEXT,
                    definicion TEXT,
                    sinonimos TEXT,
                    contexto TEXT,
                    fecha_aprendizaje DATETIME DEFAULT CURRENT_TIMESTAMP,
                    frecuencia INTEGER DEFAULT 1
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS comandos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    comando TEXT UNIQUE,
                    accion TEXT,
                    frecuencia INTEGER DEFAULT 1,
                    ultimo_uso DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sinonimos_comandos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    frase TEXT UNIQUE,
                    comando_id INTEGER,
                    frecuencia INTEGER DEFAULT 1,
                    FOREIGN KEY (comando_id) REFERENCES comandos(id)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversaciones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usuario TEXT,
                    mensaje TEXT,
                    respuesta TEXT,
                    intencion TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS contexto_usuario (
                    clave TEXT PRIMARY KEY,
                    valor TEXT,
                    actualizado DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS temas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT UNIQUE,
                    descripcion TEXT,
                    respuesta_por_defecto TEXT
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS palabras_clave (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    palabra TEXT UNIQUE,
                    tema_id INTEGER,
                    FOREIGN KEY (tema_id) REFERENCES temas(id)
                )
            """)

            logger.info("Tablas de base de datos inicializadas correctamente")

    # ============================================================
    # MÉTODOS PARA PALABRAS
    # ============================================================

    def guardar_palabra(self, palabra, categoria="desconocida", definicion="", sinonimos=None, contexto=""):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO palabras (palabra, categoria, definicion, sinonimos, contexto)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(palabra) DO UPDATE SET
                    frecuencia = frecuencia + 1,
                    contexto = excluded.contexto
            """, (palabra, categoria, definicion, json.dumps(sinonimos or []), contexto))
            return cursor.lastrowid

    def obtener_palabra(self, palabra):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM palabras WHERE palabra = ?", (palabra,))
            row = cursor.fetchone()
            return dict(row) if row else None

    # ============================================================
    # MÉTODOS PARA COMANDOS Y SINÓNIMOS
    # ============================================================

    def registrar_comando(self, comando, accion):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO comandos (comando, accion)
                VALUES (?, ?)
                ON CONFLICT(comando) DO UPDATE SET
                    frecuencia = frecuencia + 1,
                    ultimo_uso = CURRENT_TIMESTAMP
            """, (comando, accion))
            return cursor.lastrowid

    def aprender_sinonimo(self, frase, comando):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM comandos WHERE comando = ?", (comando,))
            row = cursor.fetchone()
            if not row:
                return False
            comando_id = row[0]

            cursor.execute("""
                INSERT INTO sinonimos_comandos (frase, comando_id)
                VALUES (?, ?)
                ON CONFLICT(frase) DO UPDATE SET
                    frecuencia = frecuencia + 1
            """, (frase, comando_id))
            return True

    def buscar_comando_por_frase(self, frase):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT c.comando, c.accion 
                FROM comandos c
                JOIN sinonimos_comandos s ON c.id = s.comando_id
                WHERE ? LIKE '%' || s.frase || '%' OR s.frase LIKE '%' || ? || '%'
                ORDER BY s.frecuencia DESC, c.frecuencia DESC
                LIMIT 1
            """, (frase, frase))
            row = cursor.fetchone()
            return {"comando": row[0], "accion": row[1]} if row else None

    # ============================================================
    # MÉTODOS PARA CONTEXTO DEL USUARIO
    # ============================================================

    def guardar_contexto(self, clave, valor):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO contexto_usuario (clave, valor)
                VALUES (?, ?)
                ON CONFLICT(clave) DO UPDATE SET
                    valor = excluded.valor,
                    actualizado = CURRENT_TIMESTAMP
            """, (clave, valor))

    def obtener_contexto(self, clave):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT valor FROM contexto_usuario WHERE clave = ?", (clave,))
            row = cursor.fetchone()
            return row[0] if row else None

    # ============================================================
    # MÉTODOS PARA CONVERSACIONES
    # ============================================================

    def guardar_conversacion(self, usuario, mensaje, respuesta, intencion=None):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO conversaciones (usuario, mensaje, respuesta, intencion)
                VALUES (?, ?, ?, ?)
            """, (usuario, mensaje, respuesta, intencion))
            return cursor.lastrowid

    # ============================================================
    # MÉTODOS PARA EL CEREBRO SEMÁNTICO (TEMAS Y PALABRAS)
    # ============================================================

    def crear_tema(self, nombre, descripcion="", respuesta_por_defecto=""):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO temas (nombre, descripcion, respuesta_por_defecto)
                VALUES (?, ?, ?)
                ON CONFLICT(nombre) DO UPDATE SET
                    descripcion = excluded.descripcion,
                    respuesta_por_defecto = excluded.respuesta_por_defecto
            """, (nombre, descripcion, respuesta_por_defecto))
            return cursor.lastrowid

    def agregar_palabra_a_tema(self, palabra, nombre_tema):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM temas WHERE nombre = ?", (nombre_tema,))
            row = cursor.fetchone()
            if not row:
                return False
            tema_id = row[0]

            cursor.execute("""
                INSERT INTO palabras_clave (palabra, tema_id)
                VALUES (?, ?)
                ON CONFLICT(palabra) DO UPDATE SET
                    tema_id = excluded.tema_id
            """, (palabra.lower(), tema_id))
            return True

    def buscar_tema_por_palabra(self, palabra):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT t.nombre, t.respuesta_por_defecto
                FROM temas t
                JOIN palabras_clave p ON t.id = p.tema_id
                WHERE p.palabra = ?
            """, (palabra.lower(),))
            row = cursor.fetchone()
            if row:
                return {"nombre": row[0], "respuesta": row[1]}
            return None