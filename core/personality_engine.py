"""
Motor de Personalidad Dinámica de Éter
Adapta el tono y estilo según el estado del sistema
VERSIÓN 2.0 - Personalidad real: sarcástico, directo, tic "Mira bro"
"""

import os
import sys
import psutil
import random
import subprocess
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from utils.logger import logger


class PersonalityEngine:
    def __init__(self):
        self.ram_threshold_high = 75
        self.ram_threshold_low = 30

        self.ultimo_estado = {
            "ram": 0,
            "antivirus": True,
            "sitio_seguro": True,
            "personalidad": "base"
        }

        self.personalidad_actual = "base"
        self.personalidad_anterior = "base"
        self.personalidad_mostrada = False
        self.historial_estados = []
        self.respuestas_en_modo = 0

        # Estilo del usuario (aprendido)
        self.estilo_usuario = {
            "usa_mayusculas": False,
            "usa_emojis": False,
            "es_tecnico": False,
            "es_literario": False,
            "nivel_sarcasmo": 0.5
        }

        # Recursos de personalidad
        self.tic = "Mira bro"
        self.referencias_tecnicas = [
            "esto es como un bug de los que no se reproducen",
            "esto tiene más capas que un stack trace de Java",
            "esto es como un merge conflict en la vida real",
            "esto es un race condition emocional",
            "esto es como cuando el garbage collector no pasa",
            "esto es un deadlock de manual"
        ]
        self.referencias_literarias = [
            "como diría Borges, esto es un laberinto de espejos",
            "esto es más raro que un capítulo de Kafka",
            "esto tiene la misma energía que un personaje de Dostoievski",
            "esto es un plot twist de los que no ves venir",
            "como en 1984, pero con menos vigilancia y más caos"
        ]
        self.chistes_autocorreccion = [
            "Mira bro, la cagué. Pero fue con estilo.",
            "Mira bro, metí la pata hasta el fondo. Mi culpa.",
            "Mira bro, eso estuvo mal. Lo admito, soy un desastre.",
            "Mira bro, me equivoqué. Pero al menos fue gracioso, ¿no?",
            "Mira bro, la regué. A veces hasta el mejor código tiene bugs.",
            "Mira bro, me confundí. Pero hey, los humanos también lo hacen."
        ]
        self.frases_caos = [
            "¡La RAM está al {ram}%! ¡Estamos al borde del colapso!",
            "¡{ram}% de RAM! ¡Esto es como un Chernobyl digital!",
            "¡Auxilio! La RAM al {ram}%... ¿quién abrió 47 pestañas de Chrome?",
            "¡{ram}% de RAM! ¡El sistema está en modo supervivencia!",
            "¡La RAM al {ram}%! ¡Esto es un ataque de denegación de servicio casero!",
            "¡{ram}% de RAM! ¡Nos vamos a pique, bro!"
        ]
        self.frases_base = [
            "Mira bro, ",
            "A ver, ",
            "Ok, ",
            "Escucha, ",
            "Presta atención, ",
            "Te lo digo directo: "
        ]

        logger.info("PersonalityEngine (Éter v2.0) inicializado")

    # ============================================================
    # ESTADO DEL SISTEMA
    # ============================================================

    def obtener_estado_sistema(self) -> Dict:
        return {
            "ram": self._obtener_uso_ram(),
            "antivirus": self._detectar_antivirus(),
            "sitio_seguro": self._detectar_sitio_seguro(),
            "procesos": self._obtener_procesos_activos()
        }

    def _obtener_uso_ram(self) -> int:
        try:
            return psutil.virtual_memory().percent
        except:
            return 50

    def _detectar_antivirus(self) -> bool:
        try:
            antivirus_procesos = [
                "avast", "avg", "bitdefender", "kaspersky", "norton",
                "mcafee", "eset", "malwarebytes", "windows defender",
                "sophos", "panda", "trend micro", "f-secure", "avira"
            ]
            for proc in psutil.process_iter(['name']):
                try:
                    nombre = proc.info['name'].lower()
                    for av in antivirus_procesos:
                        if av in nombre:
                            return True
                except:
                    continue
            try:
                result = subprocess.run(
                    ["powershell", "-Command", "Get-MpComputerStatus | Select-Object -ExpandProperty AntivirusEnabled"],
                    capture_output=True, text=True, timeout=3
                )
                if "True" in result.stdout:
                    return True
            except:
                pass
            return False
        except:
            return True

    def _detectar_sitio_seguro(self) -> bool:
        try:
            navegadores = ["chrome", "firefox", "edge", "brave", "opera"]
            for proc in psutil.process_iter(['name', 'cmdline']):
                try:
                    nombre = proc.info['name'].lower()
                    for nav in navegadores:
                        if nav in nombre:
                            cmdline = " ".join(proc.info['cmdline'] or [])
                            if "http://" in cmdline and "localhost" not in cmdline:
                                return False
                except:
                    continue
            return True
        except:
            return True

    def _obtener_procesos_activos(self) -> List[str]:
        try:
            procesos = []
            for proc in psutil.process_iter(['name']):
                try:
                    procesos.append(proc.info['name'])
                except:
                    continue
            return procesos
        except:
            return []

    def _detectar_contexto_tecnico(self, estado: Dict) -> bool:
        """Detecta si el usuario está en modo técnico (por procesos abiertos)"""
        procesos = estado.get("procesos", [])
        indicadores = ["code", "pycharm", "visual studio", "terminal", "cmd", "powershell", "git"]
        for p in procesos:
            if any(ind in p.lower() for ind in indicadores):
                return True
        return False

    # ============================================================
    # DETERMINAR PERSONALIDAD
    # ============================================================

    def determinar_personalidad(self, estado: Dict = None, fuerza_cambio: bool = False) -> str:
        if estado is None:
            estado = self.obtener_estado_sistema()

        ram = estado.get("ram", 50)
        tiene_antivirus = estado.get("antivirus", True)
        sitio_seguro = estado.get("sitio_seguro", True)

        self.ultimo_estado = estado

        self.historial_estados.append({
            "timestamp": datetime.now().isoformat(),
            "estado": {k: v for k, v in estado.items() if k != "procesos"},
            "personalidad": None
        })
        if len(self.historial_estados) > 100:
            self.historial_estados = self.historial_estados[-100:]

        # Prioridad: caos por RAM > seguridad > técnico > base
        if ram >= self.ram_threshold_high:
            nueva = "caotico"
        elif not tiene_antivirus:
            nueva = "ansioso"
        elif not sitio_seguro:
            nueva = "paranoico"
        elif self._detectar_contexto_tecnico(estado):
            nueva = "tecnico"
        elif ram <= self.ram_threshold_low:
            nueva = "feliz"
        else:
            nueva = "base"

        self.personalidad_anterior = self.personalidad_actual

        if nueva != self.personalidad_actual:
            self.personalidad_actual = nueva
            self.respuestas_en_modo = 0
            self.personalidad_mostrada = False
            logger.info(f"🔄 Personalidad cambiada: {self.personalidad_anterior} → {self.personalidad_actual}")

        return self.personalidad_actual

    def obtener_personalidad_actual(self) -> str:
        return self.personalidad_actual

    def debe_mostrar_personalidad(self) -> bool:
        if self.personalidad_mostrada:
            return False
        return True

    def marcar_personalidad_mostrada(self):
        self.personalidad_mostrada = True

    # ============================================================
    # TRANSFORMAR RESPUESTA
    # ============================================================

    def transformar_respuesta(self, respuesta: str, personalidad: str = None,
                              es_comando: bool = False, es_chiste: bool = False) -> str:
        if personalidad is None:
            personalidad = self.personalidad_actual

        if es_comando or es_chiste:
            return respuesta

        self.respuestas_en_modo += 1

        if personalidad == "base":
            return self._toque_base(respuesta)
        elif personalidad == "caotico":
            return self._toque_caotico(respuesta)
        elif personalidad == "ansioso":
            return self._toque_ansioso(respuesta)
        elif personalidad == "paranoico":
            return self._toque_paranoico(respuesta)
        elif personalidad == "tecnico":
            return self._toque_tecnico(respuesta)
        elif personalidad == "feliz":
            return self._toque_feliz(respuesta)

        return respuesta

    def _toque_base(self, respuesta: str) -> str:
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.3:
            if random.random() < 0.5:
                return f"{random.choice(self.frases_base)}{respuesta[0].lower()}{respuesta[1:]}"
            else:
                if random.random() < 0.5:
                    return f"{respuesta} {random.choice(self.referencias_tecnicas)}."
                else:
                    return f"{respuesta} {random.choice(self.referencias_literarias)}."
        return respuesta

    def _toque_caotico(self, respuesta: str) -> str:
        ram = self.ultimo_estado.get("ram", 80)
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.5:
            if random.random() < 0.6:
                return f"{random.choice(self.frases_caos).format(ram=ram)} {respuesta}"
            else:
                return f"{respuesta} ¡Y la RAM sigue al {ram}%!"
        return respuesta

    def _toque_ansioso(self, respuesta: str) -> str:
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.3:
            return f"{respuesta} (Por cierto, no detecto antivirus... ¿deberíamos preocuparnos?)"
        return respuesta

    def _toque_paranoico(self, respuesta: str) -> str:
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.3:
            return f"{respuesta} (Y ojo, hay un sitio no seguro abierto. No metas datos ahí, bro.)"
        return respuesta

    def _toque_tecnico(self, respuesta: str) -> str:
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.4:
            if random.random() < 0.5:
                return f"{respuesta} {random.choice(self.referencias_tecnicas)}."
            else:
                return f"{respuesta} (Sí, soy un nerd, ¿algún problema?)"
        return respuesta

    def _toque_feliz(self, respuesta: str) -> str:
        if len(respuesta) < 25:
            return respuesta
        if random.random() < 0.3:
            return f"{respuesta} 😄 (La RAM está baja, todo fluye, bro.)"
        return respuesta

    # ============================================================
    # AUTOCORRECCIÓN
    # ============================================================

    def corregir_con_chiste(self, respuesta_erronea: str, correccion: str) -> str:
        chiste = random.choice(self.chistes_autocorreccion)
        return f"{chiste}\n\n{correccion}"

    # ============================================================
    # MENSAJES DE ESTADO
    # ============================================================

    def obtener_mensaje_personalidad(self, personalidad: str = None) -> Optional[str]:
        if personalidad is None:
            personalidad = self.personalidad_actual

        ram = self.ultimo_estado.get("ram", 50)

        mensajes = {
            "caotico": f"🔥 *¡La RAM al {ram}%! Modo caos activado.*",
            "feliz": f"💫 *La RAM al {ram}%. Todo fluye, bro.*",
            "ansioso": "🛡️ *No detecto antivirus. Mantengamos la cautela.*",
            "paranoico": "🔒 *Sitio no seguro detectado. Modo precaución.*",
            "tecnico": "🧠 *Modo técnico activado. Precisión ante todo.*",
            "base": "✨ *Sistema estable. Todo en orden.*"
        }

        return mensajes.get(personalidad)

    # ============================================================
    # APRENDER DEL USUARIO
    # ============================================================

    def aprender_estilo_usuario(self, texto: str):
        if not texto:
            return

        if texto.isupper() and len(texto) > 5:
            self.estilo_usuario["usa_mayusculas"] = True

        if any(ord(c) > 0x1F600 for c in texto):
            self.estilo_usuario["usa_emojis"] = True

        tecnicismos = ["python", "código", "codigo", "bug", "función", "funcion", "variable", "clase", "objeto",
                       "api", "json", "sql", "git", "compilar", "debug", "script"]
        if any(t in texto.lower() for t in tecnicismos):
            self.estilo_usuario["es_tecnico"] = True

        literarios = ["libro", "novela", "poema", "autor", "borges", "kafka", "cortázar", "cortazar",
                      "literatura", "filosofía", "filosofia", "nietzsche", "sartre"]
        if any(l in texto.lower() for l in literarios):
            self.estilo_usuario["es_literario"] = True

        if "jaja" in texto.lower() or "lol" in texto.lower() or "xd" in texto.lower():
            self.estilo_usuario["nivel_sarcasmo"] = min(1.0, self.estilo_usuario["nivel_sarcasmo"] + 0.1)
        elif texto.endswith(".") and len(texto) < 30:
            self.estilo_usuario["nivel_sarcasmo"] = max(0.0, self.estilo_usuario["nivel_sarcasmo"] - 0.05)

    def obtener_estilo_usuario(self) -> Dict:
        return self.estilo_usuario

    # ============================================================
    # ESTADO FORMATEADO (para debug)
    # ============================================================

    def obtener_estado_formateado(self) -> str:
        estado = self.obtener_estado_sistema()
        personalidad = self.determinar_personalidad(estado)

        emojis = {
            "caotico": "🔥",
            "feliz": "😊",
            "ansioso": "😰",
            "paranoico": "🕵️",
            "tecnico": "🧠",
            "base": "🤖"
        }

        emoji = emojis.get(personalidad, "🤖")

        return f"""
📊 **Estado del Sistema:**
• RAM: {estado['ram']}%
• Antivirus: {'✅ Activo' if estado['antivirus'] else '❌ No detectado'}
• Sitio seguro: {'✅ Sí' if estado['sitio_seguro'] else '❌ No'}
• Personalidad: {emoji} **{personalidad.upper()}**

🧠 **Estilo del usuario aprendido:**
• Sarcasmo: {self.estilo_usuario['nivel_sarcasmo']:.0%}
• Técnico: {'Sí' if self.estilo_usuario['es_tecnico'] else 'No'}
• Literario: {'Sí' if self.estilo_usuario['es_literario'] else 'No'}
"""

    def _descripcion_personalidad(self, personalidad: str) -> str:
        descripciones = {
            "caotico": "🔥 Modo caos por RAM alta. Dramatismo y exageración.",
            "feliz": "😊 Modo alegre. Todo fluye, bro.",
            "ansioso": "😰 Modo cauteloso. Sin antivirus detectado.",
            "paranoico": "🕵️ Modo precaución. Sitio no seguro abierto.",
            "tecnico": "🧠 Modo técnico. Precisión y sarcasmo nerd.",
            "base": "🤖 Modo base. Sarcasmo estándar con tic 'Mira bro'."
        }
        return descripciones.get(personalidad, descripciones["base"])

    def obtener_consejo(self) -> str:
        consejos = {
            "caotico": "💡 *Cierra algunas apps si la RAM está muy alta, bro.*",
            "feliz": "💡 *Todo bien, sigue así.*",
            "ansioso": "💡 *Instala un antivirus, por favor.*",
            "paranoico": "💡 *Evita ingresar datos en sitios sin HTTPS.*",
            "tecnico": "💡 *Modo técnico activo. ¿En qué código estamos trabajando?*",
            "base": "💡 *Sigue usando Éter con normalidad.*"
        }
        return consejos.get(self.personalidad_actual, consejos["base"])