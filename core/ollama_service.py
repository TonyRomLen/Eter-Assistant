"""
Servicio centralizado de Ollama.
✅ Singleton: una sola cola global para TODO el programa.
✅ Modos: rápido, inteligente, profundo, visión.
✅ Prioridades: chat > visión > términos.
✅ NUNCA rechaza peticiones: las encola.
"""

import base64
import json
import os
import re
import threading
import time
from collections import deque
from typing import Callable, Optional
from dataclasses import dataclass, field
from enum import IntEnum

import requests

from utils.logger import logger


# ============================================================
# PRIORIDADES (menor = más prioritario)
# ============================================================
class OllamaPriority(IntEnum):
    CHAT = 0          # Respuesta directa al usuario
    VISION = 1        # Visión (usuario viendo pantalla)
    TERM_DEF = 2      # Definiciones de términos (background)
    BACKGROUND = 3    # Cualquier cosa secundaria


# ============================================================
# MODOS DE PROCESAMIENTO
# ============================================================
class OllamaMode(IntEnum):
    RAPIDO = 0        # Búsqueda breve (3 pág), respuesta corta
    INTELIGENTE = 1   # Búsqueda normal (6 pág), personalidad completa
    PROFUNDO = 2      # Búsqueda extensa (15+ pág), análisis completo
    VISION = 3        # Para interpretar descripciones de pantalla
    CODIGO = 4        # Programación con Qwen Coder, sin búsqueda


# Modelo de cada tarea. Lo que elija el usuario se guarda en data/modelos.json
MODELOS_DEFECTO = {
    "general": "llama3.1:8b",       # charla y resumen de búsquedas
    "codigo": "qwen2.5-coder:7b",
    "vision": "qwen3.5:9b",         # pone contexto a las figuras detectadas; "" = apagado
}
RUTA_MODELOS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "modelos.json")

# Configuración por modo. Los tiempos incluyen cargar el modelo en la GPU (~1 min)
MODE_CONFIG = {
    OllamaMode.RAPIDO: {
        "timeout": 120,
        "num_predict": 400,
        "temperature": 0.7,
        "top_p": 0.85,
        "incluir_historial": False,
        "personalidad_completa": False,
        "sistema_prompt_largo": False,
    },
    OllamaMode.INTELIGENTE: {
        "timeout": 180,
        "num_predict": 900,
        "temperature": 0.8,
        "top_p": 0.9,
        "incluir_historial": True,
        "personalidad_completa": True,
        "sistema_prompt_largo": True,
    },
    OllamaMode.PROFUNDO: {
        "timeout": 300,
        "num_predict": 2000,
        "temperature": 0.8,
        "top_p": 0.9,
        "incluir_historial": True,
        "personalidad_completa": True,
        "sistema_prompt_largo": True,
    },
    OllamaMode.VISION: {
        "timeout": 240,
        "num_predict": 1200,
        "temperature": 0.2,
        "top_p": 0.9,
        "incluir_historial": False,
        "personalidad_completa": False,
        "sistema_prompt_largo": False,
    },
    OllamaMode.CODIGO: {
        "rol": "codigo",
        "timeout": 240,
        "num_predict": 3000,
        "temperature": 0.2,
        "top_p": 0.9,
        "incluir_historial": True,
        "personalidad_completa": False,
        "sistema_prompt_largo": False,
    },
}


# ============================================================
# PETICIÓN
# ============================================================
@dataclass(order=True)
class OllamaRequest:
    priority: int
    request_id: int = field(compare=False)
    prompt: str = field(compare=False)
    modo: OllamaMode = field(compare=False)
    system_prompt: Optional[str] = field(compare=False, default=None)
    contexto_extra: str = field(compare=False, default="")
    historial: list = field(compare=False, default_factory=list)
    callback_exito: Callable = field(compare=False, default=None)
    callback_error: Callable = field(compare=False, default=None)
    etiqueta: str = field(compare=False, default="")
    modelo: Optional[str] = field(compare=False, default=None)
    temperatura: Optional[float] = field(compare=False, default=None)
    imagenes: list = field(compare=False, default_factory=list)     # JPEG
    formato: Optional[dict] = field(compare=False, default=None)    # esquema JSON de la respuesta


