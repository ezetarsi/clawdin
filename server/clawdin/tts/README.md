# Voz de Clawdin (TTS de robotito)

Edge TTS con voz rioplatense y, encima, el efecto "robotito tipo Wall-E" que se eligió con `design/voz/generar_muestras.py`. Corre en el servidor (xiaozhi-esp32-server) frase por frase.

## Qué hay acá

| Archivo | Para qué |
|---|---|
| `robot_voice.py` | El efecto (`apply_robot_voice`, función pura) y los presets (`RobotVoicePreset`). |
| `edge_synth.py` | Edge TTS + efecto, sin depender del servidor. Sirve para cualquier parte de Clawdin que quiera hablar con su voz. |
| `provider.py` | Proveedor TTS para xiaozhi-esp32-server (subclase de `TTSProviderBase`). |
| `server_plugin/clawdin_robot.py` | Puente que va dentro del servidor, en `core/providers/tts/`. |
| `render_samples.py` | Genera una muestra de cada preset en `design/voz/muestras_preset/`. |

## Cómo carga los TTS el servidor

En `core/utils/modules_initialize.py` (`initialize_tts`) el servidor toma `selected_module.TTS`, busca ese bloque dentro de `TTS:` y usa su `type`. Después `core/utils/tts.py` (`create_instance`) hace esto:

1. Se fija si existe `core/providers/tts/<type>.py`, con una ruta **relativa al directorio de trabajo** (desde donde corre `app.py`; en Docker es `/opt/xiaozhi-esp32-server`).
2. Si existe, importa `core.providers.tts.<type>` y llama a `TTSProvider(config, delete_audio_file)`.
3. Si no existe, tira `ValueError("不支持的TTS类型: ...")`.

No hay registro de plugins ni carpeta de montaje: el archivo tiene que estar físicamente ahí. Por eso, con `type: clawdin_robot`, el puente `server_plugin/clawdin_robot.py` tiene que quedar como `core/providers/tts/clawdin_robot.py`. El puente solo importa `clawdin.tts.provider`, así que la carpeta `server/` de Clawdin tiene que estar en `PYTHONPATH` (o en la variable `CLAWDIN_SERVER_DIR`).

## Formato de audio

Es el mismo contrato que `edge.py`:

- `text_to_speak(texto, None)` devuelve los bytes del audio (es el caso normal, con `delete_audio: true`).
- `text_to_speak(texto, ruta)` escribe el archivo y devuelve `None`.
- `audio_file_type = "wav"`: WAV PCM de 16 bits, mono, a 24 kHz. Edge entrega MP3, pero acá se decodifica para aplicar el efecto y se devuelve WAV, que pydub lee sin ffmpeg y sin pérdida. El servidor después lo remuestrea a `conn.sample_rate` y lo codifica en Opus, igual que con cualquier otro TTS.

## Instalación en el VPS

### Con Docker (la imagen oficial del servidor)

La imagen oficial no trae `pedalboard`, así que hace falta una capa más. Un `Dockerfile.clawdin` al lado del `docker-compose.yml`:

```dockerfile
FROM ghcr.io/xinnan-tech/xiaozhi-esp32-server:server_latest
# La imagen base usa el espejo de aliyun; con -i se usa PyPI directo.
RUN pip install --no-cache-dir -i https://pypi.org/simple pedalboard==0.9.25
```

Y en el servicio del `docker-compose.yml`:

```yaml
    build:
      context: .
      dockerfile: Dockerfile.clawdin
    environment:
      - PYTHONPATH=/opt/clawdin/server
      # - CLAWDIN_TTS_PRESET=timido_tomas   # opcional, le gana al config
    volumes:
      - ./data:/opt/xiaozhi-esp32-server/data
      - ./clawdin/server:/opt/clawdin/server:ro
      - ./clawdin/server/clawdin/tts/server_plugin/clawdin_robot.py:/opt/xiaozhi-esp32-server/core/providers/tts/clawdin_robot.py:ro
```

(`./clawdin` es el repo de Clawdin clonado en el VPS. Las rutas de la izquierda se ajustan a donde quede.)

### Sin Docker (código fuente del servidor)

```bash
pip install pedalboard==0.9.25
cp clawdin/server/clawdin/tts/server_plugin/clawdin_robot.py xiaozhi-server/core/providers/tts/
export PYTHONPATH=/ruta/a/clawdin/server
cd xiaozhi-server && python app.py
```

## Configuración

En `data/.config.yaml` del servidor:

```yaml
selected_module:
  TTS: ClawdinRobotTTS

TTS:
  ClawdinRobotTTS:
    type: clawdin_robot
    preset: timido_tomas      # nombre, letra ("A") o nombre del archivo de muestra
    output_dir: tmp/
    # Todo lo que sigue es opcional:
    # voice: es-AR-TomasNeural    # pisa la voz del preset (private_voice también, como en edge.py)
    # rate: "+5%"                 # o 5
    # pitch: "+0Hz"               # o 0
    # preset_overrides:           # cualquier campo de RobotVoicePreset
    #   ring_mix: 0.2
    #   pitch_semitones: 8
    # trim_silence: true          # recorta el silencio que Edge pone antes y después
    # lead_silence_ms: 50
    # tail_silence_ms: 200
    # cache_size: 64              # frases repetidas ("¡Chau!") sin volver a llamar a Edge; 0 lo apaga
    # proxy: http://host:puerto
    # correct_words:              # de la clase base: arreglar pronunciaciones
    #   - "Clawdin|Clodin"
```

