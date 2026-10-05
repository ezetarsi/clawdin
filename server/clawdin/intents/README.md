# Intents deterministas de Clawdin

Respuestas rápidas en castellano rioplatense que **no gastan ni un token de LLM**:
hora, fecha, timers, alarmas, volumen, brillo, clima, "chau", "callate",
"silenciá el micrófono", pomodoro y la viborita. Todo lo demás sigue de largo
hacia Claude como siempre.

Las respuestas son cortas, en voseo, arrancan con un emoji del mapa de
emociones del servidor (así la carita reacciona antes del audio) y se dicen con
el TTS configurado, o sea con la voz de robotito de Clawdin.

## Qué entiende

| Intent | Ejemplos | Qué hace |
|---|---|---|
| `time` | "¿qué hora es?", "¿me decís la hora?", "¿tenés hora?" | "🙂 Son las tres y 20 de la tarde." |
| `date` | "¿qué día es hoy?", "¿a cuánto estamos?", "¿qué día es mañana?", "¿en qué año estamos?" | "🙂 Hoy es domingo 4 de octubre." |
| `timer_start` | "poné un timer de 5 minutos", "avisame en media hora", "timer de una hora y media", "poneme un timer de 12 minutos para los fideos" | `self.timer.start` |
| `timer_ask` | "poné un timer" | "🤔 ¿De cuánto tiempo?" y espera la respuesta 30 s |
| `timer_cancel` / `timer_status` | "cancelá el timer", "¿cuánto falta?" | `self.timer.cancel` / `self.timer.status` |
| `alarm_set` | "poné una alarma a las 7", "despertame mañana a las 7 y media", "alarma 6:30" | `self.alarm.set` |
| `alarm_ask` / `alarm_cancel` | "poné una alarma", "apagá la alarma" | pregunta la hora / `self.alarm.cancel` |
| `volume` | "subí el volumen", "bajá un poco el volumen", "volumen al 50", "hablá más fuerte" | `self.audio_speaker.set_volume` (relativo: lee antes `self.get_device_status`) |
| `brightness` | "subí el brillo", "brillo al 40", "poné la pantalla más oscura" | `self.screen.set_brightness` |
| `weather` | "¿qué clima hace?", "¿va a llover mañana?", "¿llevo paraguas?", "¿cómo está el clima en Córdoba?", y después "¿y mañana?" | Open-Meteo, sin API key |
| `exit` | "chau", "nos vemos", "hasta mañana", "me voy a dormir", "eso es todo" | se despide y cierra la sesión al terminar el audio |
| `stop` | "callate", "silencio", "basta", "pará de hablar" | corta lo que está diciendo y cierra la sesión (configurable) |
| `mic_mute` | "silenciá el micrófono", "dejá de escucharme" | `self.microphone.mute` y cierra la sesión |
| `pomodoro_start` / `pomodoro_stop` | "poné un pomodoro", "pomodoro de 50", "modo foco", "cancelá el pomodoro" | `self.clawdin.start_pomodoro {"minutes": 25}` / `self.clawdin.stop_pomodoro` |
| `game_start` | "juguemos a la viborita", "quiero jugar al snake" | `self.game.start {"name": "snake"}` |

Los patrones se anclan a la frase **entera** (después de sacar "hola Clawdin",
"che", "por favor", "¿me podés decir...?", etc.). Por eso "¿qué hora es en
Japón?", "contame un chiste", "callate y escuchame" o "¿qué tiempo tengo para
terminar esto?" no matchean y van al LLM. Si el clima se pide para un lugar que
el geocoder no encuentra, también va al LLM. La normalización tolera tildes,
mayúsculas, números en letras ("veinticinco minutos"), "%", "7.30" y variantes
del ASR ("taimer", "vivorita", "Clodin", "Claudín").

## Dónde se engancha

```
ASR / texto ─► receiveAudioHandle.startToChat()
                 └─► intentHandler.handle_user_intent(conn, text)
                       ├─ check_direct_exit()        (exit_commands del config)
                       ├─ checkWakeupWords()
                       ├─ ★ clawdin: handle_clawdin_intent(conn, text) ─► True: termina acá, no hay LLM
                       └─ if intent_type == "function_call": return False ─► conn.chat() ─► LLM
```

El parche agrega **un bloque** en
`main/xiaozhi-server/core/handle/intentHandler.py`, dentro de
`handle_user_intent()`, justo después de
`if await checkWakeupWords(conn, filtered_text): return True` y antes de
`if conn.intent_type == "function_call":` (línea ~39 en el commit 87c6df7 de
xiaozhi-esp32-server). Como va antes de ese `return False`, funciona con
cualquier modo de `Intent` (`function_call`, `intent_llm` o `nointent`).
Si `handle_clawdin_intent` devuelve `True`, `startToChat()` sale sin llamar a
`conn.chat()`. Si el paquete no se puede importar, loguea un warning y el
servidor sigue igual que siempre. El diff exacto está en
`deploy/intentHandler.patch`.

