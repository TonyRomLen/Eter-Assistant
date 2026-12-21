"""
Módulo de Búsqueda de Archivos para Éter
"""

import os
import sys
import re
import subprocess
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from utils.logger import logger


class FileSearch:
    """Motor de búsqueda de archivos del sistema"""
    
    def __init__(self):
        self.index = {}
        self.excluded_dirs = [
            "System Volume Information",
            "$Recycle.Bin",
            "Windows",
            "Program Files",
            "Program Files (x86)",
            "AppData",
            "Application Data",
            "Local Settings"
        ]
        self.excluded_extensions = [
            ".dll", ".exe", ".msi", ".sys", ".bin", ".tmp", ".log"
        ]
        
        # Extensiones de archivos
        self.file_types = {
            "document": [".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md"],
            "spreadsheet": [".xls", ".xlsx", ".csv", ".ods"],
            "presentation": [".ppt", ".pptx", ".odp"],
            "image": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp"],
            "video": [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"],
            "audio": [".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg"],
            "code": [".py", ".js", ".html", ".css", ".java", ".cpp", ".c", ".go", ".rs"],
            "data": [".json", ".xml", ".yaml", ".yml", ".csv", ".tsv"],
            "archive": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"]
        }
    
    # ============================================================
    # BÚSQUEDA CON PUNTAJE
    # ============================================================
    # Carpetas de programas, entornos y cachés: miles de archivos que no son "tuyos"
    SALTAR = {
        "node_modules", "__pycache__", "site-packages", "dist-packages", "venv", ".venv", "env",
        "miniconda", "miniconda3", "anaconda3", "conda", "Lib", "AppData", "Windows", "WindowsApps",
        "Program Files", "Program Files (x86)", "ProgramData", "$Recycle.Bin", "$WinREAgent",
        "System Volume Information", "Recovery", "PerfLogs", "MSOCache", "Config.Msi", "cache", "Cache",
    }

    def raices(self):
        """Dónde buscar, en orden: tu carpeta de usuario, el resto de C: y los otros discos."""
        home = os.path.expanduser("~")
        salida = [home]
        sistema = os.path.splitdrive(home)[0] + "\\"
        try:
            for nombre in sorted(os.listdir(sistema)):
                ruta = os.path.join(sistema, nombre)
                if (os.path.isdir(ruta) and nombre not in self.SALTAR and nombre not in self.excluded_dirs
                        and nombre.lower() not in ("users", "usuarios") and not nombre.startswith(("$", "."))):
                    salida.append(ruta)
        except OSError:
            pass
        if sys.platform == "win32":
            import ctypes
            mascara = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                letra = f"{chr(65 + i)}:\\"
                if mascara >> i & 1 and letra != sistema and ctypes.windll.kernel32.GetDriveTypeW(letra) == 3:
                    salida.append(letra)        # 3 = disco fijo
        return salida

    @staticmethod
    def _norm(texto):
        texto = unicodedata.normalize("NFD", texto.lower())
        return "".join(c for c in texto if unicodedata.category(c) != "Mn")

    def puntaje(self, nombre, consulta):
        """0 = no coincide. Más alto = mejor: nombre exacto > empieza igual > contiene > todas las palabras."""
        n, q = self._norm(nombre), self._norm(consulta).strip(" \"'")
        if not q:
            return 1
        base = os.path.splitext(n)[0]
        if q in (n, base):
            return 100
        if n.startswith(q):
            return 85
        if re.search(r"(?:^|[^a-z0-9])" + re.escape(q), n):
            return 75
        if len(q) >= 3 and q in n:
            return 60
        palabras = [p for p in re.split(r"[\s_\-.]+", q) if p]
        def esta(p):
            return (p in n) if len(p) >= 3 else bool(re.search(r"(?:^|[^a-z0-9])" + re.escape(p), n))
        hallados = sum(esta(p) for p in palabras)
        if palabras and hallados == len(palabras):
            return 50
        if len(palabras) > 1 and hallados >= max(2, len(palabras) - 1):
            return 25
        return 0

    def buscar(self, consulta="", extensiones=(), raices=None, dias=None, max_results=50, segundos=25):
        """
        Recorre las carpetas y devuelve los mejores resultados (no los primeros que salen).
        extensiones: (".pdf",...) para filtrar. dias: solo modificados en los últimos N días.
        """
        limite_fecha = time.time() - dias * 86400 if dias is not None else None
        fin = time.monotonic() + segundos
        candidatos = []
        for raiz in raices or self.raices():
            for root, dirs, files in os.walk(raiz):
                dirs[:] = [d for d in dirs if d not in self.SALTAR and d not in self.excluded_dirs
                           and not d.startswith((".", "$"))]
                for archivo in files:
                    ext = os.path.splitext(archivo)[1].lower()
                    if extensiones and ext not in extensiones:
                        continue
                    if not extensiones and ext in self.excluded_extensions and not consulta:
                        continue
                    p = self.puntaje(archivo, consulta)
                    if not p:
                        continue
                    ruta = os.path.join(root, archivo)
                    try:
                        mtime = os.path.getmtime(ruta)
                    except OSError:
                        continue
                    if limite_fecha is not None and mtime < limite_fecha:
                        continue
                    # Más cerca de la raíz y más reciente: un poco mejor
                    candidatos.append((p - ruta.count(os.sep) * 0.3, mtime, ruta))
                if time.monotonic() > fin:
                    logger.warning(f"Búsqueda de archivos: corté a los {segundos} s")
                    break
            if time.monotonic() > fin:
                break
        candidatos.sort(key=lambda c: (-c[0], -c[1]))
        salida = []
        for p, _, ruta in candidatos[:max_results]:
            info = self._get_file_info(ruta)
            if info:
                info["score"] = round(p, 1)
                salida.append(info)
        return salida

    def search_files(self, query, max_results=50):
        return self.buscar(query, max_results=max_results)

    def search_recent(self, query="", days=1, max_results=50):
        return self.buscar(query, dias=days, max_results=max_results)

    def search_in_path(self, query, path, max_results=50):
        if not os.path.exists(path):
            return []
        if not os.path.isdir(path):
            info = self._get_file_info(path) if self.puntaje(os.path.basename(path), query) else None
            return [info] if info else []
        return self.buscar(query, raices=[path], max_results=max_results)

    def find_file_by_name(self, name, max_results=10):
        return self.buscar(name, max_results=max_results)

    def search_by_type(self, file_type, max_results=50):
        extensiones = tuple(e for t, exts in self.file_types.items()
                            if file_type in t or file_type in exts for e in exts)
        return self.buscar("", extensiones=extensiones, max_results=max_results) if extensiones else []

    def _match_file(self, filename, query):
        """
        Verifica si un archivo coincide con la consulta
        """
        if not query:
            return True
        
        filename_lower = filename.lower()
        query_lower = query.lower()
        
        # Búsqueda exacta con comillas
        if query.startswith('"') and query.endswith('"'):
            exact = query[1:-1].lower()
            return exact in filename_lower
        
        # Búsqueda por extensión
        if query.startswith('.'):
            return filename_lower.endswith(query_lower)
        
        # Búsqueda por tipo
        for ftype, exts in self.file_types.items():
            if query_lower in ftype:
                for ext in exts:
                    if filename_lower.endswith(ext):
                        return True
        
        # Búsqueda por palabras clave
        keywords = query_lower.split()
        for keyword in keywords:
            if len(keyword) > 2 and keyword in filename_lower:
                return True
        
        return False
    
    def _get_file_info(self, path):
        """
        Obtiene información de un archivo
        """
        try:
            if not os.path.exists(path):
                return None
            
            stat = os.stat(path)
            
            # Formatear tamaño
            size = stat.st_size
            if size < 1024:
                size_str = f"{size} B"
            elif size < 1024 * 1024:
                size_str = f"{size / 1024:.1f} KB"
            elif size < 1024 * 1024 * 1024:
                size_str = f"{size / (1024 * 1024):.1f} MB"
            else:
                size_str = f"{size / (1024 * 1024 * 1024):.2f} GB"
            
            # Obtener extensión
            ext = os.path.splitext(path)[1].lower()
            
            return {
                'name': os.path.basename(path),
                'path': path,
                'extension': ext,
                'size': size_str,
                'size_bytes': size,
                'modified': datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                'created': datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M"),
                'type': self._get_file_type(ext)
            }
        except Exception as e:
            print(f"Error obteniendo info de {path}: {e}")
            return None
    
    def _get_file_type(self, ext):
        """
        Obtiene el tipo de archivo basado en la extensión
        """
        for ftype, exts in self.file_types.items():
            if ext in exts:
                return ftype
        return "other"
    
    def get_file_preview(self, path, max_lines=5):
        """
        Obtiene una vista previa del contenido de un archivo de texto
        """
        try:
            # Verificar extensión de texto
            text_extensions = ['.txt', '.py', '.js', '.html', '.css', '.md', '.json', '.xml', '.csv']
            ext = os.path.splitext(path)[1].lower()
            
            if ext not in text_extensions:
                return None
            
            # Leer primeras líneas
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                lines = []
                for i, line in enumerate(f):
                    if i >= max_lines:
                        break
                    lines.append(line.strip())
                
                if not lines:
                    return "(archivo vacío)"
                
                return ' '.join(lines)[:200] + ("..." if len(' '.join(lines)) > 200 else "")
        
        except Exception as e:
            return None
    def open_file(self, path):
        """
        Abre un archivo en el sistema
        """
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":  # macOS
                subprocess.run(["open", path], check=True)
            else:  # Linux
                subprocess.run(["xdg-open", path], check=True)
            logger.info(f"Archivo abierto: {path}")
            return True
        except Exception as e:
            logger.error(f"Error abriendo archivo: {e}")
            return False