La variable de entorno `CLAWDIN_TTS_PRESET`, si está definida, le gana a `preset`. Y a las dos les gana la voz elegida en Clawdin Studio (`voice_preset` de `data/studio/settings.json`, ver `server/clawdin/studio_api/README.md`), que el proveedor lee en cada frase: cambiarla no necesita reiniciar el server. Los porcentajes `ttsVolume`/`ttsRate`/`ttsPitch` del panel de administración no se usan con este proveedor.

## Presets

| Letra | Nombre | Voz de Edge | Idea |
|---|---|---|---|
| 0 | `wall_e_3` | es-AR-TomasNeural +5% +0Hz | La referencia elegida |
| A | `cangrejito_tomas` | es-AR-TomasNeural +8% +20Hz | Cangrejito |
| B | `bebe_robot_tomas` | es-AR-TomasNeural -5% +30Hz | Bebé robot, con vibrato |
| C | `cangrejito_mateo_uy` | es-UY-MateoNeural +8% +20Hz | Cangrejito uruguayo |
| D | `tierna_valentina_uy` | es-UY-ValentinaNeural +5% +15Hz | Tierna |
| E | `burbujita_elena` | es-AR-ElenaNeural +5% +25Hz | Burbujita |
| F | `timido_tomas` (default) | es-AR-TomasNeural -10% +15Hz | Tímido, más opaco |
| G | `chiquitin_tomas` | es-AR-TomasNeural +0% +35Hz | Nueva: agudito y suave |
| H | `pompita_elena` | es-AR-ElenaNeural +0% +20Hz | Nueva: dulce, casi sin metal ni bitcrush |
| I | `juguete_valentina_uy` | es-UY-ValentinaNeural +3% +25Hz | Nueva: juguete a cuerda |

De la 0 a la F son exactamente las de `generar_muestras.py` (hay un test que lo controla). G, H e I son nuevas, para explorar algo más inocente: menos metal (modulación en anillo más aguda y más suave), menos bitcrush, un poco de vibrato de juguete y agudos más redondeados.

## Qué cambia respecto del script de muestras

La cadena de efectos es la misma y en el mismo orden. Con `level_mode: "peak"` la salida es idéntica a la de `generar_muestras.py`, salvo los fundidos de los bordes. Para hablar frase por frase hay tres diferencias:

- **Nivel parejo:** por defecto (`level_mode: "rms"`) cada frase se lleva a -18 dBFS de energía en la parte hablada, que es la mediana de las muestras de referencia. Un limitador con anticipación evita que algún pico pase de 0.89. Con la normalización por pico de la referencia, una frase corta podía sonar más fuerte que otra.
- **Sin clics:** cada frase arranca y termina en cero exacto (fundidos de 3 y 10 ms).
- **Menos espera:** Edge pone unos 150 ms de silencio al principio y hasta 800 ms al final de cada frase. Se recorta a 50 ms antes y 200 ms después, así la primera frase sale antes y no quedan pausas largas entre frases.

## Generar muestras

Desde `D:\clawdin` (necesita internet):

```powershell
.venv\Scripts\python.exe server\clawdin\tts\render_samples.py
.venv\Scripts\python.exe server\clawdin\tts\render_samples.py --presets wall_e_3,G,H --texto "¡Hola! ¿Qué hacés?"
.venv\Scripts\python.exe server\clawdin\tts\render_samples.py --formato wav --salida C:\temp\voces
```

Corta el texto en frases, procesa cada una por separado (como el servidor hace con cada pedazo que le manda al TTS) y las pega.

Ojo: el servidor corta distinto. No corta en "." ni en ":" (solo en `?`, `!`, `;` y sus versiones chinas, y en la primera frase también en comas), y a cada pedazo le saca el "!" y el "." del final. El proveedor vuelve a cerrar los "¡" y "¿" que quedan abiertos ("¡Hola" pasa a "¡Hola!") para que Edge no pierda la entonación.

## Usarlo desde otras partes de Clawdin

```python
from clawdin.tts.edge_synth import synthesize_robot_wav

wav = await synthesize_robot_wav("¡Listo! Arranca el pomodoro.", "wall_e_3")
```

El decodificado y el efecto corren en un hilo aparte, así que no traban el event loop.

## Tests

Desde `D:\clawdin\server`:

```powershell
..\.venv\Scripts\python.exe -m pytest tests -k tts -p no:cacheprovider
```

No usan la red: Edge se simula con un MP3 de verdad generado en el momento. Los del proveedor usan la clase base y el cargador reales de `third_party/xiaozhi-esp32-server`. Solo se reemplazan el logger, el envío de audio, los reportes, el codificador Opus y `core.utils.util`, porque necesitan loguru, opuslib, pydub y requests, que no están en el venv. Si el código del servidor no está, esos tests se saltean.

## Rendimiento medido

En la PC de desarrollo, el efecto tarda unos 0.2 s para 6 a 10 s de audio (unas 50 veces más rápido que tiempo real). Lo que más pesa es Edge: entre 1.4 y 1.7 s por frase desde acá, y en el VPS habrá que medirlo.
