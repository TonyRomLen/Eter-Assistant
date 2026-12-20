"""
Módulo de Búsqueda de Archivos para Éter
"""

import os
import sys
import re
import subprocess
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
    
    def search_files(self, query, max_results=50):
        """
        Busca archivos en el sistema que coincidan con la consulta
        
        Args:
            query: Término de búsqueda
            max_results: Número máximo de resultados
            
        Returns:
            Lista de diccionarios con información de archivos
        """
        results = []
        search_dir = os.path.expanduser("~")
        
        try:
            for root, dirs, files in os.walk(search_dir):
                # Saltar directorios excluidos
                dirs[:] = [d for d in dirs if d not in self.excluded_dirs]
                
                # Verificar si hay demasiados resultados
                if len(results) >= max_results * 2:
                    break
                
                for file in files:
                    # Verificar extensión excluida
                    ext = os.path.splitext(file)[1].lower()
                    if ext in self.excluded_extensions:
                        continue
                    
                    # Coincidencia con la consulta
                    if self._match_file(file, query):
                        path = os.path.join(root, file)
                        result = self._get_file_info(path)
                        if result:
                            results.append(result)
                            if len(results) >= max_results:
                                break
        
        except Exception as e:
            print(f"Error en búsqueda: {e}")
        
        # Ordenar por relevancia (más reciente primero)
        results.sort(key=lambda x: x.get('modified', ''), reverse=True)
        
        return results[:max_results]
    
    def search_by_type(self, file_type, max_results=50):
        """
        Busca archivos por tipo
        """
        results = []
        search_dir = os.path.expanduser("~")
        
        # Detectar extensiones para el tipo
        extensions = []
        for ftype, exts in self.file_types.items():
            if file_type in ftype or file_type in exts:
                extensions.extend(exts)
        
        if not extensions:
            return []
        
        try:
            for root, dirs, files in os.walk(search_dir):
                dirs[:] = [d for d in dirs if d not in self.excluded_dirs]
                
                if len(results) >= max_results * 2:
                    break
                
                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in extensions:
                        path = os.path.join(root, file)
                        result = self._get_file_info(path)
                        if result:
                            results.append(result)
                            if len(results) >= max_results:
                                break
        
        except Exception as e:
            print(f"Error en búsqueda por tipo: {e}")
        
        results.sort(key=lambda x: x.get('modified', ''), reverse=True)
        return results[:max_results]
    
    def search_recent(self, query="", days=1, max_results=50):
        """
        Busca archivos recientes
        """
        results = []
        search_dir = os.path.expanduser("~")
        cutoff = datetime.now() - timedelta(days=days)
        
        try:
            for root, dirs, files in os.walk(search_dir):
                dirs[:] = [d for d in dirs if d not in self.excluded_dirs]
                
                if len(results) >= max_results * 2:
                    break
                
                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in self.excluded_extensions:
                        continue
                    
                    path = os.path.join(root, file)
                    
                    try:
                        mtime = datetime.fromtimestamp(os.path.getmtime(path))
                        if mtime >= cutoff:
                            if not query or self._match_file(file, query):
                                result = self._get_file_info(path)
                                if result:
                                    results.append(result)
                                    if len(results) >= max_results:
                                        break
                    except:
                        continue
        
        except Exception as e:
            print(f"Error en búsqueda reciente: {e}")
        
        results.sort(key=lambda x: x.get('modified', ''), reverse=True)
        return results[:max_results]
    
    def search_in_path(self, query, path, max_results=50):
        """
        Busca archivos en una ruta específica
        """
        results = []
        
        if not os.path.exists(path):
            return []
        
        if not os.path.isdir(path):
            # Si es un archivo, verificar si coincide
            if self._match_file(os.path.basename(path), query):
                result = self._get_file_info(path)
                return [result] if result else []
            return []
        
        try:
            for root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if d not in self.excluded_dirs]
                
                if len(results) >= max_results:
                    break
                
                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in self.excluded_extensions:
                        continue
                    
                    if self._match_file(file, query):
                        full_path = os.path.join(root, file)
                        result = self._get_file_info(full_path)
                        if result:
                            results.append(result)
                            if len(results) >= max_results:
                                break
        
        except Exception as e:
            print(f"Error en búsqueda en ruta: {e}")
        
        results.sort(key=lambda x: x.get('modified', ''), reverse=True)
        return results[:max_results]
    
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
    def find_file_by_name(self, name, max_results=10):
        """
        Busca archivos por nombre parcial y devuelve el primero que coincida
        """
        results = []
        search_dir = os.path.expanduser("~")
        name_lower = name.lower()

        try:
            for root, dirs, files in os.walk(search_dir):
                dirs[:] = [d for d in dirs if d not in self.excluded_dirs]

                if len(results) >= max_results:
                    break

                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in self.excluded_extensions:
                        continue

                    if name_lower in file.lower():
                        path = os.path.join(root, file)
                        result = self._get_file_info(path)
                        if result:
                            results.append(result)
                            if len(results) >= max_results:
                                break

        except Exception as e:
            logger.error(f"Error buscando por nombre: {e}")

        return results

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