"""
Administrador de Ventanas de Éter (Nueva Versión)
Lista, organiza, maximiza, minimiza y controla ventanas específicas por número
"""

import os
import re
import json
import subprocess
from typing import List, Dict, Optional, Tuple

from utils.logger import logger

# Intentar importar librerías de control de ventanas de Windows
try:
    import pygetwindow as gw
    HAS_PYGETWINDOW = True
except ImportError:
    HAS_PYGETWINDOW = False
    logger.warning("pygetwindow no instalado. El control de ventanas será limitado.")

try:
    import pyautogui
    HAS_PYAUTOGUI = True
except ImportError:
    HAS_PYAUTOGUI = False
    logger.warning("pyautogui no instalado. El control de ventanas será limitado.")


class WindowManager:
    """Control total de ventanas: lista, organiza, maximiza, minimiza y cierra"""

    def __init__(self):
        self.ventanas_cache = []  # Cache de la última lista de ventanas
        self.screen_width = 0
        self.screen_height = 0
        self._actualizar_resolucion_pantalla()
        logger.info("WindowManager (v2) inicializado con control total")

    def _actualizar_resolucion_pantalla(self):
        """Obtiene la resolución de la pantalla principal"""
        try:
            if HAS_PYAUTOGUI:
                self.screen_width, self.screen_height = pyautogui.size()
            else:
                # Fallback si pyautogui no está
                self.screen_width, self.screen_height = 1920, 1080
        except:
            self.screen_width, self.screen_height = 1920, 1080

    # ============================================================
    # LISTADO DE VENTANAS
    # ============================================================

    def listar_ventanas(self) -> List[Dict]:
        """
        Obtiene una lista completa y numerada de todas las ventanas abiertas.
        Retorna: Lista de diccionarios con 'id', 'titulo', 'handle', 'rect', 'activa'
        """
        ventanas = []
        
        if not HAS_PYGETWINDOW:
            logger.error("pygetwindow no está instalado. No se pueden listar ventanas.")
            return []

        try:
            # Obtener todas las ventanas
            todas = gw.getAllWindows()
            
            # Filtrar ventanas invisibles o sin título
            index = 1
            for win in todas:
                try:
                    titulo = win.title
                    if titulo and titulo.strip() and win.visible:
                        ventanas.append({
                            "id": index,
                            "titulo": titulo,
                            "handle": win._hWnd,  # Handle de Windows
                            "rect": (win.left, win.top, win.width, win.height),
                            "activa": win.isActive
                        })
                        index += 1
                except:
                    continue

        except Exception as e:
            logger.error(f"Error listando ventanas: {e}")
            return []

        # Guardar en caché para operaciones posteriores
        self.ventanas_cache = ventanas
        return ventanas

    def formatear_lista(self) -> str:
        """Formatea la lista de ventanas para mostrarla en el chat"""
        ventanas = self.listar_ventanas()
        
        if not ventanas:
            return "❌ No se encontraron ventanas abiertas o visibles."

        resultado = "🪟 **Ventanas abiertas:**\n\n"
        
        for v in ventanas:
            id_ = v["id"]
            titulo = v["titulo"]
            activa = v["activa"]
            
            # Limpiar título de navegadores
            for nav in [" - Google Chrome", " - Microsoft Edge", " - Firefox", " - Brave", " - Opera"]:
                if nav in titulo:
                    titulo = titulo.replace(nav, "").strip()
            
            # Emojis según contenido
            emoji = "🪟"
            if "youtube" in titulo.lower() or "video" in titulo.lower():
                emoji = "🎬"
            elif "google" in titulo.lower() or "buscar" in titulo.lower():
                emoji = "🔍"
            elif "wikipedia" in titulo.lower() or "wiki" in titulo.lower():
                emoji = "📚"
            elif "github" in titulo.lower():
                emoji = "💻"
            elif "facebook" in titulo.lower() or "twitter" in titulo.lower():
                emoji = "💬"
            
            if activa:
                resultado += f"`{id_:2}`. {emoji} **{titulo}** ⭐ *(activa)*\n"
            else:
                resultado += f"`{id_:2}`. {emoji} {titulo}\n"
        
        resultado += f"\n📊 **Total:** {len(ventanas)} ventanas"
        resultado += "\n💡 Usa `modo [1-3] ventanas [IDs]` para organizarlas."
        
        return resultado

    def buscar_ventana(self, query: str) -> List[Dict]:
        """Busca ventanas que coincidan con una consulta"""
        ventanas = self.listar_ventanas()
        query_lower = query.lower()
        resultados = []
        
        for v in ventanas:
            titulo = v.get("titulo", "").lower()
            if query_lower in titulo:
                resultados.append(v)
        
        return resultados

    def formatear_busqueda(self, query: str) -> str:
        """Formatea los resultados de búsqueda de ventanas"""
        resultados = self.buscar_ventana(query)
        
        if not resultados:
            return f"❌ No encontré ventanas que coincidan con '{query}'."
        
        resultado = f"🔍 **Ventanas que coinciden con '{query}':**\n\n"
        for v in resultados:
            id_ = v["id"]
            titulo = v["titulo"]
            activa = v["activa"]
            
            # Limpiar título
            for nav in [" - Google Chrome", " - Microsoft Edge", " - Firefox", " - Brave", " - Opera"]:
                if nav in titulo:
                    titulo = titulo.replace(nav, "").strip()
            
            if activa:
                resultado += f"`{id_:2}`. ⭐ **{titulo}** *(activa)*\n"
            else:
                resultado += f"`{id_:2}`. {titulo}\n"
        
        return resultado

    # ============================================================
    # CONTROL DE VENTANAS POR ID
    # ============================================================

    def _obtener_ventana_por_id(self, id_: int) -> Optional[Dict]:
        """Obtiene una ventana de la caché por su ID"""
        if not self.ventanas_cache:
            self.listar_ventanas()
        
        for v in self.ventanas_cache:
            if v["id"] == id_:
                return v
        return None

    def _obtener_objeto_ventana(self, id_: int):
        """Obtiene el objeto Window de pygetwindow por su ID"""
        if not HAS_PYGETWINDOW:
            return None
        
        ventana_info = self._obtener_ventana_por_id(id_)
        if not ventana_info:
            return None
        
        handle = ventana_info["handle"]
        try:
            # Buscar el objeto Window por su handle
            for win in gw.getAllWindows():
                if win._hWnd == handle:
                    return win
        except:
            return None
        return None

    # ============================================================
    # MODOS DE ORGANIZACIÓN
    # ============================================================

    def aplicar_modo(self, modo: int, ids_ventanas: List[int]) -> str:
        """
        Aplica un modo de organización a las ventanas especificadas.
        
        Modos:
        1: 2 ventanas 50/50
        2: 3 ventanas 33/33/34 (horizontal)
        3: 4 ventanas en cuadrícula 2x2
        """
        if not HAS_PYGETWINDOW or not HAS_PYAUTOGUI:
            return "⚠️ pygetwindow o pyautogui no están instalados. No se pueden organizar ventanas."

        if modo == 1:
            return self._modo_50_50(ids_ventanas)
        elif modo == 2:
            return self._modo_33_33_33(ids_ventanas)
        elif modo == 3:
            return self._modo_2x2(ids_ventanas)
        else:
            return f"❌ Modo '{modo}' no disponible. Usa: 1 (50/50), 2 (33/33/33), 3 (2x2)."

    def _modo_50_50(self, ids_ventanas: List[int]) -> str:
        """2 ventanas 50/50"""
        if len(ids_ventanas) != 2:
            return "❌ El modo 50/50 requiere exactamente 2 ventanas."
        
        # Obtener objetos ventana
        ventanas = []
        for id_ in ids_ventanas:
            win = self._obtener_objeto_ventana(id_)
            if win:
                ventanas.append(win)
            else:
                return f"❌ No se encontró la ventana con ID {id_}."
        
        # Aplicar redimensionamiento
        w = self.screen_width // 2
        h = self.screen_height
        
        try:
            ventanas[0].moveTo(0, 0)
            ventanas[0].resizeTo(w, h)
            
            ventanas[1].moveTo(w, 0)
            ventanas[1].resizeTo(w, h)
        except Exception as e:
            logger.error(f"Error en modo 50/50: {e}")
            return f"❌ Error aplicando modo 50/50: {e}"
        
        return f"✅ Modo 50/50 aplicado a ventanas {ids_ventanas[0]} y {ids_ventanas[1]}."

    def _modo_33_33_33(self, ids_ventanas: List[int]) -> str:
        """3 ventanas 33/33/34 horizontal"""
        if len(ids_ventanas) != 3:
            return "❌ El modo 33/33/33 requiere exactamente 3 ventanas."
        
        ventanas = []
        for id_ in ids_ventanas:
            win = self._obtener_objeto_ventana(id_)
            if win:
                ventanas.append(win)
            else:
                return f"❌ No se encontró la ventana con ID {id_}."
        
        w1 = int(self.screen_width * 0.333)
        w2 = int(self.screen_width * 0.333)
        w3 = self.screen_width - w1 - w2
        h = self.screen_height
        
        try:
            ventanas[0].moveTo(0, 0)
            ventanas[0].resizeTo(w1, h)
            
            ventanas[1].moveTo(w1, 0)
            ventanas[1].resizeTo(w2, h)
            
            ventanas[2].moveTo(w1 + w2, 0)
            ventanas[2].resizeTo(w3, h)
        except Exception as e:
            logger.error(f"Error en modo 33/33/33: {e}")
            return f"❌ Error aplicando modo 33/33/33: {e}"
        
        return f"✅ Modo 33/33/33 aplicado a ventanas {ids_ventanas}."

    def _modo_2x2(self, ids_ventanas: List[int]) -> str:
        """4 ventanas en cuadrícula 2x2"""
        if len(ids_ventanas) != 4:
            return "❌ El modo 2x2 requiere exactamente 4 ventanas."
        
        ventanas = []
        for id_ in ids_ventanas:
            win = self._obtener_objeto_ventana(id_)
            if win:
                ventanas.append(win)
            else:
                return f"❌ No se encontró la ventana con ID {id_}."
        
        w = self.screen_width // 2
        h = self.screen_height // 2
        
        try:
            ventanas[0].moveTo(0, 0)
            ventanas[0].resizeTo(w, h)
            
            ventanas[1].moveTo(w, 0)
            ventanas[1].resizeTo(w, h)
            
            ventanas[2].moveTo(0, h)
            ventanas[2].resizeTo(w, h)
            
            ventanas[3].moveTo(w, h)
            ventanas[3].resizeTo(w, h)
        except Exception as e:
            logger.error(f"Error en modo 2x2: {e}")
            return f"❌ Error aplicando modo 2x2: {e}"
        
        return f"✅ Modo 2x2 aplicado a ventanas {ids_ventanas}."

    # ============================================================
    # ACCIONES INDIVIDUALES (Maximizar, Minimizar, Cerrar)
    # ============================================================

    def maximizar_ventana(self, id_: int) -> str:
        """Maximiza una ventana específica por su ID"""
        win = self._obtener_objeto_ventana(id_)
        if not win:
            return f"❌ No se encontró la ventana con ID {id_}."
        
        try:
            win.maximize()
            return f"🖥️ Ventana {id_} maximizada."
        except Exception as e:
            logger.error(f"Error maximizando ventana {id_}: {e}")
            return f"❌ Error maximizando ventana {id_}."

    def minimizar_ventana(self, id_: int) -> str:
        """Minimiza una ventana específica por su ID"""
        win = self._obtener_objeto_ventana(id_)
        if not win:
            return f"❌ No se encontró la ventana con ID {id_}."
        
        try:
            win.minimize()
            return f"🖥️ Ventana {id_} minimizada."
        except Exception as e:
            logger.error(f"Error minimizando ventana {id_}: {e}")
            return f"❌ Error minimizando ventana {id_}."

    def cerrar_ventana(self, id_: int) -> str:
        """Cierra una ventana específica por su ID"""
        win = self._obtener_objeto_ventana(id_)
        if not win:
            return f"❌ No se encontró la ventana con ID {id_}."
        
        try:
            win.close()
            return f"🖥️ Ventana {id_} cerrada."
        except Exception as e:
            logger.error(f"Error cerrando ventana {id_}: {e}")
            return f"❌ Error cerrando ventana {id_}."

    # ============================================================
    # PROCESAMIENTO DE COMANDOS COMPLEJOS DESDE CHAT
    # ============================================================

    def procesar_comando_ventanas(self, texto: str) -> str:
        """
        Procesa comandos complejos del tipo:
        "modo 1 ventanas 3 y 1"
        "maximizar ventana 4"
        "minimizar todas"
        "cerrar ventana 2"
        """
        texto_lower = texto.lower().strip()

        # --- 1. Modos de organización ---
        match_modo = re.search(r"modo\s+(\d+)\s+ventanas?\s+([\d\s,y]+)", texto_lower)
        if match_modo:
            modo = int(match_modo.group(1))
            # Extraer IDs: "3 y 1" -> [3, 1], o "3, 1" -> [3, 1]
            ids_str = match_modo.group(2)
            ids_str = ids_str.replace("y", ",").replace(" ", "")
            ids = [int(x) for x in ids_str.split(",") if x.strip().isdigit()]
            return self.aplicar_modo(modo, ids)

        # --- 2. Maximizar específica ---
        match_max = re.search(r"maximizar\s+ventana\s+(\d+)", texto_lower)
        if match_max:
            return self.maximizar_ventana(int(match_max.group(1)))

        # --- 3. Minimizar específica ---
        match_min = re.search(r"minimizar\s+ventana\s+(\d+)", texto_lower)
        if match_min:
            return self.minimizar_ventana(int(match_min.group(1)))

        # --- 4. Minimizar todas ---
        if "minimizar todas" in texto_lower:
            if not HAS_PYGETWINDOW:
                return "⚠️ pygetwindow no instalado."
            try:
                for win in gw.getAllWindows():
                    if win.visible:
                        win.minimize()
                return "🖥️ Todas las ventanas minimizadas."
            except Exception as e:
                return f"❌ Error minimizando todas: {e}"

        # --- 5. Cerrar específica ---
        match_cerrar = re.search(r"cerrar\s+ventana\s+(\d+)", texto_lower)
        if match_cerrar:
            return self.cerrar_ventana(int(match_cerrar.group(1)))

        return "❌ No entendí el comando de ventanas. Usa: `modo 1 ventanas 3 y 1`, `maximizar ventana 4`, etc."