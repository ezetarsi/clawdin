# Reconocimiento de voz de Clawdin (Whisper en la nube)

Proveedor ASR para xiaozhi-esp32-server que manda cada frase a una API de transcripción compatible con OpenAI: **Groq** (`whisper-large-v3-turbo`, el default) u **OpenAI** (`gpt-4o-mini-transcribe`).

## Por qué no el `openai` de fábrica

El server ya trae `core/providers/asr/openai.py` (bloques `GroqASR` y `OpenaiASR` de su `config.yaml`), pero:

| | De fábrica (`type: openai`) | Clawdin (`type: clawdin_asr`) |
|---|---|---|
| Idioma | Que Whisper adivine. Con frases cortas ("chau", "pará") a veces transcribe en otro idioma. | `language: es` |
| Vocabulario | Nada | `prompt` corto con "Clawdin", "Claude Code", "pomodoro" |
| Event loop | `requests` sincrónico adentro de una corrutina: mientras transcribe se frena todo el server | `aiohttp`, no bloquea |
| Ruido | Devuelve lo que sea | Descarta las alucinaciones típicas ("Subtítulos realizados por la comunidad de Amara.org", "¡Gracias por ver el video!") y el eco del prompt |
| Errores | Sin reintento | Un reintento corto ante red, 429 o 5xx; 401/403 no se reintentan |
| Archivo | Escribe un WAV en `tmp/` por frase | WAV en memoria (sólo escribe si `delete_audio: false`) |

Los bloques de fábrica (`GroqASR`, `OpenaiASR`) no vienen armados en `server/config.example.yaml`: no leen `${VARIABLE}`, así que necesitarían la clave escrita en `data/.config.yaml`. Si hiciera falta volver a ellos, agregalos en una plantilla propia con `api_key: ${GROQ_API_KEY}` y poné `CLAWDIN_ASR=GroqASR`.

## Qué hay acá

| Archivo | Para qué |
|---|---|
| `whisper_client.py` | El pedido HTTP, la configuración, la limpieza de alucinaciones. No depende del server. |
| `provider.py` | `ClawdinASRProvider` (alias `ASRProvider`), subclase de `ASRProviderBase` del server. |
| `server_plugin/clawdin_asr.py` | Puente que va en `core/providers/asr/clawdin_asr.py` (lo copia `clawdin.deploy.install_into_server`). |

## Configuración

En `data/.config.yaml` (ya está en `server/config.example.yaml`):

```yaml
selected_module:
  ASR: ClawdinASRGroq

ASR:
  ClawdinASRGroq:
    type: clawdin_asr
    base_url: https://api.groq.com/openai/v1/audio/transcriptions
    model_name: whisper-large-v3-turbo
    api_key: ${GROQ_API_KEY}      # o vacío: usa GROQ_API_KEY del entorno
    language: es
    output_dir: tmp/
```

| Clave | Default | Qué hace |
|---|---|---|
| `base_url` | Groq | URL completa de `/audio/transcriptions`. |
| `model_name` | `whisper-large-v3-turbo` | Modelo. |
| `api_key` | entorno | Clave, `${VARIABLE}` o vacío. Si está vacía usa `GROQ_API_KEY` (URL de Groq), `OPENAI_API_KEY` (URL de OpenAI) o `CLAWDIN_ASR_API_KEY` (otra), o la variable que diga `api_key_env`. Sin clave, el server no arranca y dice cuál falta. |
| `language` | `es` | `""` para que adivine. |
| `prompt` | `Clawdin, Claude Code, pomodoro, mate.` | `""` lo apaga. Whisper lo toma como "texto anterior" (máximo 224 tokens). Poné sólo vocabulario, nunca frases que alguien le diría a Clawdin: si la transcripción es (casi) el prompt entero se descarta como eco. |
| `temperature` | `0` | `null` no la manda. |
| `response_format` | `json` | `text` también funciona. |
| `timeout`, `connect_timeout` | `10`, `4` | Segundos. |
| `max_retries` | `1` | Reintentos ante red, 429 o 5xx. |
| `extra_fields` | `{}` | Campos extra del multipart. Una lista va como `campo[]` repetido. |
| `ignored_phrases`, `ignored_fragments` | ver `whisper_client.py` | Frases que se descartan enteras / fragmentos que descartan toda la frase. |
| `proxy` | ninguno | Proxy HTTP. |

## Modelos (verificado en la documentación oficial el 4 de octubre de 2026)

- **Groq** (`https://api.groq.com/openai/v1/audio/transcriptions`): `whisper-large-v3-turbo` y `whisper-large-v3`. Aceptan `language` (ISO-639-1) y `prompt` (hasta 224 tokens). Cobran como mínimo 10 segundos por pedido. Claves en https://console.groq.com/keys.
- **OpenAI** (`https://api.openai.com/v1/audio/transcriptions`): `gpt-4o-mini-transcribe`, `gpt-4o-transcribe` y `whisper-1` aceptan `language` y `prompt`. El modelo recomendado ahora es `gpt-transcribe`, que reemplaza `language` por `languages` (lista) y agrega `keywords` (lista). **A verificar:** cómo viajan esas listas en un multipart crudo; `extra_fields` las manda como `languages[]` y `keywords[]`, igual que `timestamp_granularities[]`. Claves en https://platform.openai.com/api-keys.

## Tests

```
D:\clawdin\.venv\Scripts\python.exe -m pytest D:\clawdin\server\tests\test_asr_whisper_client.py D:\clawdin\server\tests\test_asr_provider.py -q
```

- `test_asr_whisper_client.py`: configuración y claves, campos del multipart, limpieza, y pedidos HTTP reales contra un servidor `aiohttp` local que hace de Groq (JSON, texto, 401 sin reintento, 429/503 con reintento, timeout, conexión rechazada, JSON roto).
- `test_asr_provider.py`: la clase base real del server (`speech_to_text_wrapper`, que es lo que llama `handle_voice_stop`) y el cargador real `create_instance("clawdin_asr", ...)` con el puente copiado en una copia del árbol.

No se probó contra Groq ni OpenAI de verdad (no hay claves en esta máquina).
