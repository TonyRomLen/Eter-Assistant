"""
Enrutador de comandos de Éter.

Reconoce los comandos explícitos con reglas en código, sin depender de que
la tabla `comandos` de SQLite tenga datos. Si nada coincide devuelve None y
el mensaje sigue su camino normal (frases especiales, sinónimos, Ollama).
"""

import os
import re
import unicodedata

# Sitios que se pueden abrir por nombre: "abre youtube"
SITIOS = {
    "youtube music": "https://music.youtube.com",
    "youtube": "https://www.youtube.com",
    "google drive": "https://drive.google.com",
    "google maps": "https://maps.google.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "classroom": "https://classroom.google.com",
    "drive": "https://drive.google.com",
    "maps": "https://maps.google.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "whatsapp": "https://web.whatsapp.com",
    "twitter": "https://twitter.com",
    "tiktok": "https://www.tiktok.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "twitch": "https://www.twitch.tv",
    "discord": "https://discord.com/app",
    "github": "https://github.com",
    "wikipedia": "https://es.wikipedia.org",
    "amazon": "https://www.amazon.com.mx",
    "mercado libre": "https://www.mercadolibre.com.mx",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
}

# Palabra del usuario -> (consulta para FileSearch, extensiones)
_IMAGEN = ("image", (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp"))
_VIDEO = ("video", (".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"))
_AUDIO = ("audio", (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg"))
TIPOS = {
    "imagen": _IMAGEN, "imagenes": _IMAGEN, "foto": _IMAGEN, "fotos": _IMAGEN,
    "video": _VIDEO, "videos": _VIDEO,
    "musica": _AUDIO, "audio": _AUDIO, "audios": _AUDIO,
    "cancion": _AUDIO, "canciones": _AUDIO,
}
EXTENSIONES = {
    "pdf", "doc", "docx", "txt", "rtf", "odt", "md", "xls", "xlsx", "csv",
    "ods", "ppt", "pptx", "odp", "jpg", "jpeg", "png", "gif", "bmp", "svg",
    "webp", "mp4", "avi", "mkv", "mov", "wmv", "flv", "webm", "mp3", "wav",
    "flac", "m4a", "aac", "ogg", "py", "js", "html", "css", "java", "cpp",
    "json", "xml", "yaml", "yml", "tsv", "zip", "rar", "7z", "tar", "gz",
    "stl", "3mf", "exe", "log", "lnk", "tif", "tiff",
}

CARPETAS = {
    "descargas": "Downloads", "documentos": "Documents",
    "escritorio": "Desktop", "imagenes": "Pictures",
    "musica": "Music", "videos": "Videos",
}

MOTORES = "google|bing|duckduckgo|wikipedia|github|amazon|twitter|reddit"

_EXT = "|".join(sorted(EXTENSIONES, key=len, reverse=True))
_CORTESIA = re.compile(
    r"^(?:(?:oye|hey|eter|por favor|porfa|puedes|podrias|(?:quiero|necesito)(?: que)?)\b[\s,.:;]*)+"
)
_BUSCAR = r"(?:busca(?:r|me|rme)?|busques|buscalo|investiga(?:r|me)?|googlea(?:r)?)\b"
_ENCONTRAR = r"(?:encuentra(?:me)?|encontrar|localiza(?:r)?|muestra(?:me)?|mostrar|lista(?:r)?)\b"
_ABRIR = r"(?:abre(?:me)?|abrir(?:me)?|abras)\b"
_IR = r"(?:ve a|ir a|entra a|entrar a|visita|visitar|navega a|llevame a)\b"
_ANALIZAR = r"(?:analiza(?:r|me)?|resume(?:me)?|resumir|compara(?:r|me)?|lee(?:me)?|leer)\b"
_WEB = r"\b(?:en|por) (?:internet|la web|la red|linea|brave)\b|\bonline\b"
_ARCHIVO = (
    r"\b(?:archivos?|ficheros?|documentos?|carpetas?|pdfs?|descargas|escritorio|"
    r"mis (?:fotos|imagenes|videos|audios|canciones|documentos)|"
    r"en mi (?:pc|compu|computadora|disco|equipo|laptop))\b"
    rf"|\.(?:{_EXT})\b"
)
_URL = re.compile(
    r"https?://\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}\b(?::\d+)?(?:[/?#]\S*)?", re.IGNORECASE
)
# Frases que pertenecen a otros bloques de ChatEngine (visión, presencia, modos)
_RESERVADO = re.compile(
    rf"^{_BUSCAR} (?:profundo|a fondo|normal)\b"
    r"|\b(?:lector de pantalla|selector de ventanas|jarvis)\b"
)


def normalizar(texto: str) -> str:
    """Minúsculas y sin acentos, conservando la longitud (NFC) del texto."""
    return "".join(
        unicodedata.normalize("NFD", c)[0] for c in unicodedata.normalize("NFC", texto).lower()
    )


def limpiar(texto: str) -> str:
    """Quita signos en los extremos y muletillas: 'Oye Éter, busca x' -> 'busca x'."""
    texto = unicodedata.normalize("NFC", texto).strip().strip("¿?¡!,;: ").rstrip(".")
    m = _CORTESIA.match(normalizar(texto))
    if m and m.end() < len(texto):
        texto = texto[m.end():]
    return re.sub(r"[\s,]+por favor$", "", texto, flags=re.IGNORECASE).strip()


def _quitar(patron: str, texto: str) -> str:
    """Borra `patron` (escrito sin acentos) conservando el texto original."""
    norm = normalizar(texto)
    partes, pos = [], 0
    for m in re.finditer(patron, norm):
        partes.append(texto[pos:m.start()])
        pos = m.end()
    partes.append(texto[pos:])
    return re.sub(r"\s+", " ", " ".join(partes)).strip(" ,.:;\"'")


_PREGUNTA = re.compile(
    r"^(?:(?:a|de|en|por|para|con|desde|hasta) )?"
    r"(?:que|quien(?:es)?|como|cuando|cuant[oa]s?|donde|cual(?:es)?|explica(?:me)?)\b")
_SALUDO = re.compile(
    r"(?:hola|hey|ey|buenas|buen dia|buen[oa]s (?:dias|tardes|noches)|que (?:tal|onda|hay)|"
    r"como (?:estas|andas|te va)|(?:muchas )?gracias|ok|okay|vale|va|adios|bye|hasta luego|eter)"
    r"(?:[\s,]+(?:eter|bro|amigo))?")


_MODO = re.compile(
    r"(?:(?:activa|activar|pon|ponte en|pasa a|cambia a|cambiar a|usa|entra en|entra a|vuelve a)(?: el| al)? )?"
    r"modo (rapido|inteligente|normal|profundo|codigo|programador|programacion|charla|comandos)"
    r"(?: activado)?")
_SALIR_CODIGO = re.compile(
    r"(?:sal|salte|salir|quita|quitar|desactiva|desactivar|apaga)(?: del?| el)? modo codigo"
    r"|modo codigo desactivado")
_PROGRAMACION = re.compile(
    r"[{}()\[\]=<>;]|\b(?:codigo|funcion(?:es)?|clases?|metodos?|variables?|error(?:es)?|bugs?|"
    r"programas?|algoritmos?|python|javascript|typescript|java|html|css|sql|php|arduino|react|"
    r"div|boton(?:es)?|bucles?|arrays?|arreglos?|listas?|strings?|diccionarios?|regex)\b")


def detectar_modo(texto: str):
    """'activa el modo código' -> 'codigo'. Solo si el mensaje es únicamente eso."""
    t = normalizar(limpiar(texto))
    if _SALIR_CODIGO.fullmatch(t):
        return "salir_codigo"
    m = _MODO.fullmatch(t)
    if not m:
        return None
    return {"normal": "inteligente", "programador": "codigo",
            "programacion": "codigo"}.get(m.group(1), m.group(1))


_JUEGO = re.compile(
    r"(?:(?:activa|activar|pon|ponte en|entra en|entra al?|inicia|enciende)(?: el| al)? )?modo (?:de )?(?:juego|juegos|fuego|gamer|gaming)"
    r"(?P<tarjeta> rapido| con (?:la )?tarjeta(?: de video)?)?(?P<normal> normal| sin (?:la )?tarjeta(?: de video)?)?"
    r"(?: (?P<alto>arriba|abajo))?(?: (?:a |en )?la (?P<lado>izquierda|derecha))?")      # «fuego»: así lo oye a veces Whisper
_SALIR_JUEGO = re.compile(
    r"(?:desactiva|desactivar|apaga|apagar|quita|quitar|termina|cierra|sal|salte|salir)(?: del?)?(?: el)? modo (?:de )?(?:juego|juegos|fuego|gamer|gaming)"
    r"|modo (?:juego|fuego|gamer) (?:desactivado|apagado)")


def orden_juego(texto: str):
    """'modo juego arriba a la izquierda' -> {'orden': 'poner', 'abajo': False, 'derecha': False}; 'quita el modo juego' -> quitar; o None."""
    t = normalizar(limpiar(texto)).replace(",", "")
    if _SALIR_JUEGO.fullmatch(t):
        return {"orden": "quitar"}
    m = _JUEGO.fullmatch(t)
    if not m:
        return None
    orden = {"orden": "poner"}
    if m["alto"]:
        orden["abajo"] = m["alto"] == "abajo"
    if m["lado"]:
        orden["derecha"] = m["lado"] == "derecha"
    if m["tarjeta"] or m["normal"]:
        orden["tarjeta"] = bool(m["tarjeta"])
    return orden


# Preguntas que son plática y no datos: «¿qué opinas?», «¿cómo te llamas?», «¿qué hacemos?»
_PLATICA = re.compile(r"\b(?:tu|tus|te|ti|contigo|eres|estas|andas|crees|piensas|opinas|prefieres|quieres|ves|viste|sientes|dices|dirias|harias|"
                      r"me ves|ves|hacemos|vamos|hora|dia es|fecha)\b")


def pregunta_de_datos(texto: str) -> bool:
    """'¿qué necesito para una mesa de encantamientos?' sí; '¿qué opinas de mi casa?' no."""
    t = normalizar(limpiar(texto))
    return parece_pregunta(texto) and len(t.split()) >= 4 and not _PLATICA.search(t)


_ROLES = {"codigo": "codigo", "programar": "codigo", "vision": "vision", "imagenes": "vision", "clics": "vision", "profundo": "profundo", "musica": "musica", "relevo": "relevo",
          "encargos": "planes", "planes": "planes", "figuras": "planes", "hologramas": "planes"}


def extraer_modelo(texto: str):
    """'usa el modelo qwen3.5 para código' -> ('qwen3.5', 'codigo'), o None."""
    m = re.fullmatch(
        r"(?:usa|usar|pon|cambia|cambiar)(?: al?| el)* modelo (\S+)"
        r"(?: (?:para|en)(?: el| la| las)? (?:modo )?("
        r"codigo|programar|vision|imagenes|clics|musica|profundo|relevo|encargos|planes|figuras|hologramas|charla|busquedas?|todo))?",
        normalizar(limpiar(texto)))
    return (m.group(1), _ROLES.get(m.group(2), "general")) if m else None


def extraer_contexto_vision(texto: str):
    """'desactiva el contexto de imágenes' -> False, 'activa...' -> True, o None."""
    m = re.fullmatch(r"(activa|enciende|pon|desactiva|apaga|quita)(?:r)?(?: el)? contexto (?:de|en)(?: las?)? "
                     r"(?:vision|imagen|imagenes)", normalizar(limpiar(texto)))
    return m.group(1) in ("activa", "enciende", "pon") if m else None


def extraer_comparacion(texto: str):
    """'compara modelos: qué es un turbofán' -> 'qué es un turbofán' ('' sin pregunta), o None."""
    texto = limpiar(texto)
    m = re.match(r"compara(?:r)?(?: los)? modelos\b[\s:,]*(?:con\b)?[\s:,]*", normalizar(texto))
    return texto[m.end():].strip(" ¿?") if m else None


def es_programacion(texto: str, comando: str) -> bool:
    """En modo código: ¿el mensaje habla de código aunque parezca un comando?"""
    if "\n" in texto.strip():
        return True
    t = normalizar(limpiar(texto))
    if comando == "buscar_archivos" or re.search(rf"{_WEB}|\ben (?:{MOTORES})\b|https?://", t):
        return False
    return bool(_PROGRAMACION.search(t))


def es_pregunta(texto: str) -> bool:
    return bool(_PREGUNTA.match(normalizar(limpiar(texto))))


def parece_pregunta(texto: str) -> bool:
    """Más amplio que es_pregunta: '¿…?', 'dime qué es…', 'investiga cómo…', 'busca dónde…'."""
    if "¿" in texto or texto.rstrip().endswith("?"):
        return True
    t = normalizar(limpiar(texto))
    return bool(_PREGUNTA.match(t) or re.match(
        r"(?:dime|explica\w*|investiga\w*|averigua\w*|cuentame|sabes|busca\w*|quiero saber)\b.*?"
        r"\b(?:que|quien(?:es)?|como|cuando|cuant[oa]s?|donde|cual(?:es)?|por ?que|si)\b", t))


def es_saludo(texto: str) -> bool:
    return bool(_SALUDO.fullmatch(normalizar(texto).strip(" ¿?¡!.,")))


# ============================================================
# EXTRACCIÓN DE DATOS
# ============================================================
def extraer_urls(texto: str) -> list:
    """Todas las URLs del texto, sin repetir."""
    urls = []
    # Separar enlaces pegados entre sí: "https://a.com,https://b.com"
    for m in _URL.finditer(re.sub(r"[\s,;]*(?=https?://)", " ", texto)):
        url = m.group(0).rstrip(".,;)>\"'")
        if not url.lower().startswith("http"):
            if url.rsplit(".", 1)[-1].lower() in EXTENSIONES:
                continue  # informe.pdf es un archivo, no un dominio
            url = "https://" + url
        if url not in urls:
            urls.append(url)
    return urls


def extraer_pregunta_analisis(texto: str) -> str:
    """'analiza a.com b.com sobre frenos' -> 'frenos'."""
    texto = _URL.sub(" ", re.sub(r"[\s,;]*(?=https?://)", " ", limpiar(texto)))
    texto = _quitar(rf"^{_ANALIZAR}", texto)
    texto = _quitar(
        r"^(?:(?:est[aeo]s?|el|la|los|las|y|e|de|en)\b[\s,]*|(?:enlaces?|links?|paginas?|sitios?|articulos?|urls?)\b[\s,:]*)+",
        texto)
    return _quitar(r"^(?:y (?:dime|explicame)|sobre|acerca de|para saber|dime)\b", texto)


def extraer_url(texto: str):
    """URL o sitio conocido mencionado en el texto, o None."""
    urls = extraer_urls(texto)
    if urls:
        return urls[0]
    objetivo = _objetivo_abrir(texto)
    return SITIOS.get(normalizar(objetivo))


def _objetivo_abrir(texto: str) -> str:
    texto = _quitar(rf"^(?:{_ABRIR}|{_IR})", limpiar(texto))
    return _quitar(
        r"^(?:(?:el|la|los|las|un|una|mi)\s+)?"
        r"(?:(?:pagina|sitio|archivo|documento)(?: web)?\s+)?(?:(?:de|del)\s+)?",
        texto,
    )


def extraer_objetivo_abrir(texto: str) -> str:
    """'abre el archivo tarea.pdf' -> 'tarea.pdf'."""
    return _objetivo_abrir(texto)


def extraer_busqueda_web(texto: str):
    """Devuelve (consulta, motor). Motor None = sin motor explícito."""
    texto = limpiar(texto)
    m = re.search(rf"\ben ({MOTORES})\b", normalizar(texto))
    motor = m.group(1) if m else None
    if motor is None and re.match(r"googlea", normalizar(texto)):
        motor = "google"
    consulta = _quitar(rf"^{_BUSCAR}|\ben (?:{MOTORES})\b|{_WEB}", texto)
    consulta = _quitar(r"^(?:info(?:rmacion)?\s+)?(?:sobre|acerca de|de)\s+", consulta)
    return consulta, motor


def extraer_youtube(texto: str) -> str:
    texto = _quitar(r"^(?:(?:[ée]ter|oye|por favor|porfa)\b[\s,]*)+", limpiar(texto))
    texto = _quitar(
        rf"^{_ABRIR}|^(?:reproduce|reproducir|reproduceme|ponme|pon a sonar|pon|tocame|toca|quiero (?:o[ií]r|escuchar)"
        rf"|escuchemos|o[ií]r|escuchar)\b|^{_BUSCAR}"
        r"|\b(?:en )?(?:youtube|yt|opera|mi navegador)\b(?: y\b)?"
        r"|\b(?:la |el |un |una |unas |unos |algo de )?(?:m[uú]sica|videos?|canci[oó]n(?:es)?|rolas?)\b(?: del?\b)?",
        texto,
    )
    return _quitar(r"^(?:algo de|la de|el de|la que dice|esa de|esta de)\s+", texto)


def extraer_busqueda_archivos(texto: str) -> dict:
    """Devuelve {query, extensiones, tipo, dias, carpeta}."""
    texto = _quitar(rf"^(?:{_BUSCAR}|{_ENCONTRAR})", limpiar(texto))
    texto = _quitar(r"^(?:(?:el|un|mi|los|mis)\s+)?archivos?\s+locale?s?\b[\s:,]*", texto)
    datos = {"query": "", "extensiones": (), "tipo": None, "dias": None, "carpeta": None}

    # Carpeta: "en la carpeta X", "dentro de X", "en descargas"
    norm = normalizar(texto)
    if re.search(r"\ben esta carpeta\b|\baqui\b", norm):
        datos["carpeta"] = "."  # ChatEngine lo traduce al directorio de `cd`
        texto = _quitar(r"\ben esta carpeta\b|\baqui\b", texto)
        norm = normalizar(texto)
    m = re.search(
        r"\b(?:en (?:la |mi )?carpeta(?: de)?|dentro de(?: la carpeta)?)\s+(.+)$", norm
    ) or re.search(
        rf"\ben (?:el |mi |mis |la )?((?:{'|'.join(CARPETAS)})|[a-z]:[\\/].*|~.*)$", norm
    )
    if m:
        datos["carpeta"] = texto[m.start(1):m.end(1)].strip(" \"'")
        texto = texto[:m.start()].strip()

    # Fecha
    norm = normalizar(texto)
    m = re.search(r"\b(?:ultimos )?(\d+) dias?\b", norm)
    if m:
        datos["dias"] = int(m.group(1))
    elif re.search(r"\bayer\b", norm):
        datos["dias"] = 2
    elif re.search(r"\b(?:hoy|recientes?|ultimos?)\b", norm):
        datos["dias"] = 1
    if datos["dias"] is not None:
        texto = _quitar(
            r"\b(?:de (?:los )?)?(?:ultimos )?\d+ dias?\b|\b(?:de )?(?:ayer|hoy)\b"
            r"|\b(?:mas )?recientes?\b|\bultimos?\b", texto)

    # Relleno
    texto = _quitar(
        r"\ben mi (?:pc|compu|computadora|disco|equipo|laptop)\b"
        r"|\b(?:archivos?|ficheros?|documentos?|carpetas?)\b"
        r"|\b(?:de )?(?:tipo|extension|formato)\b"
        r"|\bque se llamen?\b|\bllamad[oa]s?\b|\bcon (?:el )?nombre\b", texto)
    texto = _quitar(r"^(?:(?:el|la|los|las|un|una|mi|mis|de|del|sobre)\b\s*)+", texto)

    # Tipo: "pdf", ".pdf", "fotos". Un nombre completo (tarea.pdf) se respeta.
    restantes = []
    for palabra in texto.split():
        n = normalizar(palabra).strip(".,")
        singular = n[:-1] if n.endswith("s") else n
        if datos["tipo"] is None and n in TIPOS:
            datos["tipo"], datos["extensiones"] = TIPOS[n]
        elif datos["tipo"] is None and (n in EXTENSIONES or singular in EXTENSIONES):
            ext = "." + (n if n in EXTENSIONES else singular)
            datos["tipo"], datos["extensiones"] = ext, (ext,)
        else:
            restantes.append(palabra)

    texto = " ".join(restantes)
    datos["query"] = _quitar(r"^(?:(?:el|la|los|las|de|del|sobre)\b\s*)+", texto)
    return datos


def resolver_carpeta(nombre: str) -> str:
    """'descargas' -> ruta real (también si OneDrive la redirige)."""
    estandar = CARPETAS.get(normalizar(nombre))
    if estandar is None:
        return os.path.expanduser(nombre)
    home = os.path.expanduser("~")
    candidatas = [
        os.path.join(base, n)
        for base in (os.environ.get("OneDrive"), home) if base
        for n in (estandar, nombre.capitalize())
    ]
    return next((c for c in candidatas if os.path.isdir(c)), os.path.join(home, estandar))


# ============================================================
# DETECCIÓN
# ============================================================
_INTERACCION = re.compile(
    r"^(?:(?:dale|da|haz|hazle|has|dar|dame)\s+(?:un\s+)?(?:doble\s+)?(?:clic|click|clik|clicks?)\b"
    r"|(?:picale|pica|presiona|pulsa|oprime|aprieta|cliquea|clickea|clikea)\b"
    r"|(?:doble\s+)?(?:clic|click)\s+(?:derecho\s+)?(?:en|a|al|sobre)\b"
    r"|(?:escribe|teclea)\b.+\ben (?:el|la) (?:campo|buscador|caja|cuadro|barra|casilla|chat|formulario|recuadro)\b"
    r"|(?:abre|cierra|cambia|activa|desactiva|selecciona|marca|desmarca|minimiza|maximiza|desplaza|baja|sube)\b"
    r".*\ben (?:mi|la) pantalla\b)"
)


_CLIC_DIRECTO = re.compile(
    r"^(?:(?:eter|oye|por favor|porfa)\s+)*"
    r"(?:(?:cierra|presiona|toca|abre|pica|pique|pica|picha|piche|pulsa|oprime|aprieta|apachurra|selecciona|"
    r"minimiza|maximiza|cliquea|clickea|clikea)(?:le|la|lo|me|las|los)?|piquele|abrir|cerrar|"
    r"(?:dale|da|haz|hazle|has|dame)\s+(?:un\s+)?(?:doble\s+)?(?:clic|click|clik)|(?:doble\s+)?(?:clic|click|clik))\b"
)


_VERBO_TAREA = (r"(?:abre|abrir|abreme|entra|entrar|ve|vete|ir|inicia|busca|buscar|buscame|escribe|escribir|"
                r"teclea|pon|ponme|reproduce|dale|da|pica|picale|pulsa|presiona|toca|haz|selecciona|elige|"
                r"cierra|cambia|baja|sube|descarga|manda|envia|copia|pega)")
_SIGUE = r"(?:,\s*|\s+)(?:y\s+(?:luego\s+|despues\s+|ya\s+)?|luego\s+|despues\s+|entonces\s+)"


def es_tarea_por_pasos(t: str) -> bool:
    """'abre mi navegador y busca X', 'entra a mi cuenta y luego pícale a…': dos o más acciones seguidas."""
    t = normalizar(limpiar(t))
    t = re.sub(r"^(?:eter\s+)", "", t)
    if es_musica(t) and not re.search(rf"{_SIGUE}{_VERBO_TAREA}\b", t.split(" y ", 1)[-1] if " y " in t else ""):
        return False
    return bool(re.match(rf"{_VERBO_TAREA}\b", t) and re.search(rf"{_SIGUE}{_VERBO_TAREA}\b", t))


_CREAR = r"(?:crea|crear|creame|crees|genera|generame|generes|haz|hazme|hagas|programa|programame|programes|disena|disename|arma|armame)"
_ESCRIBIR = r"(?:escribe|escribeme|redacta|redactame|anota|investiga|busca|averigua|resume|haz|hazme)"
_ARCHIVO_NUEVO = (r"(?:html|pagina(?: web)?|sitio web|archivos?|script|codigo|juegos?|juegito|videojuego|minijuego|carpetas?|txt|csv|css|"
                  r"json|programa|calculadora|documento|nota)")
_LLEVAR = (r"(?:guarda|guardes|mueve|muevas|copia|copies|sube|subas|pon|pongas|mete|metas|pasa|pases|manda|deja|dejes|lleva|abre|abras|"
           r"escribe|anota)(?:l[oa]s?|me)?")
_LUGAR = r"(?:carpetas?|escritorio|documentos|descargas|vs ?code|visual studio code|archivos?|txt|taller|directorio)"
_CORTES = r"^(?:(?:eter|oye|por favor|porfa|ahora|puedes|podrias|quiero que|necesito que|me)\s+)*"


def orden_mejora(texto: str):
    """'aplica la mejora 2' → ('aplica', 2); 'muestra las mejoras' → ('lista', 0). None si no habla de eso."""
    t = re.sub(r"[^\w\s]", " ", normalizar(limpiar(texto)))
    t = re.sub(r"\s+", " ", re.sub(_CORTES, "", t.strip())).strip()
    numeros = {"uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}
    m = re.fullmatch(r"(aplica|usa|descarta|deshaz|quita|muestra|muestrame|ensename|abre)(?:me)? la mejora (?:numero )?(\w+)", t)
    if m and (m[2].isdigit() or m[2] in numeros):
        accion = {"usa": "aplica", "quita": "deshaz", "muestrame": "muestra", "ensename": "muestra", "abre": "muestra"}.get(m[1], m[1])
        return accion, int(m[2]) if m[2].isdigit() else numeros[m[2]]
    if re.fullmatch(r"(?:(?:muestra|muestrame|ensename|dime|lista|ver) )?(?:las |tus )?mejoras(?: (?:pendientes|propuestas|de tu codigo))?|que mejoras (?:hay|tienes)", t):
        return "lista", 0
    return None


_PROPIO = (r"(?:(?:tus?|tu propio|tus propios) (?:propi[oa]s? )?(?:codigos?|modulos?|scripts?|programacion|funcion(?:es)?|archivos? de codigo)"
           r"|a ti mism[oa]|tu mism[oa])")
_REVISAR = r"(?:analiza|analices|analizar|revisa|revises|examina|estudia|mejora|mejores|mejorar|optimiza|optimices|corrige|investiga)(?:te|lo|los)?"


def es_encargo(texto: str, estricto=False) -> bool:
    """
    'crea un HTML y súbelo a tu carpeta de juegos', 'mueve el archivo X a Y', 'investiga X y guárdalo en un txt':
    trabajos con archivos cuyos pasos deduce el agente. estricto: solo si además dice qué hacer con el resultado.
    """
    t = re.sub(_CORTES, "", re.sub(r"[^\w\s.]", " ", normalizar(limpiar(texto))).strip())
    t = re.sub(r"\s+", " ", t)
    destino = bool(re.search(rf"\b{_LLEVAR}\b.*\b{_LUGAR}\b|\b(?:en|a) (?:tu|mi|la|el|un|una)s? {_LUGAR}\b", t))
    if re.match(rf"{_REVISAR}\b(?: \w+){{0,4}}? {_PROPIO}\b", t) or re.match(r"mejorate\b", t):
        return True
    crea = re.match(rf"{_CREAR}\b(?: \w+){{0,3}}? {_ARCHIVO_NUEVO}\b", t)
    if crea and (destino or not estricto):
        return True
    if re.match(rf"{_ESCRIBIR}\b.+\b(?:y|luego|despues)\b.*\b{_LLEVAR}\b.*\b{_LUGAR}\b", t):
        return True
    return bool(re.match(r"(?:mueve|copia|renombra|organiza|ordena|borra|elimina|modifica|edita)(?:me)?\b.*"
                         r"(?:\b(?:archivos?|carpetas?|pdfs?|html|documentos?)\b|\.[a-z0-9]{2,4}\b)", t))


def es_clic_directo(t: str) -> bool:
    """
    Modo ayudante: "cierra/presiona/toca/abre/pícale... X" va directo al mouse, sin buscar.
    No cuenta si pide buscar, ni "abre 2" (resultado de una búsqueda), ni música ("toca una canción").
    """
    t = normalizar(limpiar(t))
    if not _CLIC_DIRECTO.search(t) or re.search(r"\bbusca\w*\b", t) or es_musica(t):
        return False
    if re.match(r"(?:abre|abrir|abreme)\b", t) and extraer_url(t):     # "abre youtube", "abre ejemplo.com"
        return False
    if re.search(r"\babre\w*\s+(?:el\s+)?(?:numero\s+|resultado\s+)?\d+$", t):
        return False
    if re.search(r"\btoca\w*\b.*\b(?:cancion|canciones|musica|rola|tema|disco|album|playlist)\b", t):
        return False
    return True


_MEDIO = r"(?:\s+(?:la |el |esta |este |esa |ese )?(?:musica|cancion|rola|video|canal|audio|reproduccion|playlist|lista))?"
_MULTIMEDIA = (
    ("pausa", rf"(?:paus(?:ar|a|ale|ala|e|en)|pon(?:le)? pausa|deten(?:er)?|para(?:r)?|stop|callala|quita(?:la)?){_MEDIO}"),
    ("pausa", rf"(?:reanuda(?:r|la)?|continua(?:r|la)?|sigue|play|dale play|quita(?:le)? (?:la )?pausa|despaus(?:ar|a|ala|ale|e|en)|"
              rf"vuelve a poner(?:la)?){_MEDIO}"),
    ("siguiente", rf"(?:(?:la |pon la |pasa a la )?siguiente|la que sigue|salta(?:la|te)?|adelanta|cambia(?:la)?|"
                  rf"pasa(?:la)?|otra){_MEDIO}(?: (?:cancion|rola|video))?"),
    ("anterior", rf"(?:(?:la |pon la |regresa a la )?anterior|regresa(?:la)?|la de antes|vuelve a la anterior){_MEDIO}"),
)


def multimedia(texto: str):
    """'pausa la música' → 'pausa'; 'siguiente canción' → 'siguiente'; 'anterior' → 'anterior'; si no, None."""
    t = normalizar(limpiar(texto))
    t = re.sub(r"^(?:(?:eter|oye|por favor|porfa)\s+)+", "", t)
    for accion, patron in _MULTIMEDIA:
        if re.fullmatch(patron, t):
            # "para" / "detente" / "sigue" a secas no: solo con la música o el video nombrados
            if accion == "pausa" and re.fullmatch(r"(?:deten(?:er)?|para(?:r)?|sigue|continua(?:r)?|stop|quitala)", t):
                return None
            if accion == "siguiente" and re.fullmatch(r"(?:cambia(?:la)?|pasa(?:la)?|otra|adelanta)", t):
                return None
            return accion
    return None


_MUSICAL = r"\b(?:musica|cancion(?:es)?|rolas?|playlists?|lista de reproduccion|album|disco|videos?|youtube|yt|mix)\b"


def es_musica(t: str) -> bool:
    """
    "pon / ponme / reproduce / toca / quiero escuchar X" → música en YouTube.
    "busca X" solo si habla de música o YouTube ("busca rolas de queen", "busca X en youtube").
    (t ya normalizado)
    """
    t = re.sub(r"^(?:(?:eter|oye|por favor|porfa)\s+)+", "", t)
    if re.match(r"(?:reproduce|reproducir|reproduceme|ponme|(?:quiero )?(?:oir|escuchar)|escuchemos|pon a sonar)\b", t):
        return True
    if re.match(r"(?:pon|toca|tocame)\s+(?!(?:el|la)\s+(?:volumen|tema|modo|alarma|boton|icono)\b)\S", t):
        # "toca el botón de play" es clic; "toca bohemian rhapsody" o "toca la de queen" es música
        if re.match(r"toca\w*\s+(?:el|al|a la|en|sobre|ese|esa|este|esta)\s", t) and not re.search(_MUSICAL, t):
            return False
        return not re.match(r"pon\s+(?:(?:el|la|un|una)\s+)?(?:modo|tema|volumen|alarma|recordatorio)\b", t)
    if re.match(rf"(?:{_BUSCAR})", t) and re.search(_MUSICAL, t):
        return not re.search(_ARCHIVO, t) or "youtube" in t
    return False


def es_interaccion(t: str) -> bool:
    """¿Pide usar el mouse sobre algo de la pantalla? (t ya normalizado)"""
    return bool(_INTERACCION.search(t))


def detectar_comando(texto: str):
    """Devuelve la intención del comando explícito, o None si no es un comando."""
    t = normalizar(limpiar(texto))
    if not t or _RESERVADO.search(t):
        return None

    # --- Sistema ---
    if re.fullmatch(r"ayuda|help|comandos|(?:ver|lista de) comandos", t):
        return "ayuda"
    if re.fullmatch(r"limpiar?(?: (?:el )?chat| (?:la )?pantalla)?", t):
        return "limpiar"
    m = re.fullmatch(r"(?:(?:pon|activa|cambia|cambiar)(?: al?)?(?: el)? )?tema (oscuro|eter)", t)
    if m:
        return "tema oscuro" if m.group(1) == "oscuro" else "tema éter"
    if re.fullmatch(r"(?:ver |lista(?:r)? )?(?:los )?modelos", t):
        return "modelos"
    if extraer_contexto_vision(texto) is not None:
        return "contexto_vision"
    if extraer_modelo(texto):
        return "cambiar_modelo"
    if extraer_comparacion(texto) is not None:
        return "comparar_modelos"
    if re.fullmatch(r"(?:(?:nuevo|otro|cambia(?:r)?(?: de| el)?|olvida(?:r)?(?: el)?) tema)", t):
        return "nuevo_tema"
    if re.fullmatch(r"(?:ver )?(?:el )?(?:tema actual|contexto)", t):
        return "tema_actual"
    if re.match(r"cd(?:\s|$)", t):
        return "navegar"

    # --- Volumen (anclado: "calcula el volumen de un cubo" no es comando) ---
    nivel = r"(?: al?| en)? \d+ ?(?:%|por ciento)?"
    if re.fullmatch(
        rf"(?:(?:sube|subir|baja|bajar|pon|poner|ajusta|ajustar)(?: el)? )?volumen(?:{nivel})", t
    ) or re.fullmatch(r"volumen(?: actual)?", t):
        return "volumen"
    if re.fullmatch(r"(?:sube|subir|subele|aumenta|aumentar)(?: el| al)? volumen", t):
        return "subir volumen"
    if re.fullmatch(r"(?:baja|bajar|bajale|reduce|reducir)(?: el| al)? volumen", t):
        return "bajar volumen"
    if re.fullmatch(r"(?:silenciar?|mutear?|mute)(?: (?:el |la )?(?:audio|sonido|volumen|pc))?", t):
        return "silenciar"

    # --- Multimedia (teclas de pausa / siguiente / anterior) ---
    if multimedia(texto):
        return "multimedia"

    # --- Ventanas ---
    if re.fullmatch(r"(?:listar? )?ventanas?", t):
        return "listar_ventanas"
    if re.fullmatch(r"(?:listar? )?plantillas", t):
        return "listar_plantillas"
    if re.match(r"modo \d+ ventanas? \d", t) or re.match(
        r"(?:maximizar?|minimizar?|cierra|cerrar|mueve|mover|ventana)\b.*"
        r"\b(?:ventanas?|todas|izquierda|derecha|arriba|abajo)\b", t
    ):
        return "ventana"

    # --- Archivo local: "archivo local V8", "busca el archivo local tarea" ---
    if re.match(rf"(?:(?:{_BUSCAR}|{_ENCONTRAR})\s+)?(?:(?:el|un|mi|los|mis)\s+)?archivos? locale?s?\b", t):
        return "buscar_archivos"

    # --- Usar el mouse sobre la pantalla ---
    if es_interaccion(t):
        return "interactuar"

    # --- YouTube / música (se busca en Opera y le pica a un resultado) ---
    if es_musica(t):
        return "youtube"

    # --- Búsquedas ---
    buscar = re.match(_BUSCAR, t)
    if buscar or re.match(_ENCONTRAR, t):
        en_web = re.search(rf"{_WEB}|\ben (?:{MOTORES})\b", t)
        if re.search(_ARCHIVO, t) and not en_web:
            return "buscar_archivos"
        if buscar or en_web:
            return "buscar_web"
        return None  # "muéstrame un ejemplo" es conversación

    # --- Analizar enlaces ("\\" = ruta de Windows, la atiende visión) ---
    if re.match(_ANALIZAR, t) and "\\" not in t and extraer_urls(texto):
        return "analizar_enlaces"

    # --- Abrir ---
    if re.match(_ABRIR, t):
        if extraer_url(texto) or re.search(r"\b(?:pagina|sitio)\b", t):
            return "abrir_url"
        return "abrir_archivo"
    if re.match(_IR, t) and extraer_url(texto):
        return "abrir_url"

    return None