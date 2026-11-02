# LLM de Clawdin: Claude + persona

Proveedor de LLM para xiaozhi-server que habla con Claude por la API nativa de Anthropic, más la persona de Clawdin (cangrejito robot tierno, castellano rioplatense con voseo).

## Qué hay acá

| Archivo | Para qué |
|---|---|
| `provider.py` | `ClaudeLLMProvider` (alias `LLMProvider`), con la misma interfaz que `core/providers/llm/base.py` del server. |
| `convert.py` | Traduce el diálogo y las herramientas del server (formato OpenAI) a mensajes y `tool_use`/`tool_result` de Anthropic. |
| `persona.py` | Identidad, emojis permitidos, frases de emergencia y armado del system prompt. |
| `prompt_template.txt` | Plantilla del system prompt, compatible con el `PromptManager` del server. |
| `xiaozhi_shim/clawdin_claude.py` | Archivo para copiar dentro del server y registrar el proveedor. |
| `testing.py` | Cliente de Anthropic falso (sin red) para tests. |
| `smoke_live.py` | Prueba en vivo opcional (sólo con `ANTHROPIC_API_KEY`). |

## Cómo conectarlo a xiaozhi-server

1. Copiá `xiaozhi_shim/clawdin_claude.py` a `core/providers/llm/clawdin_claude/clawdin_claude.py` dentro del server.
2. Poné la carpeta `server` de Clawdin en el `PYTHONPATH`, o definí `CLAWDIN_SERVER_DIR` con esa ruta.
3. Instalá el SDK en el entorno del server (`pip install anthropic`) y definí `ANTHROPIC_API_KEY` en el VPS. No pongas la clave en el `config.yaml`.
4. En el `config.yaml` (o en `data/.config.yaml`):

```yaml
selected_module:
  LLM: ClawdinClaude
  Intent: function_call        # recomendado: Claude usa herramientas nativas

prompt_template: /ruta/a/clawdin/server/clawdin/llm/prompt_template.txt
prompt: |
  Sos Clawdin, un cangrejito robot chiquito, naranja y pixelado...   # o dejá que el proveedor use la suya
system_error_response: "😔 Algo me salió mal. ¿Probamos de nuevo en un ratito?"

LLM:
  ClawdinClaude:
    type: clawdin_claude
    model_name: claude-haiku-4-5
    api_key: ${ANTHROPIC_API_KEY}   # el proveedor lee la variable; un placeholder también cae al entorno
    max_tokens: 200
    timeout: 30
    max_retries: 1
```

El texto completo de la identidad está en `persona.CLAWDIN_IDENTITY`.

## Opciones de configuración

| Clave | Default | Qué hace |
|---|---|---|
| `model_name` | `claude-haiku-4-5` | Modelo de Claude. |
| `api_key` | entorno | Clave, `${VARIABLE}` o vacío (usa `ANTHROPIC_API_KEY`). |
| `max_tokens` | `200` | Tope de la respuesta hablada. Si el server pide otro tope (por ejemplo la memoria, con 2000), se respeta. |
| `temperature`, `top_p`, `top_k` | sin enviar | Sólo se mandan si los configurás. Los que pasa el server en cada llamada se ignoran, porque los modelos nuevos rechazan valores no default. |
| `effort` | sin enviar | Para modelos que lo soportan (Haiku 4.5 no). |
| `timeout` | `30` | Segundos, o `{connect, read, write, pool}`. |
| `max_retries` | `1` | Reintentos del SDK; pocos, para no dejar esperando. |
| `base_url` | API oficial | Por si pasa por un proxy. |
| `system_prompt_mode` | `auto` | `auto`: usa el prompt del server si viene de nuestra plantilla (y le cambia la identidad si es la de fábrica, 小智); si no, usa la persona incorporada conservando `<memory>` y `<speakers_info>`. `server`: usa el del server tal cual. `clawdin`: siempre la incorporada. En `auto` y `server`, si el prompt es de nuestra plantilla, la línea "Fecha de hoy" se reescribe en castellano (el server la llena con la fecha ISO y el día en chino, 星期日). |
| `identity` | `CLAWDIN_IDENTITY` | Identidad para la persona incorporada. |
| `timezone` | `America/Argentina/Buenos_Aires` | Hora de la persona incorporada (si el sistema no tiene zonas, usa UTC−3). |
| `prompt_cache` | `auto` | `auto` cachea el prefijo estable sólo si llega al mínimo del modelo (4096 tokens en Haiku 4.5); `always` o `never`. También `cache_min_tokens` y `cache_ttl` (`5m` o `1h`). |
| `strip_direct_answer` | `true` | Saca la herramienta virtual `direct_answer` del server: Claude contesta en texto, que se escucha enseguida y mueve la carita. |
| `drop_fewshot` | `true` | Saca los ejemplos few-shot en chino que inyecta el server. |
| `strip_inner_emojis` | `true` | Deja sólo el emoji del principio (Edge TTS leería los demás en voz alta). |
| `error_messages` | ver `persona.FALLBACK_MESSAGES` | Cambia las frases de emergencia (`auth`, `busy`, `network`, `invalid`, `generic`, `refusal`, `truncated`, `cut`). |
| `studio_personality` | `true` | Lee en cada respuesta la personalidad elegida en el Studio (`personality` de `settings.json`). |