# ============================================================
# SERVICIO
# ============================================================
class OllamaService:
    """
    Servicio único de Ollama para todo Éter.
    - Cola de prioridad.
    - Procesa UNA petición a la vez.
    - Llama callbacks en el hilo trabajador.
    """

    _instance = None
    _lock = threading.Lock()

    # 127.0.0.1 y no "localhost": en Windows este último añade 2 s a cada llamada
    OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
    OLLAMA_TAGS = "http://127.0.0.1:11434/api/tags"
    OLLAMA_SHOW = "http://127.0.0.1:11434/api/show"
    NUM_CTX = 8192      # igual para todos: cambiarlo obliga a recargar el modelo

    def __new__(cls):
        """Singleton."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._cola = deque()
        self._cola_lock = threading.Lock()
        self._evento_nueva_peticion = threading.Event()
        self._request_counter = 0
        self._procesando = False
        self._worker_thread = None
        self._corriendo = False

        self._ollama_disponible_cache = None
        self._ultimo_check = 0

        self._capacidades = {}
        self.modelos = dict(MODELOS_DEFECTO)
        try:
            with open(RUTA_MODELOS, encoding="utf-8") as f:
                guardados = json.load(f)
            self.modelos.update({k: v for k, v in guardados.items() if k in self.modelos})
        except (OSError, ValueError):
            pass                    # primera vez: se usan los de defecto

        logger.info("OllamaService inicializado (singleton, 4 modos)")

    # ============================================================
    # API PÚBLICA
    # ============================================================
    def check_disponible(self, forzar: bool = False) -> bool:
        """Verifica si Ollama está corriendo. Cachea por 5 segundos."""
        ahora = time.time()
        if not forzar and self._ollama_disponible_cache is not None:
            if ahora - self._ultimo_check < 5:
                return self._ollama_disponible_cache

        try:
            r = requests.get(self.OLLAMA_TAGS, timeout=2)
            self._ollama_disponible_cache = (r.status_code == 200)
        except Exception:
            self._ollama_disponible_cache = False

        self._ultimo_check = ahora
        return self._ollama_disponible_cache

    # ============================================================
    # MODELOS
    # ============================================================
    def modelo_para(self, modo: OllamaMode) -> str:
        return self.modelos[MODE_CONFIG[modo].get("rol", "general")]

    def listar_modelos(self) -> list:
        try:
            datos = requests.get(self.OLLAMA_TAGS, timeout=3).json()
            return sorted(m["name"] for m in datos["models"])
        except Exception as e:
            logger.error(f"No se pudieron listar los modelos: {e}")
            return []

    def capacidades(self, modelo: str) -> list:
        """['completion', 'tools', 'thinking'...]. [] si no se pudo saber."""
        if modelo not in self._capacidades:
            try:
                r = requests.post(self.OLLAMA_SHOW, json={"model": modelo}, timeout=5)
                r.raise_for_status()
                self._capacidades[modelo] = r.json().get("capabilities", [])
            except Exception as e:
                logger.warning(f"No se pudo consultar {modelo}: {e}")
                return []
        return self._capacidades[modelo]

    def cambiar_modelo(self, rol: str, modelo: str):
        self.modelos[rol] = modelo
        logger.info(f"🧠 Modelo de {rol}: {modelo}")
        try:
            with open(RUTA_MODELOS, "w", encoding="utf-8") as f:
                json.dump(self.modelos, f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.error(f"No se pudo guardar {RUTA_MODELOS}: {e}")

    def encolar(
        self,
        prompt: str,
        callback_exito: Callable,
        callback_error: Callable = None,
        prioridad: OllamaPriority = OllamaPriority.CHAT,
        modo: OllamaMode = OllamaMode.INTELIGENTE,
        system_prompt: Optional[str] = None,
        contexto_extra: str = "",
        historial: Optional[list] = None,
        etiqueta: str = "",
        modelo: Optional[str] = None,
        temperatura: Optional[float] = None,
        imagenes: Optional[list] = None,
        formato: Optional[dict] = None,
    ) -> int:
        """
        Encola una petición a Ollama. Devuelve el request_id.
        NUNCA rechaza: siempre encola.
        """
        with self._cola_lock:
            self._request_counter += 1
            req_id = self._request_counter

            request = OllamaRequest(
                priority=int(prioridad),
                request_id=req_id,
                prompt=prompt,
                modo=modo,
                system_prompt=system_prompt,
                contexto_extra=contexto_extra,
                historial=historial or [],
                callback_exito=callback_exito,
                callback_error=callback_error or (lambda err: logger.error(f"Ollama error: {err}")),
                etiqueta=etiqueta or f"req_{req_id}",
                modelo=modelo,
                temperatura=temperatura,
                imagenes=imagenes or [],
                formato=formato,
            )
            self._cola.append(request)
            self._reordenar_cola()

            if not self._corriendo:
                self._arrancar_worker()

            logger.info(
                f"📥 Ollama encolado [id={req_id}, prio={prioridad.name}, "
                f"modo={modo.name}, cola={len(self._cola)}]"
            )

        self._evento_nueva_peticion.set()
        return req_id

    def cancelar_todo(self):
        """Limpia la cola (útil al cerrar)."""
        with self._cola_lock:
            n = len(self._cola)
            self._cola.clear()
            if n > 0:
                logger.info(f"🧹 Ollama cola limpiada ({n} peticiones canceladas)")

    def stats(self) -> dict:
        """Info de depuración."""
        with self._cola_lock:
            return {
                "cola": len(self._cola),
                "procesando": self._procesando,
                "worker_activo": self._corriendo,
                "disponible": self._ollama_disponible_cache,
            }

    # ============================================================
    # INTERNOS
    # ============================================================
    def _reordenar_cola(self):
        """Reordena por prioridad (menor número = más prioritario)."""
        lista = list(self._cola)
        lista.sort(key=lambda r: (r.priority, r.request_id))
        self._cola.clear()
        self._cola.extend(lista)

    def _arrancar_worker(self):
        """Arranca el hilo trabajador (una sola vez)."""
        if self._corriendo:
            return
        self._corriendo = True
        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            daemon=True,
            name="OllamaWorker"
        )
        self._worker_thread.start()
        logger.info("🔄 Ollama worker arrancado")

    def _worker_loop(self):
        """Procesa peticiones de la cola UNA A LA VEZ."""
        while self._corriendo:
            self._evento_nueva_peticion.wait(timeout=1.0)
            self._evento_nueva_peticion.clear()

            if not self._corriendo:
                break

            request = None
            with self._cola_lock:
                if self._cola:
                    request = self._cola.popleft()

            if request is None:
                continue

            self._procesando = True
            try:
                self._procesar(request)
            except Exception as e:
                logger.error(f"Ollama worker error con id={request.request_id}: {e}")
                try:
                    request.callback_error(str(e))
                except Exception as cb_e:
                    logger.error(f"Error en callback_error: {cb_e}")
            finally:
                self._procesando = False

        logger.info("🛑 Ollama worker detenido")

    def _procesar(self, request: OllamaRequest):
        """Hace la llamada HTTP a Ollama y dispara el callback."""
        cfg = MODE_CONFIG[request.modo]

        logger.info(
            f"🚀 Ollama procesando [id={request.request_id}, "
            f"prio={OllamaPriority(request.priority).name}, "
            f"modo={request.modo.name}, etiqueta={request.etiqueta}]"
        )

        if not self.check_disponible():
            request.callback_error("Ollama no está corriendo. Inicialo con `ollama serve`.")
            return

        mensajes = []

        if request.system_prompt:
            mensajes.append({"role": "system", "content": request.system_prompt})

        if request.contexto_extra:
            mensajes.append({
                "role": "system",
                "content": request.contexto_extra
            })

        if cfg["incluir_historial"] and request.historial:
            mensajes.extend(request.historial)

        mensaje = {"role": "user", "content": request.prompt}
        if request.imagenes:
            mensaje["images"] = [base64.b64encode(i).decode() for i in request.imagenes]
        mensajes.append(mensaje)

        modelo = request.modelo or self.modelo_para(request.modo)
        cuerpo = {
            "model": modelo,
            "messages": mensajes,
            "stream": False,
            "options": {
                "temperature": cfg["temperature"] if request.temperatura is None else request.temperatura,
                "top_p": cfg["top_p"],
                "num_predict": cfg["num_predict"],
                "num_ctx": self.NUM_CTX,
            },
        }
        if request.formato:
            cuerpo["format"] = request.formato
        if "thinking" in self.capacidades(modelo):
            cuerpo["think"] = False     # si no, gasta la respuesta razonando en voz alta

        try:
            t0 = time.time()
            r = requests.post(
                self.OLLAMA_URL,
                json=cuerpo,
                timeout=cfg["timeout"]
            )
            dt = time.time() - t0

            if r.status_code == 404:
                request.callback_error(
                    f"Falta el modelo {modelo}. Instálalo con `ollama pull {modelo}`.")
                return
            if r.status_code != 200:
                logger.error(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
                request.callback_error(f"Ollama respondió con error {r.status_code}")
                return

            data = r.json()
            respuesta = data.get("message", {}).get("content", "")
            respuesta = re.sub(r"<think>.*?</think>", "", respuesta, flags=re.DOTALL).strip()

            if not respuesta:
                request.callback_error("Ollama devolvió una respuesta vacía.")
                return

            if request.modo == OllamaMode.CODIGO and data.get("done_reason") == "length":
                if respuesta.count("```") % 2:
                    respuesta += "\n```"
                respuesta += "\n✂️ Se cortó por lo largo. Escribe `continúa` y sigo."

            logger.info(
                f"✅ Ollama respondió [id={request.request_id}] "
                f"({modelo}, {len(respuesta)} chars en {dt:.1f}s)"
            )
            logger.info(f"🔔 [DIAG] Llamando callback_exito para id={request.request_id}...")
            try:
                request.callback_exito(respuesta)
                logger.info(f"🔔 [DIAG] callback_exito ejecutado OK para id={request.request_id}")
            except Exception as e:
                logger.error(f"🔔 [DIAG] ERROR en callback_exito: {e}")
                import traceback
                logger.error(traceback.format_exc())

        except requests.exceptions.Timeout:
            logger.error(f"Timeout de Ollama [id={request.request_id}] después de {cfg['timeout']}s")
            request.callback_error(
                f"Ollama tardó demasiado en responder (timeout de {cfg['timeout']}s). "
                f"Intenta con el modo rápido o reformula la pregunta."
            )
        except requests.exceptions.ConnectionError:
            logger.error(f"Sin conexión a Ollama [id={request.request_id}]")
            request.callback_error("No se pudo conectar a Ollama. Verifica que esté corriendo.")
        except Exception as e:
            logger.error(f"Error inesperado en Ollama [id={request.request_id}]: {e}")
            request.callback_error(f"Error inesperado: {e}")


# ============================================================
# SINGLETON GLOBAL
# ============================================================
ollama_service = OllamaService()