# Hablar con Clawdin desde el navegador

La sección **Hablar** de Clawdin Studio es para charlar con Clawdin sin la placa: mantenés apretado un botón (o la barra espaciadora), hablás, soltás y Clawdin te contesta con su voz de robotito. Ves lo que dijiste, lo que contestó y la carita reaccionando: escucha, piensa, habla y pone la cara de la emoción de la respuesta. Es el mismo cerebro que el aparato (intents, Claude, la voz elegida en el Studio), así que sirve para probar el server de voz antes de que llegue la placa y, después, para hablarle desde otra compu.

## Cómo se usa

1. Entrá al Studio (`https://<tu dominio>/`) con Chrome o Edge y abrí **Hablar**.
2. Tocá **Empezar a charlar**. El navegador te pide permiso para usar el micrófono: aceptalo.
3. **Mantené apretado** el botón grande (o la barra espaciadora, o Enter con el botón enfocado) mientras hablás, y soltá al terminar. Si preferís, **un toque corto** deja el micrófono abierto hasta el próximo toque (así también se usa con un lector de pantalla).
4. Apretar mientras Clawdin habla lo interrumpe y empieza a escucharte.
5. También le podés **escribir** (campo "O escribile"): va como si lo hubieras dicho.
6. **Terminar charla** cierra la conexión y suelta el micrófono. Salir de la sección también.

Si negaste el micrófono, la página explica cómo habilitarlo: el candado (o el ícono del micrófono) al lado de la dirección → Micrófono → Permitir, y de nuevo **Empezar a charlar**.

## Qué necesita

