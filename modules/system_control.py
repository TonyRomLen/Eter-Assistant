"""
Control del Sistema para Éter
Volumen, ventanas y audio
"""

import os
import sys
import subprocess
import webbrowser
from urllib.parse import quote_plus
from utils.logger import logger

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
    logger.warning("psutil no instalado. Algunas funciones de sistema no disponibles.")

try:
    import pyautogui
    HAS_PYAUTOGUI = True
except ImportError:
    HAS_PYAUTOGUI = False
    logger.warning("pyautogui no instalado. Organización de ventanas no disponible.")


class SystemControl:
    """Control del sistema para Éter"""

    def __init__(self):
        self.volume_step = 10
        self._volume_interface = None
        self._init_volume()
        logger.info("SystemControl inicializado")

    def _init_volume(self):
        """Inicializa la interfaz de volumen de Windows"""
        if sys.platform != "win32":
            return
        
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._volume_interface = cast(interface, POINTER(IAudioEndpointVolume))
        except Exception as e:
            logger.error(f"Error inicializando volumen: {e}")
            self._volume_interface = None

    # ----- VOLUMEN -----

    def set_volume(self, level):
        """Establece el volumen del sistema (0-100)"""
        try:
            level = max(0, min(100, level))
            if self._volume_interface is not None:
                self._volume_interface.SetMasterVolumeLevelScalar(level / 100.0, None)
                return f"🔊 Volumen establecido al {level}%"
            else:
                return "⚠️ Control de volumen no disponible"
        except Exception as e:
            logger.error(f"Error ajustando volumen: {e}")
            return f"❌ Error ajustando volumen: {e}"

    def volume_up(self, step=None):
        """Sube el volumen"""
        if step is None:
            step = self.volume_step
        try:
            current = self.get_volume()
            if current is not None:
                new_level = min(100, current + step)
                return self.set_volume(new_level)
            return "❌ No se pudo obtener el volumen actual"
        except Exception as e:
            return f"❌ Error subiendo volumen: {e}"

    def volume_down(self, step=None):
        """Baja el volumen"""
        if step is None:
            step = self.volume_step
        try:
            current = self.get_volume()
            if current is not None:
                new_level = max(0, current - step)
                return self.set_volume(new_level)
            return "❌ No se pudo obtener el volumen actual"
        except Exception as e:
            return f"❌ Error bajando volumen: {e}"

    def get_volume(self):
        """Obtiene el volumen actual"""
        try:
            if self._volume_interface is not None:
                return int(self._volume_interface.GetMasterVolumeLevelScalar() * 100)
            return None
        except:
            return None

    def mute(self):
        """Silencia el audio"""
        try:
            if self._volume_interface is not None:
                self._volume_interface.SetMute(True, None)
                return "🔇 Audio silenciado"
            return "⚠️ Silenciar no disponible"
        except Exception as e:
            return f"❌ Error silenciando: {e}"

    def unmute(self):
        """Activa el audio"""
        try:
            if self._volume_interface is not None:
                self._volume_interface.SetMute(False, None)
                return "🔊 Audio activado"
            return "⚠️ Activar audio no disponible"
        except Exception as e:
            return f"❌ Error activando audio: {e}"

    # ----- REPRODUCCIÓN DE YOUTUBE -----

    def play_youtube(self, query):
        """Abre YouTube y busca/reproduce"""
        url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        webbrowser.open(url)
        return f"▶️ Buscando '{query}' en YouTube"

    def play_music(self, query):
        """Busca música en YouTube Music"""
        url = f"https://music.youtube.com/search?q={quote_plus(query)}"
        webbrowser.open(url)
        return f"🎵 Buscando música '{query}' en YouTube Music"

    # ----- ORGANIZACIÓN DE VENTANAS -----

    def snap_window(self, direction):
        """Organiza la ventana activa usando atajos de Windows"""
        if not HAS_PYAUTOGUI:
            return "⚠️ pyautogui no instalado. Instala con: pip install pyautogui"
        
        try:
            key_map = {
                "left": "left",
                "right": "right",
                "top": "up",
                "bottom": "down"
            }
            
            if direction not in key_map:
                return f"❌ Dirección '{direction}' no válida. Usa: left, right, top, bottom"
            
            pyautogui.hotkey('win', key_map[direction])
            return f"🖥️ Ventana movida a la {direction}"
            
        except Exception as e:
            logger.error(f"Error organizando ventana: {e}")
            return f"❌ Error organizando ventana: {e}"

    def snap_to_corner(self, corner):
        """Mueve la ventana a una esquina"""
        if not HAS_PYAUTOGUI:
            return "⚠️ pyautogui no instalado"
        
        try:
            import time
            
            if "left" in corner:
                pyautogui.hotkey('win', 'left')
                time.sleep(0.1)
            elif "right" in corner:
                pyautogui.hotkey('win', 'right')
                time.sleep(0.1)
            
            if "top" in corner or "arriba" in corner:
                pyautogui.hotkey('win', 'up')
                time.sleep(0.1)
            elif "bottom" in corner or "abajo" in corner:
                pyautogui.hotkey('win', 'down')
                time.sleep(0.1)
            
            return f"🖥️ Ventana movida a la esquina {corner}"
            
        except Exception as e:
            logger.error(f"Error moviendo ventana a esquina: {e}")
            return f"❌ Error moviendo ventana: {e}"

    def maximize_window(self):
        """Maximiza la ventana activa"""
        if not HAS_PYAUTOGUI:
            return "⚠️ pyautogui no instalado"
        try:
            pyautogui.hotkey('win', 'up')
            return "🖥️ Ventana maximizada"
        except Exception as e:
            return f"❌ Error maximizando: {e}"

    def minimize_window(self):
        """Minimiza la ventana activa"""
        if not HAS_PYAUTOGUI:
            return "⚠️ pyautogui no instalado"
        try:
            pyautogui.hotkey('win', 'down')
            return "🖥️ Ventana minimizada"
        except Exception as e:
            return f"❌ Error minimizando: {e}"