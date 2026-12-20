"""
Motor de conversión nativa de notación científica a LaTeX.
Detección + conversión automática, sin depender del LLM.

ESTRATEGIA:
- MathJax entiende Unicode matemático nativamente, PERO `²` no lo trata
  como elevación. Así que convertimos super/subíndices Unicode a ^n/_n
  SOLO dentro de bloques matemáticos.
- El resto del texto queda intacto.
"""

import re

from utils.logger import logger


class LatexEngine:
    """Detector y wrapper de notación científica para LaTeX."""

    # ============================================================
    # PALABRAS CLAVE (detección de texto científico)
    # ============================================================
    PALABRAS_CLAVE = [
        # Matemáticas
        "ecuación", "ecuacion", "teorema", "integral", "derivada", "límite", "limite",
        "sumatoria", "productoria", "matriz", "matrices", "vector", "vectores",
        "polinomio", "álgebra", "algebra", "cálculo", "calculo", "geometría", "geometria",
        "trigonometría", "trigonometria", "logaritmo", "exponencial", "factorial",
        "conjunto", "función", "funcion", "variable", "coeficiente", "gradiente",
        "raíz", "raiz", "cuadrado", "cubo",
        # Física
        "física", "fisica", "mecánica", "mecanica", "cuántica", "cuantica", "relatividad",
        "energía", "energia", "fuerza", "masa", "velocidad", "aceleración", "aceleracion",
        "momento", "impulso", "campo", "partícula", "particula", "átomo", "atomo",
        "electrón", "electron", "protón", "proton", "neutrón", "neutron", "fotón", "foton",
        "schrödinger", "schrodinger", "einstein", "newton", "maxwell", "planck",
        "hamiltoniano", "lagrangiano", "entropía", "entropia", "termodinámica",
        "gravitación", "gravitacion", "electromagnetismo", "espín", "espin",
        # Química
        "química", "quimica", "molécula", "molecula", "enlace", "reacción", "reaccion",
        "oxidación", "oxidacion", "reducción", "reduccion", "ácido", "acido",
        "base", "ph", "mol", "molar", "estequiometría", "estequiometria",
        # Tecnología
        "algoritmo", "complejidad", "criptografía", "criptografia", "hash",
        "probabilidad", "estadística", "estadistica", "regresión", "regresion",
        "tensor", "eigenvalor", "autovalor", "transformada",
    ]

    # ✅ Símbolos matemáticos Unicode (para detectar)
    SIMBOLOS_MATEMATICOS = set(
        "αβγδεζηθικλμνξπρστυφχψω"
        "ΓΔΘΛΞΠΣΦΨΩ"
        "∫∬∭∑∏√∛∂∇∞±∓×÷·⋅≈≠≡≤≥≪≫"
        "∈∉⊂⊃∪∩∅∀∃∄→←↔⇒⇐⇔⊕⊗ℏħℓ°"
        "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ₀₁₂₃₄₅₆₇₈₉₊₋ₙ"
    )

    # ✅ Superíndices Unicode → número
    SUPERINDICES = {
        "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
        "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
        "⁺": "+", "⁻": "-", "ⁿ": "n",
    }
    SUBINDICES = {
        "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
        "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
        "₊": "+", "₋": "-", "ₙ": "n",
    }

    # ============================================================
    # DETECCIÓN
    # ============================================================
    def es_texto_cientifico(self, texto: str) -> bool:
        """¿Este texto debe tratarse como científico?"""
        if not texto:
            return False

        texto_lower = texto.lower()

        for palabra in self.PALABRAS_CLAVE:
            if palabra in texto_lower:
                return True

        simbolos = sum(1 for c in texto if c in self.SIMBOLOS_MATEMATICOS)
        if simbolos >= 2:
            return True

        for patron in [r"\$[^$]+\$", r"\\[a-zA-Z]+", r"\b[a-zA-Z]\s*=\s*[a-zA-Z0-9]"]:
            if re.search(patron, texto):
                return True

        return False

    # ============================================================
    # CONVERSIÓN DE UN BLOQUE MATEMÁTICO
    # ============================================================
    def _bloque_a_latex(self, bloque: str) -> str:
        """
        Convierte un bloque matemático a LaTeX listo para MathJax.
        - Convierte superíndices Unicode: ² → ^{2}
        - Convierte subíndices Unicode:   ₁ → _{1}
        - Convierte ^N (sin llaves) a ^{N}
        - Convierte _N (sin llaves) a _{N}
        - NO convierte símbolos griegos (MathJax los entiende).
        - NO convierte operadores (MathJax los entiende).
        """
        # ✅ 1. Superíndices Unicode: ² → ^{2}, mc² → mc^{2}
        def _rep_super(match):
            base = match.group(1)
            digitos = "".join(self.SUPERINDICES.get(c, "") for c in match.group(2))
            return f"{base}^{{{digitos}}}"

        bloque = re.sub(r"([a-zA-Z0-9])([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ]+)", _rep_super, bloque)

        # ✅ 2. Subíndices Unicode: ₁ → _{1}
        def _rep_sub(match):
            base = match.group(1)
            digitos = "".join(self.SUBINDICES.get(c, "") for c in match.group(2))
            return f"{base}_{{{digitos}}}"

        bloque = re.sub(r"([a-zA-Z0-9])([₀₁₂₃₄₅₆₇₈₉₊₋ₙ]+)", _rep_sub, bloque)

        # ✅ 3. ^N (sin llaves) → ^{N}  (ej: x^2 → x^{2}, x^10 → x^{10})
        bloque = re.sub(r"\^(\d+)", r"^{\1}", bloque)

        # ✅ 4. _N (sin llaves) → _{N}
        bloque = re.sub(r"_(\d+)", r"_{\1}", bloque)

        # ✅ 5. ^N donde N es una letra suelta → ^{N}
        bloque = re.sub(r"\^([a-zA-Z])(?![a-zA-Z])", r"^{\1}", bloque)

        # ✅ 6. _N donde N es una letra suelta → _{N}
        bloque = re.sub(r"_([a-zA-Z])(?![a-zA-Z])", r"_{\1}", bloque)

        return bloque

    # ============================================================
    # CONVERSIÓN PRINCIPAL
    # ============================================================
    def convertir_a_latex(self, texto: str) -> str:
        """
        Estrategia:
        1. Si ya tiene $$, no tocar.
        2. Limpiar líneas que son solo puntuación (`,` `.` `;` `:`).
        3. Detectar líneas que son ecuaciones completas.
        4. Convertir super/subíndices Unicode a ^n/_n SOLO en esas líneas.
        5. Envolverlas en $$...$$.
        6. Dejar el resto del texto tal cual.
        """
        if not texto:
            return texto

        # Si ya tiene $$, no tocar
        if "$$" in texto:
            return texto

        lineas = texto.split("\n")
        resultado = []

        for linea in lineas:
            linea_limpia = linea.strip()

            # ✅ 1. Quitar líneas que son solo puntuación
            if linea_limpia and all(c in ",.;:" for c in linea_limpia):
                continue

            # ✅ 2. Si es ecuación, convertir y envolver en $$
            if self._es_linea_ecuacion(linea_limpia):
                bloque_latex = self._bloque_a_latex(linea_limpia)
                indent = linea[: len(linea) - len(linea.lstrip())]
                resultado.append(f"{indent}$${bloque_latex}$$")
            else:
                resultado.append(linea)

        return "\n".join(resultado)

    def _es_linea_ecuacion(self, linea: str) -> bool:
        """
        ¿Esta línea es una ecuación que debe renderizarse en bloque?
        Criterios estrictos para evitar falsos positivos.
        """
        if not linea or len(linea) < 3:
            return False

        # Si termina en puntuación de prosa, NO es ecuación
        if re.search(r"[.!?]$", linea):
            return False

        # Máximo 10 palabras
        palabras = linea.split()
        if len(palabras) > 10:
            return False

        # Indicios matemáticos
        tiene_signo_igual = "=" in linea
        tiene_latex = bool(re.search(r"\\[a-zA-Z]+", linea))
        tiene_operador = bool(re.search(r"[+\-*/^_]", linea))
        tiene_simbolo = sum(1 for c in linea if c in self.SIMBOLOS_MATEMATICOS) >= 1

        # Rechazar si tiene palabras de 4+ letras que no son variables comunes
        palabras_largas = [p for p in palabras if len(re.sub(r"[^a-zA-Z]", "", p)) >= 4]
        if palabras_largas:
            variables_comunes = {"alfa", "beta", "gamma", "delta", "theta", "lambda",
                                  "sigma", "omega", "hbar", "sqrt", "frac", "cdot",
                                  "text", "mathrm", "mathbf"}
            if not any(p.lower() in variables_comunes for p in palabras_largas):
                return False

        return (tiene_signo_igual or tiene_latex or
                (tiene_operador and tiene_simbolo) or
                tiene_simbolo)


# Singleton
latex_engine = LatexEngine()