- **Chrome o Edge** actualizados: usa WebCodecs (`AudioEncoder` y `AudioDecoder` con Opus), AudioWorklet y `getUserMedia`. Si al navegador le falta algo (o no codifica Opus a 16 kHz), la página lo detecta y lo avisa.
- **Una página segura**: `https://` (como queda detrás de Caddy) o `http://localhost`. Desde otra compu de la red por `http://<IP>:8080` el navegador no deja usar el micrófono.
- **Un proxy que pase el WebSocket**: Caddy lo hace solo. Detrás de otro proxy, `/api/voice/ws` necesita el upgrade de WebSocket y un timeout de lectura de más de una hora (el ejemplo de nginx de [deploy/README.md](../deploy/README.md#tls-con-nginx-en-vez-de-caddy) lo trae); si no, la página dice "No pude abrir la conexión de voz con el Studio".
- **El server de voz andando** con sus claves en `deploy/.env`: `GROQ_API_KEY` (u `OPENAI_API_KEY` con `CLAWDIN_ASR=ClawdinASROpenAI`) para entender lo que decís y `ANTHROPIC_API_KEY` para contestar. Si xiaozhi no está o no acepta la conexión, la charla se corta con "No pude conectar con el servidor de voz".
- Nada más en el deploy: el Studio entra a xiaozhi por la red interna de Docker con los valores de fábrica (abajo).

## Cómo funciona

```
navegador (Hablar)                    Studio (aiohttp)                          xiaozhi-server
  POST /api/voice/ticket (Bearer) ──▶ ticket de un solo uso (30 s)
  wss://dominio/api/voice/ws?ticket ─▶ canjea el ticket, una charla a la vez
                                       POST http://xiaozhi:8003/xiaozhi/ota/ ──▶ token del aparato virtual
                                       ws://xiaozhi:8000/xiaozhi/v1/ ──────────▶ verifica el token
  hello ────────────────────────────▶ (lo rearma: Opus 16 kHz, 60 ms, sin MCP) ▶ hello
  listen start · Opus · listen stop ▶ ──────────────────────────────────────────▶ ASR ─▶ intents / Claude ─▶ TTS
  ◀──────────────────────────────────  stt · llm (emoción) · tts · Opus ◀──────────
```

- **El ticket.** El navegador no puede mandar `Authorization` al abrir un WebSocket. Por eso la página pide primero un ticket con el token del Studio (`POST /api/voice/ticket`, como el resto de la API) y lo pone en la URL del WebSocket. Sirve una sola vez, vence a los 30 segundos y el Studio guarda sólo su SHA-256. El token del Studio nunca viaja en una URL, y el log de acceso del Studio no escribe la query.
- **El aparato virtual.** El Studio entra a xiaozhi como si fuera un aparato más, con su propio `Device-Id` (`02:00:00:c1:a7:d1`, una MAC administrada localmente) y un `Client-Id` nuevo por charla. El token se lo pide al OTA de xiaozhi igual que la placa (`websocket.token`), así el Studio no necesita `CLAWDIN_AUTH_KEY`. Va por la red interna de Docker: no pasa por Caddy, cuyo filtro de `Device-Id` sólo protege `/xiaozhi/` desde Internet. No hace falta agregar ese `Device-Id` a `CLAWDIN_DEVICE_ID`.
- **El audio.** Ida: micrófono → AudioWorklet (`studio/js/talk-worklet.js`) → 16 kHz mono → tramas de 60 ms → `AudioEncoder` Opus, en modo manual (`listen start` al apretar, `listen stop` al soltar, como el aparato con BOOT). Vuelta: los paquetes Opus de xiaozhi → `AudioDecoder` → una cola con tiempos en un `AudioContext`, cada pedazo pegado al anterior. Chrome decodifica Opus a 48 kHz aunque xiaozhi lo mande a 24 kHz (visto en las pruebas): la cola usa la frecuencia que trae cada `AudioData`.
- **Lo que pasa por el puente.** Del navegador a xiaozhi, sólo `hello` (rearmado), `listen` (`start`, `stop` y `detect` con texto, hasta 300 caracteres) y `abort`, y audio de hasta 8 KB por mensaje. De xiaozhi al navegador, todo menos MCP y los textos que no son JSON. Lo que no pasa se cuenta y va en una sola línea del log, al cerrar la charla.
- **Escribir y después hablar.** xiaozhi 0.9.7 prende `just_woken_up` con cualquier `listen detect` con texto que no sea la palabra de activación, y desde la primera trama de audio que llega después tira 2 s de audio. Con la placa no pasa (su palabra de activación no lo prende), pero acá la próxima frase hablada se perdía entera si duraba menos de 2 s. Por eso el puente manda una trama de Opus de silencio justo detrás de cada texto: los 2 s corren mientras Clawdin contesta.
- **Interrumpir.** Apretar o escribir mientras Clawdin habla (o piensa) manda `abort`, corta lo que suena y descarta lo que el decodificador tenía pendiente. Lo que siga llegando de esa respuesta se tira hasta el `tts stop` con el que xiaozhi contesta el `abort`. Lo que dijiste en el turno anterior puede llegar con el botón apretado (xiaozhi procesa los mensajes de a uno y el ASR tarda): va a la charla, pero no cambia el estado ni deja el micrófono abierto.
- **La cara** es el iframe del mockup (`face/`), con la misma tabla de emociones que el director del firmware (un test las compara). Con movimiento reducido no hay gestos de una vez, la emoción queda quieta todo el turno y la carita se congela entre gesto y gesto, sin parpadear ni seguir el puntero (`clawdin:still` de `face/preview.js`).

Código: `server/clawdin/studio_api/voice_bridge.py` (tickets y puente), `studio/js/talk.js` (audio, protocolo, estados y cara), `studio/js/sections/hablar.js` (la vista y el teclado).

## Límites

| Qué | Cuánto | Variable del Studio |
|---|---|---|
| Charlas abiertas | Una a la vez (otra pestaña recibe "Ya hay una charla abierta") | — |
| Duración de una charla | 10 minutos | `STUDIO_VOICE_MAX_SECONDS` (30 a 3600) |
| Sin mensajes en ninguna dirección | 2 minutos | `STUDIO_VOICE_IDLE_SECONDS` (10 hasta la duración) |
| Cada vez que hablás | 30 segundos (corta solo) | — |
| Sin texto reconocido después de soltar | 8 segundos: "No te entendí" | — |
| Conectar con xiaozhi (token y websocket) | 8 segundos; la página espera el saludo 12 | — |
| Ticket | 30 segundos, un solo uso | — |

Las variables van en `deploy/.env` (comentadas en `deploy/.env.example`); `deploy/docker-compose.yml` se las pasa al Studio y, vacías, quedan los valores de fábrica. Para apagar Hablar: `STUDIO_VOICE_WS_URL=none` y `docker compose up -d studio`. Para casos raros: `STUDIO_VOICE_OTA_URL` (`http://xiaozhi:8003/xiaozhi/ota/`; `none` si xiaozhi no pide token) y `STUDIO_VOICE_DEVICE_ID`. Sin Docker, xiaozhi no se llama `xiaozhi`: ver el paso 5 de "Sin Docker" en [deploy/README.md](../deploy/README.md).

El token del Studio ahora también permite charlar, y cada charla gasta las claves de Groq (u OpenAI) y Anthropic: es un motivo más para que sea largo y no ande suelto.

Lo que no hace: desde el navegador Clawdin no maneja el aparato. Volumen, brillo, pomodoro o modo drama son herramientas MCP de la placa; el aparato virtual no tiene ninguna (los intents contestan igual, pero no pasa nada).

## Privacidad

- El micrófono queda abierto mientras dura la charla (el navegador lo muestra), pero la pista está apagada entre turno y turno: el audio sale de la compu **sólo mientras apretás**, más 0,2 s al soltar para no cortar la última palabra. Llegue lo que llegue del server, fuera del turno la pista se apaga.
- El audio y los textos pasan por el Studio y por xiaozhi sin guardarse. El Studio loguea sólo que se abrió y se cerró una charla, cuánto duró y cuántos paquetes pasaron: nunca textos, audio, el ticket ni tokens.
- Afuera van los mismos datos que con la placa ([arquitectura §9](arquitectura.md#9-qué-sale-a-internet-y-qué-se-guarda)): Groq u OpenAI reciben el audio de cada frase, Anthropic el texto de la charla y Microsoft el texto de cada respuesta.
- El log de xiaozhi (`tmp/server.log`) guarda lo que entendió, como con la placa. La transcripción de la página vive sólo en esa pestaña.

## Probar sin el server de voz

`studio/tools/dev_server.mjs` trae un `/api/voice/ticket` y un `/api/voice/ws` de mentira (`studio/tools/dev_voice.mjs`): saluda, cuenta las tramas de Opus que le mandaste y contesta con textos (`stt`, `llm` con una emoción distinta cada vez, `tts` con dos frases), sin audio. Sirve para mirar la interfaz, los estados y la carita:

```powershell
cd studio
$env:PORT = "5190"; node tools/dev_server.mjs     # el token sale en la consola
```

## Tests

| Qué | Dónde |
|---|---|
| Tickets (emisión, un solo uso, vencimiento, no son el token), Origin, 401/403/503 | `server/tests/test_studio_voice.py` |
| El puente contra un xiaozhi falso con el `AuthManager` y el `_handle_auth` reales: hello, reenvío de texto y audio, lo que se descarta, cierres de las dos puntas, una charla a la vez, límites, apagado | `server/tests/test_studio_voice.py` |
| El token del `OTAHandler` real (config de `server/config.example.yaml`) lo acepta `_handle_auth` | `server/tests/test_studio_voice.py` |
| Ni el ticket ni los tokens ni lo que dijiste quedan en los logs | `server/tests/test_studio_voice.py` |
| `studio/js/talk.js` de verdad, en Node con su WebSocket, contra el Studio de verdad | `server/tests/studio_voice_client.mjs` |
| Motor de la página con WebCodecs, Web Audio, getUserMedia y WebSocket de mentira: estados, tramas, la cola de la frase al soltar, cola de audio, errores, emociones = director del firmware, vista | `studio/test/talk.test.mjs` |
| Carreras con el server: el stt del turno anterior con el botón apretado, interrumpir escribiendo o apretando (lo viejo no suena, el `tts stop` del abort no cierra la pregunta nueva), el micrófono que se desenchufa | `studio/test/talk.test.mjs` |
| Apretar y soltar (puntero, barra espaciadora, Enter, `repeat`, perder la ventana, el clic de un lector de pantalla), la transcripción que suma sólo lo nuevo, la carita quieta | `studio/test/hablar.test.mjs` |
| Escribir y después hablar: el `handleAudioMessage` y el `ListenTextMessageHandler` reales de xiaozhi pierden la frase sin la trama de silencio y la reciben entera con ella; el puente la manda | `server/tests/test_studio_voice.py` |
| Lo raro del navegador (medio emoji, JSON muy anidado, un mensaje de más de 12 KB, una falla cualquiera) cierra con su código y no llena el log; el puente se rinde antes que la página | `server/tests/test_studio_voice.py` |
| `Permissions-Policy` (micrófono sólo para el propio Studio) igual en la API y en el servidor de desarrollo | `server/tests/test_studio_voice.py` |

## Probar con la placa

Hablar no necesita la placa, pero conviene revisar estas cosas cuando llegue (y con el server de voz de verdad, que en la PC no se probó):

- [ ] Con el VPS andando: Hablar contesta con la voz elegida en el Studio, la carita del navegador acompaña y el tiempo hasta la primera palabra se parece al del aparato.
- [ ] La placa y el navegador charlando a la vez: cada uno con su sesión en xiaozhi (otro `Device-Id`), sin cruzarse audio ni historial.
- [ ] Con `CLAWDIN_DEVICE_ID` puesto en la MAC de la placa, Hablar sigue andando (entra por la red interna, no por Caddy).
- [ ] "Poné un pomodoro" desde el navegador: Clawdin contesta y la placa no hace nada (el aparato virtual no tiene herramientas MCP). Decidir si eso está bien o si conviene un aviso.
- [ ] "Chau" cierra la charla del navegador con "Clawdin cerró la charla" (cierre 4000).
- [ ] El micrófono de una notebook con el parlante al lado: que el eco no dispare respuestas solas (el navegador pide cancelación de eco).
- [ ] Interrumpir a Clawdin desde el navegador corta el audio enseguida y la siguiente respuesta no trae restos de la anterior.
- [ ] Una charla de más de 10 minutos y otra de 2 minutos en silencio: se cortan con su mensaje y el server de voz no queda con la sesión colgada.
- [ ] El log del Studio en el VPS (`docker compose logs studio`): sin el ticket en la línea de `/api/voice/ws`.
- [ ] Con el Studio parado (`docker compose stop studio`), abrir Hablar y mirar `docker compose logs caddy`: si el error del proxy trae el ticket en la URL, decidir si alcanza con que venza a los 30 s o si hay que filtrarlo en el log de Caddy.
- [ ] Micrófono real en Chrome y en Edge, y escuchar una respuesta con el audio de xiaozhi (en la PC sólo se probó con un oscilador y el servidor de desarrollo, que no manda audio).
- [ ] Escribirle algo y, apenas contesta, decir una frase corta ("¿y mañana?"): tiene que entenderla entera. En el log de xiaozhi no tiene que aparecer `Opus解码失败` por la trama de silencio del puente.
- [ ] Escribir mientras Clawdin habla: se corta enseguida y la respuesta nueva no trae restos de la anterior.
- [ ] Soltar justo al terminar la última palabra: que no se corte (el micrófono sigue 0,2 s).