## Cómo se comporta

- Cada respuesta empieza con un emoji de la lista de `persona.ALLOWED_EMOJIS`; el server lo convierte en la emoción de la carita. Cuando le cuentan un chiste arranca con 😆 y un "¡ja, ja, ja!" (emoción `laughing`, que dispara el gesto de risa).
- Las llamadas a herramientas llegan al server completas, cuando termina el stream, con el nombre original de la herramienta (los nombres con caracteres raros se adaptan y se vuelven a traducir).
- Si la API falla, Clawdin dice una frase corta en castellano en vez de quedarse mudo. Si ya había empezado a hablar, agrega "Perdón, se me cortó la idea."
- `response_no_stream` (memoria, intención) no usa la persona y propaga los errores, porque esos llamadores esperan JSON y tienen su propio manejo.
- La hora, la fecha y la memoria van al final del system prompt, después de `<contexto>`, para no romper el cache del prefijo.
- La personalidad del Studio (más tierno, más gracioso o más serio, y cuánto habla) va en un bloque `<ajustes_de_tu_humano>` justo antes de `<contexto>`: es parte del prefijo que se cachea y cambia muy de vez en cuando. "Como siempre" y "normal" no agregan nada. Con "habla mucho", `max_tokens` sube a 320 (si la config no pide más). La memoria y la detección de intención (`response_no_stream`) no la llevan.
- La plantilla no nombra `local_address` ni `weather_info`. Si lo hiciera, el `PromptManager` del server geolocalizaría la IP con `whois.pconline.com.cn` y le pediría el clima a QWeather en chino. El clima lo contestan los intents deterministas con Open-Meteo, sin gastar tokens.

## Tests

```
cd D:\clawdin\server
..\.venv\Scripts\python.exe -m pytest tests\test_llm_convert.py tests\test_llm_provider.py tests\test_llm_persona.py tests\test_llm_live.py -q
```

Los tests usan el SDK real de Anthropic con un transporte HTTP falso (respuestas SSE armadas a mano), así que no hacen falta red ni clave. `test_llm_live.py` y `smoke_live.py` sólo llaman a la API si está definida `ANTHROPIC_API_KEY`:

```
..\.venv\Scripts\python.exe -m clawdin.llm.smoke_live
```

## Límites conocidos

- Los bloques de thinking no se guardan en el historial del server, así que no se reenvían. Con Haiku 4.5 (sin thinking) no importa; con un modelo que piensa por defecto, subí `max_tokens` y usá `effort: low`.
- En modo `intent_llm`, el server arma la respuesta hablada con un prompt propio en chino que no pasa por la persona. Usá `Intent: function_call`.
- Con `system_prompt_mode: auto` y un prompt ajeno se usa la persona incorporada. Para que el server complete la hora y la memoria con nuestra plantilla, configurá `prompt_template` apuntando a `prompt_template.txt` (es lo que hace `server/config.example.yaml`).