Cuando matchea, `xiaozhi_hook.py`:

1. arranca un turno nuevo (`sentence_id`) y manda el STT al dispositivo; para
   "callate" en cambio llama a `handleAbortMessage`;
2. en una tarea aparte (para no bloquear el websocket por el que vuelven las
   respuestas MCP del dispositivo) ejecuta las herramientas del dispositivo,
   manda el mensaje de emoción (`textUtils.get_emotion`) y encola el texto en
   `conn.tts` con la misma secuencia FIRST / texto / LAST que `speak_txt`;
3. guarda la pregunta y la respuesta en el historial del LLM, así un "¿y por
   qué?" posterior tiene contexto;
4. si el intent lo pide, pone `close_after_chat` (se cierra al terminar el
   audio) o cierra directo si no hay nada que decir.

## Cómo instalarlo en el VPS

Con `deploy/` (Docker) no hay que hacer nada de esto a mano: la imagen corre
`clawdin.deploy.install_into_server`, que copia los puentes de LLM, TTS y ASR
y aplica este parche. Los pasos sueltos, por si se instala sin Docker:

1. Copiar la carpeta `server` de Clawdin, por ejemplo a `/opt/clawdin/server`.
2. Hacer que Python la encuentre: `PYTHONPATH=/opt/clawdin/server` en el
   servicio (systemd `Environment=` o `environment:` en docker-compose, con el
   volumen montado). Alternativa: usar `--add-path` en el paso 3.
3. Aplicar el parche (idempotente, deja backup `intentHandler.py.clawdin-orig`
   y conserva los finales de línea):

   ```bash
   python /opt/clawdin/server/clawdin/intents/deploy/apply_patch.py /opt/xiaozhi-esp32-server
   python .../apply_patch.py /opt/xiaozhi-esp32-server --check     # 0 = parcheado
   python .../apply_patch.py /opt/xiaozhi-esp32-server --revert
   ```

   Con la imagen Docker oficial, el código del servidor está en
   `/opt/xiaozhi-esp32-server` (es `main/xiaozhi-server`). Se puede aplicar en
   un `Dockerfile` propio con `RUN python .../apply_patch.py /opt/xiaozhi-esp32-server --add-path /opt/clawdin/server`.
   También sirve `git apply deploy/intentHandler.patch` desde la raíz del repo
   de xiaozhi-esp32-server.
4. Agregar la sección de configuración (opcional, todo tiene default) en
   `data/.config.yaml`.
5. **No** poner "chau" ni "nos vemos" en `exit_commands`: esa lista cierra la
   conexión antes de llegar al hook y Clawdin no se despediría.
6. Reiniciar y buscar `intent determinista` en el log.

## Configuración

```yaml
clawdin_intents:
  enabled: true
  timezone: America/Argentina/Buenos_Aires
  weather:
    enabled: true
    location_name: Buenos Aires
    latitude: -34.6037
    longitude: -58.3816
    country_code: AR          # se prefiere al geocodificar "clima en Córdoba"
    timeout_s: 4
    cache_ttl_s: 600
  pomodoro_default_minutes: 25
  pomodoro_max_minutes: 120     # el firmware acepta de 1 a 120
  timer_max_seconds: 86400
  volume_step: 20             # "subí el volumen"
  brightness_step: 20
  small_step: 10              # "un poco", "un toque"
  big_step: 35                # "mucho", "un montón"
  volume_min: 10              # "volumen al mínimo"
  brightness_min: 5
  stop_closes_session: true   # "callate" también termina la sesión
  device_tool_timeout_s: 5
  record_in_dialogue: true
  pending_ttl_s: 30           # cuánto espera la respuesta a "¿de cuánto tiempo?"
  disabled_intents: []        # p. ej. [weather, game_start]
  tool_names:                 # por si el firmware usa otros nombres
    mic_mute: self.microphone.mute
```

No hay claves ni secretos: Open-Meteo no pide API key. Si el sistema no tiene
base de zonas horarias, se usa un offset fijo (Argentina: UTC-3).

## Contrato con el firmware (herramientas MCP del dispositivo)

Las tres primeras vienen con xiaozhi-esp32 y las del pomodoro las registra la
placa de Clawdin (`firmware/clawdin/boards/clawdin-amoled-1.75`). El resto
todavía **no existen en el firmware** (roadmap v2): si se piden, Clawdin dice
"😳 Uy, eso todavía no lo sé hacer.", sin inventar. Se pueden apagar con `disabled_intents` o cambiar
de nombre con `tool_names`. `server/tests/test_integration_wiring.py` compara
esta tabla con el código del firmware y avisa cuando aparezca una nueva.

