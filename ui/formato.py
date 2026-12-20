"""Convierte el texto de un mensaje (Markdown básico) al HTML del chat."""

import html
import re
import textwrap

_BLOQUE = re.compile(
    r"^[ \t]*```([\w+#.-]*)[^\n]*\n(.*?)(?:^[ \t]*```[ \t]*(?:\n|\Z)|\Z)",
    re.DOTALL | re.MULTILINE)


def _bloque_html(lenguaje: str, codigo: str) -> str:
    codigo = html.escape(textwrap.dedent(codigo).rstrip(), quote=False)
    return (
        '<div class="codigo no-mathjax"><div class="codigo-barra">'
        f'<span>{html.escape(lenguaje or "código")}</span>'
        '<button class="btn-copiar">📋 Copiar</button></div>'
        f'<pre><code>{codigo}</code></pre></div>'
    )


def texto_a_html(texto: str) -> str:
    # Los bloques se apartan para que el resto del formato no toque el código
    bloques = []

    def _apartar(m):
        bloques.append(_bloque_html(m.group(1), m.group(2)))
        return f"\x00{len(bloques) - 1}\x00"

    texto = _BLOQUE.sub(_apartar, texto.replace("\x00", ""))
    texto = html.escape(texto, quote=False)

    def _apartar_linea(m):
        bloques.append(f"<code>{m.group(1)}</code>")
        return f"\x00{len(bloques) - 1}\x00"

    texto = re.sub(r"`([^`\n]+)`", _apartar_linea, texto)
    texto = re.sub(r"^#{1,6} +(.+)$", r"<b>\1</b>", texto, flags=re.MULTILINE)
    texto = re.sub(r"^(?:-{3,}|\*{3,})$", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^( *)[*-] +", lambda m: "&nbsp;" * len(m.group(1)) + "• ", texto, flags=re.MULTILINE)
    texto = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texto)
    texto = re.sub(r"(?<![\w*])\*([^\s*][^*\n]*?)\*(?![\w*])", r"<i>\1</i>", texto)
    texto = texto.replace("\n", "<br>")
    return re.sub(r"\x00(\d+)\x00", lambda m: bloques[int(m.group(1))], texto)


def usuario_a_html(texto: str) -> str:
    """Los mensajes de varias líneas (código pegado) se muestran tal cual."""
    if "\n" in texto and "```" not in texto:
        return f'<div class="multilinea no-mathjax">{html.escape(texto, quote=False)}</div>'
    return texto_a_html(texto)


def texto_para_voz(texto: str) -> str:
    """Evita que la voz lea el código en voz alta."""
    return _BLOQUE.sub(" Te dejé el código en el chat. \n", texto)
