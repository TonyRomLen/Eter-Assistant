# Éter

Asistente de escritorio para Windows. Platica, busca, abre cosas, le da clic a lo que le pides y muestra hologramas que mueves con las manos. Los modelos de inteligencia artificial y la voz corren en tu propia PC.

## Cómo nació

La versión corta:

1. Un día dije: «¿Cuánto a que meto la IA en mi computadora sin necesidad de internet?».
2. Después dije: «Debe ser mi asistente».
3. Y después: «A huevo, metámosle hologramas».

La versión larga:

Vi un video en Instagram de un wey que decía que había creado a Jarvis y dije: «Yo puedo». Me puse a diseñar sin investigar nada, solo con mi mente y lógica.

**Primero, controlar.** Pensé: «Jarvis controla, Éter lo hará». Empecé con los comandos: buscar y hacer cosas en los archivos de mi compu, y después el control de volumen.

**Luego, leer.** Éter no podía buscar en internet, y deduje que si podía leer, podía recopilar. Al inicio solo leía enlaces; después ya entraba a ellos. Con la jerarquía del HTML y un algoritmo de análisis que creé a partir de mi investigación en gramática, logré que diera respuestas inteligentes, todavía sin ningún modelo de IA.

**Me atoré.** Hice archivos gigantes de gramática hasta que me di cuenta de que por ahí no era, y me rendí por un tiempo.

**Después, ver.** Volví con otra idea: darle ojos a una computadora. También le metí juegos y programé bots con su nombre para su interfaz.

**Y al final, platicar.** Descubrí Ollama y lo integré junto a mi motor matemático y la visión de pantalla con análisis. Desde ahí seguí construyendo Éter con ayuda de Claude: la voz local, los hologramas y el modo juego.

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