| Clave | Herramienta | Argumentos | Respuesta | ¿En el firmware? |
|---|---|---|---|---|
| `device_status` | `self.get_device_status` | `{}` | JSON con `audio_speaker.volume` y `screen.brightness` | sí (xiaozhi) |
| `set_volume` | `self.audio_speaker.set_volume` | `{"volume": 0-100}` | `true` | sí (xiaozhi) |
| `set_brightness` | `self.screen.set_brightness` | `{"brightness": 0-100}` | `true` | sí (xiaozhi) |
| `timer_start` | `self.timer.start` | `{"seconds": int, "label": str opcional}` | `true` | no |
| `timer_cancel` | `self.timer.cancel` | `{}` | `true` (error si no había) | no |
| `timer_status` | `self.timer.status` | `{}` | `{"remaining_seconds": N}`; `0` o `{"active": false}` si no hay | no |
| `alarm_set` | `self.alarm.set` | `{"hour": 0-23, "minute": 0-59, "seconds_from_now": int}` | `true` | no |
| `alarm_cancel` | `self.alarm.cancel` | `{}` | `true` | no |
| `focus_start` | `self.clawdin.start_pomodoro` | `{"minutes": 1-120}` (default 25) | `true` | sí (Clawdin) |
| `focus_stop` | `self.clawdin.stop_pomodoro` | `{}` | `true` | sí (Clawdin) |
| `game_start` | `self.game.start` | `{"name": "snake"}` | `true` | no |
| `mic_mute` | `self.microphone.mute` | `{}` | `true` | no |

Notas para el firmware:

- `label` en `self.timer.start` tiene que declararse con valor por defecto
  (`""`): el firmware rechaza llamadas a las que les falte un argumento sin
  default, y el label solo se manda cuando el usuario lo dijo.
- `seconds_from_now` ya resuelve "mañana", "de la tarde" y la próxima
  ocurrencia; `hour`/`minute` van en 24 h por si el dispositivo prefiere su reloj.
- Las herramientas se pueden registrar con `AddUserOnlyTool`: así no aparecen
  en la lista de herramientas que ve el LLM (ahorra tokens en cada pedido) y el
  hook igual las llama directo por JSON-RPC `tools/call` (el firmware no
  restringe la llamada, solo el listado). Si se registran con `AddTool`, el
  hook usa `call_mcp_tool` de upstream.
- Si una herramienta falla o no contesta a tiempo, Clawdin dice una frase de
  error corta ("😔 Uy, no pude poner el timer.") y no llama al LLM.
- Si el firmware no la tiene (contesta `Unknown tool`), dice "😳 Uy, eso
  todavía no lo sé hacer." y, en esa misma conexión, ya no pregunta "¿De cuánto
  tiempo?" ni "¿Para qué hora?" antes de decirlo.
- El clima no frena el turno: el texto reconocido sale al aparato enseguida y
  Open-Meteo se consulta en segundo plano. Si el lugar no existe, el turno
  sigue con Claude.

## Uso directo (sin xiaozhi-server)

```python
from clawdin.intents import ClawdinIntents, IntentsConfig, SessionState

engine = ClawdinIntents(IntentsConfig())
session = SessionState()
result = await engine.handle("Poné un timer de 5 minutos", session)
result.reply        # "😉 Listo, timer de 5 minutos."
result.tool_calls   # [DeviceToolCall(name="self.timer.start", arguments={"seconds": 300})]
result.skip_llm     # True
result.to_dict()    # para logs o para otro transporte
```

`handle()` devuelve `None` cuando la frase tiene que ir al LLM. Para tests, el
reloj (`clock`), el cliente de clima (`OpenMeteoClient(fetch_json=...)`) y el
azar de las despedidas (`rng`) se inyectan.

## Tests

```bash
D:\clawdin\.venv\Scripts\python.exe -m pytest D:\clawdin\server\tests\test_intents.py D:\clawdin\server\tests\test_intents_engine.py D:\clawdin\server\tests\test_intents_hook.py -q
```

Sin red ni dependencias del servidor: el HTTP del clima es falso, y el hook se
prueba ejecutando el `intentHandler.py` real de `third_party`, ya parcheado,
contra módulos stub de xiaozhi. También se verifica (leyendo el código de
`third_party` con `ast`) que siguen existiendo las funciones y firmas de
upstream que usa el puente, y que el mapa de emojis es el mismo.

## Archivos

- `normalize.py`, `numbers.py`: limpieza del texto del ASR.
- `matcher.py`: patrones → `IntentMatch` (puro, sin efectos).
- `timeparse.py`: duraciones, horas y cómo se dicen en voz alta.
- `engine.py`: `ClawdinIntents`, arma el `IntentResult` (respuesta, herramientas, flags).
- `weather.py`: cliente Open-Meteo y frases del clima.
- `result.py`, `config.py`, `emotions.py`: tipos, configuración y emojis.
- `xiaozhi_hook.py`: puente con xiaozhi-server.
- `deploy/apply_patch.py`, `deploy/intentHandler.patch`: el parche de deploy.
