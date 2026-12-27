# Éter

Asistente de escritorio para Windows. Platica, busca, abre cosas, le da clic a lo que le pides y muestra hologramas que mueves con las manos. Los modelos de inteligencia artificial y la voz corren en tu propia PC.

## Cómo nació

Vi un video en Instagram de una persona que decía haber creado a Jarvis y pensé: «Yo puedo». Empecé a diseñar sin investigar, solo con lógica.

1. **Controlar.** Pensé: «Jarvis controla, Éter lo hará». Comencé por los comandos para buscar y manejar los archivos de mi computadora, y después agregué el control de volumen.
2. **Leer.** Éter no podía buscar en internet, y deduje que si podía leer, podía recopilar. Al inicio solo leía enlaces; después ya entraba a ellos. Con la jerarquía del HTML y un algoritmo de análisis que creé a partir de mi investigación en gramática, logré que diera respuestas inteligentes sin usar un modelo de IA.
3. **Detenerme.** Escribí archivos enormes de gramática hasta que entendí que ese no era el camino, y dejé el proyecto por un tiempo.
4. **Ver.** Volví con otra idea: darle ojos a una computadora. En esa etapa también agregué juegos a su interfaz y programé bots con el nombre de Éter.
5. **Conversar.** Descubrí Ollama y lo integré con mi motor matemático y el análisis de pantalla.

## Cómo se construyó

Con esa base ya hecha, seguí desarrollando Éter junto a Claude, la IA de Anthropic. Trabajamos así: yo planteaba la idea, la lógica y, en varias partes, un código base avanzado; Claude lo integraba, lo ampliaba y lo probaba; yo lo usaba, encontraba los fallos y decidía qué cambiar.

**Lo que aporté:**

- **La idea y la dirección:** qué debía hacer Éter, cómo debía comportarse y qué se quedaba fuera.
- **El análisis de textos:** comparar varias páginas según su estructura, su contexto y su jerarquía de títulos, para quedarse con aquello en lo que coinciden.
- **La visión:** mis algoritmos para analizar imágenes, video y pantalla, con bordes, figuras, jerarquía y profundidad. Puse como regla conservarlos en lugar de cambiarlos por motores ya hechos.
- **VnAct, la base de los hologramas:** el código con el que Éter reconoce personas, sigue la mano y muestra figuras 3D que se mueven con ella. Sus algoritmos originales siguen en `modules/hologramas/vn_act.py`.
- **El diseño de las funciones:** los gestos, anclar piezas al cuerpo calculando la profundidad con el tamaño de la mano, los permisos por persona, guardar las figuras ya creadas y los hologramas en la cámara mientras juego.

**Lo que aportó Claude:**

- Programar gran parte de las funciones nuevas a partir de esas ideas: la voz local, los clics, los encargos de varios pasos, los hologramas avanzados y el modo juego.
- Conectar mis módulos entre sí, optimizarlos y corregir errores.
- Hacer pruebas y mediciones para comparar opciones.

## Qué hace

- **Voz:** dile «Éter» y lo que necesitas. Escucha y contesta en español.
- **Hologramas:** aparecen sobre la imagen de tu cámara. Los creas con la voz y los agarras, giras, lanzas o desarmas con las manos. También puedes ponerte un casco y exportar tus figuras a STL para imprimirlas en 3D.
- **Modo juego:** muestra a Éter en un recuadro mientras juegas y se puede grabar con OBS Studio.
- **Búsqueda:** abre las páginas, compara lo que dicen y te lo resume.
- **Clics por voz:** «dale clic a Guardar».
- **Encargos:** le pides algo de varios pasos y deduce cómo hacerlo.
- **Visión:** detecta y describe lo que hay en una imagen, un video o tu pantalla.
- **Archivos, música, ventanas y volumen.**

## Requisitos

| | |
|---|---|
| Sistema | Windows 10 u 11 |
| Python | 3.13 (con la que está probado) |
| Tarjeta de video | NVIDIA de 8 GB; probado en una RTX 3070 |
| Memoria | Probado con 32 GB de RAM |
| Espacio libre | Unos 30 GB; los modelos ocupan casi 25 |
| [Ollama](https://ollama.com) | Para la charla, el código y la visión |

Opcionales:

- **Cámara:** hologramas.
- **Micrófono:** voz.
- **Opera:** música de YouTube.
- **[Tesseract](https://github.com/UB-Mannheim/tesseract/wiki)** en `C:\Program Files\Tesseract-OCR`: leer el texto de la pantalla.
- **OBS Studio:** grabar el modo juego.

## Instalación

1. Instala Python y Ollama.
2. En esta página, elige **Code → Download ZIP** y descomprímelo.
3. Abre PowerShell dentro de esa carpeta y ejecuta:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m playwright install chromium
```

4. Descarga la voz y el oído de Éter (unos 500 MB):

```powershell
.\.venv\Scripts\python -m piper.download_voices es_MX-claude-high --data-dir data/voz
.\.venv\Scripts\python -c "from faster_whisper import download_model; download_model('small', output_dir='data/voz/whisper-small')"
```

5. Descarga los modelos:

```powershell
ollama pull qwen3.5:9b
ollama pull gemma4:12b
ollama pull qwen2.5-coder:7b
ollama pull lfm2.5:8b
```

Para empezar basta con `qwen3.5:9b`. Los otros se usan en el modo profundo y la música (Gemma), el código (Qwen Coder) y para contestar mientras la tarjeta de video está ocupada (LFM).

## Abrirlo

```powershell
.\.venv\Scripts\python main.py
```

## Primeros comandos

| Di o escribe | Qué pasa |
|---|---|
| `ayuda` | Lista completa de comandos |
| `activa la escucha` | Empieza a oírte |
| `modo charla` | Platica contigo |
| `abre los hologramas` | Prende la cámara |
| `crea un cubo rojo` | Aparece un holograma |
| `hazme una espada` | La diseña y la arma |
| `modo juego` | Recuadro para jugar y grabar |
| `modo cámara` | Hologramas limpios para tu video |
| `Éter, para` | Se calla |

## Privacidad

- Tus conversaciones y las caras que registres se guardan solo en la carpeta `data` de tu PC. No la compartas.
- Las búsquedas y la música sí usan internet.
- Éter puede mover el mouse y abrir programas cuando se lo pides. No lo dejes escuchando sin que estés presente.

## Limitaciones

- Solo funciona en Windows y en español.
- Las figuras «de manera exacta» usan un motor aparte que no viene incluido.
- Con menos de 8 GB en la tarjeta de video, los modelos pueden ir muy lentos. Puedes elegir otro con `usa el modelo [nombre]`.

## Créditos

Usa PySide6, OpenCV, MediaPipe, YuNet, Piper, Whisper (faster-whisper), Playwright y Ollama. Cada uno conserva su propia licencia.

## Licencia

© 2026 ROMLEN (TonyRomLen). Todos los derechos reservados. Puedes descargar Éter y usarlo de forma personal; para cualquier otra cosa, lee [LICENSE](LICENSE).
