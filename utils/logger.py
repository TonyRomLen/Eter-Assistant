"""
Sistema de Logging para Éter
"""

import os
import sys
import traceback
from datetime import datetime


class EterLogger:
    """Logger para el sistema Éter"""

    def __init__(self, log_file=None):
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        log_folder = os.path.join(base_dir, "logs")

        if log_file is None:
            log_file = os.path.join(log_folder, "eter.log")

        self.log_file = log_file
        self.ensure_log_dir()

    def ensure_log_dir(self):
        log_dir = os.path.dirname(self.log_file)
        if log_dir and not os.path.exists(log_dir):
            try:
                os.makedirs(log_dir)
            except:
                pass

    def log(self, message, level="INFO"):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_line = f"[{timestamp}] [{level}] {message}"

        print(log_line)

        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(log_line + "\n")
        except Exception:
            pass

    def info(self, message):
        self.log(message, "INFO")

    def debug(self, message):
        self.log(message, "DEBUG")

    def warning(self, message):
        self.log(message, "WARNING")

    def error(self, message):
        self.log(message, "ERROR")

    def exception(self, message):
        """Dentro de un except: el error con su traza."""
        self.log(f"{message}\n{traceback.format_exc()}", "ERROR")


# Logger global
logger = EterLogger()