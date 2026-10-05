# Relay de Claude Code por MQTT

Clawdin en el bolsillo, por WiFi: cuando Claude Code te pide un permiso y no estás en la compu, el pedido le llega a Clawdin a través de un broker MQTT de terceros; lo aprobás girando el dedo por el anillo (o lo rechazás deslizando hacia abajo) y la decisión vuelve a la compu. Además te avisa cuando Claude Code te necesita y cuando terminó.

Decisiones del diseño (las tomaste vos):

- Clawdin puede aprobar cualquier permiso que le llegue **menos los comandos destructivos**: esos se deciden en la compu (ni siquiera se le mandan).
- Espera **30 s**; si no decidiste, vuelve a la compu y Claude Code te pregunta como siempre.
- Broker de terceros con **TLS** y mensajes **firmados con HMAC-SHA256**.
- En el bolsillo, **"enterarme siempre"**: WiFi y MQTT siempre conectados (la batería se mide después).
- Si Clawdin está conectado por **BLE con Claude Desktop**, los permisos van por ahí y el relay no los duplica.

```
 Claude Code (tu PC)                      broker MQTT (EMQX / HiveMQ)                 Clawdin (WiFi)
 ────────────────────                     ───────────────────────────                 ─────────────
 PermissionRequest ─▶ clawdin_relay.py
   destructivo / estás en la compu / no entra en 1 KB ─▶ no decide (cuadro de permiso de siempre)
   ─TLS─▶ lee clawdin/<id>/presence (retenido) ◀───────────────────────────────── presence {online, ble}
          offline o ble:true ─▶ no decide                                          (y su última voluntad: offline)
   ─TLS─▶ publica clawdin/<id>/req {tool, hint} ─────────────────────────────────▶ RelayCore: firma, hora, nonce
                                                                                    ─▶ director: 'esperando', ícono,
                                                                                       anillo / deslizar / BOOT / 30 s
          espera hasta 33 s ◀──────────────── clawdin/<id>/dec {ref, outcome} ◀──── clawdin_relay_on_approval_decision
   approved ─▶ {"behavior":"allow"}   denied ─▶ {"behavior":"deny"}
   no_decision / needs_pc / tiempo ─▶ no decide (y si fue tiempo, evt cancel para cerrarlo en Clawdin)

 Notification ─▶ clawdin_relay.py notification ─▶ clawdin/<id>/evt {kind: needs} ─▶ 'esperando', "Te esperan en la compu"
 Stop         ─▶ clawdin_relay.py stop         ─▶ clawdin/<id>/evt {kind: done}  ─▶ 'tarea_lista'
```

| Pieza | Dónde |
|---|---|
| Hook de Claude Code (Python 3.12, sólo biblioteca estándar) | `tools/relay/clawdin_relay.py` |
| Cliente MQTT 3.1.1 mínimo sobre TLS | `tools/relay/mqtt_min.py` |
| Protocolo (firma, verificación, ventana, nonces) | `tools/relay/relay_protocol.py` y `firmware/clawdin/relay/relay_protocol.cc` |
| Detector de comandos destructivos | `firmware/clawdin/director/destructive_command.cc` y su port `tools/relay/destructive_command.py` |
| Instalador en la PC | `tools/relay/install_relay.py`, `tools/relay/relay.example.json` |
| Broker y Clawdin de mentira (tests y `--self-test`) | `tools/relay/fake_broker.py`, `tools/relay/fake_device.py` |
| Núcleo del aparato (C++17 portable) | `firmware/clawdin/relay/relay_core.cc`, `relay_codec.cc`, `relay_config.cc`, `relay_buddy_adapter.cc` |
| Glue de ESP-IDF (esp-mqtt, PSA, NVS, consola, NTP) | `firmware/clawdin/relay/relay_esp.cc` |

## Instalación paso a paso (Windows)

Todo con el Python del sistema (`C:\Program Files\Python312\python.exe`); no hace falta instalar nada. En macOS y Linux es igual, con `python3` y rutas con `/`.

### 1. El broker

Recomendado: **EMQX Cloud Serverless** (plan gratis: 1 millón de minutos de sesión y 1 GB de tráfico por mes; Clawdin conectado todo el mes son unos 45.000 minutos). Tiene TLS en el 8883 y permisos por usuario y tópico. Alternativa: **HiveMQ Cloud Serverless** (gratis hasta 100 sesiones y 10 GB por mes).

EMQX Cloud Serverless (los nombres de los menús pueden cambiar; a verificar en la consola):

1. Creá la cuenta en https://www.emqx.com/en/cloud y un deployment **Serverless** (la región más cercana: por ejemplo, la de Estados Unidos o Brasil si aparece).
2. En *Overview* anotá la dirección (`xxxxxxxx.ala.us-east-1.emqxsl.com` o parecida) y el puerto **8883 (MQTT over TLS/SSL)**.
3. *Access Control → Authentication*: creá dos usuarios, cada uno con una clave larga distinta (por ejemplo, de un gestor de contraseñas):
   - `clawdin-pc` (lo usan los hooks de la PC),
   - `clawdin-aparato` (lo usa Clawdin).
4. *Access Control → Authorization*: reglas por usuario (`<id>` es el `device_id` que te da el instalador en el paso 2, por ejemplo `clawdin-a1b2c3`):

   | Usuario | Tópico | Acción | Permiso |
   |---|---|---|---|
   | `clawdin-pc` | `clawdin/<id>/req` | publicar | permitir |
   | `clawdin-pc` | `clawdin/<id>/evt` | publicar | permitir |
   | `clawdin-pc` | `clawdin/<id>/dec` | suscribirse | permitir |
   | `clawdin-pc` | `clawdin/<id>/presence` | suscribirse | permitir |
   | `clawdin-aparato` | `clawdin/<id>/req` | suscribirse | permitir |
   | `clawdin-aparato` | `clawdin/<id>/evt` | suscribirse | permitir |
   | `clawdin-aparato` | `clawdin/<id>/dec` | publicar | permitir |
   | `clawdin-aparato` | `clawdin/<id>/presence` | publicar (retenido) | permitir |
   | los dos | `#` | todo | denegar (si la consola deja agregarla al final) |

HiveMQ Cloud Serverless: cuenta en https://console.hivemq.cloud, *Create Serverless Cluster*, anotá la URL (`xxxx.s1.eu.hivemq.cloud`, puerto 8883) y en *Access Management* creá las mismas dos credenciales. Si tu plan permite permisos por tópico, usá la tabla de arriba; si sólo deja "publicar y suscribirse" para todo, igual es seguro (la firma HMAC es la que protege las decisiones: ver Seguridad), pero cualquiera de las dos claves deja leer los pedidos.

### 2. La PC

```
cd D:\clawdin
"C:\Program Files\Python312\python.exe" tools\relay\install_relay.py
```

Crea `%USERPROFILE%\.clawdin\relay.json` con una **clave HMAC nueva** (32 bytes al azar) y un **id de aparato** nuevo, legible sólo por tu usuario (`icacls` sin herencia), e imprime el bloque de hooks. Si el archivo ya existe no lo toca: lo revisa y te dice qué falta.

Abrí `relay.json` y completá `broker.host`, `broker.username` (`clawdin-pc`) y `broker.password`. Los demás campos:

| Campo | Por defecto | Qué es |
|---|---|---|
| `broker.port`, `broker.tls` | 8883, `true` | Sin TLS sólo se acepta un broker en `127.0.0.1` (pruebas). |
| `broker.ca_file` | vacío | Una CA propia, si tu broker no usa una pública. |
| `device_id` | `clawdin-xxxxxx` | El mismo que va en el aparato; arma los tópicos. |
| `hmac_key` | 64 hex al azar | La clave compartida con el aparato. |
| `wait_s` | 33 | Cuánto espera la decisión (los 30 s del aparato y margen para la red). |
| `away_after_s` | 90 | Sólo le pregunta a Clawdin si no tocaste el mouse ni el teclado en ese tiempo (ver abajo). 0 = siempre. |

Probalo:

```
"C:\Program Files\Python312\python.exe" tools\relay\clawdin_relay.py --self-test
"C:\Program Files\Python312\python.exe" tools\relay\clawdin_relay.py --check
```

`--self-test` corre todo contra un broker y un Clawdin falsos en tu compu (no usa tu `relay.json` ni sale a Internet). `--check` se conecta a tu broker de verdad y te dice si Clawdin está conectado, por BLE o desconectado.

### 3. Clawdin

```
"C:\Program Files\Python312\python.exe" tools\relay\install_relay.py --device-line
```

Te pide la clave de `clawdin-aparato` (no se guarda en la PC) e imprime una línea `clawdin-relay-config <base64>`. Con Clawdin enchufado por USB: Clawdin Studio → **Consola** → *Conectar* → pegá la línea en **Mandar a la placa** → *Mandar*. Clawdin contesta `relay: configuración guardada (...)` y se reinicia. La línea tiene las claves: el campo es de tipo contraseña, la consola la muestra como `clawdin-relay-config (oculto)` (también el eco de la placa) y no la guarda; no la pegues en chats.

En la consola también están `clawdin-relay-estado` (broker, aparato, hora, MQTT, BLE, mensajes rechazados; nunca las claves) y `clawdin-relay-borrar`.

¿Por qué por la consola serie? Es lo más simple y seguro que hay: hace falta tener la placa en la mano y el USB; nada viaja por Internet ni pasa por el servidor de voz. Se guarda en NVS (espacio `clawdin_relay`), así que sobrevive a los OTA; una instalación completa por USB la borra (como el WiFi).

### 4. Claude Code

Agregá a `%USERPROFILE%\.claude\settings.json` el bloque que imprimió el instalador (si ya tenés `"hooks"`, sumá estas tres entradas a las tuyas). El instalador **no** toca tu configuración. Queda así (con tus rutas):

```json
{
  "hooks": {
    "PermissionRequest": [
      {"matcher": "*", "hooks": [{"type": "command", "command": "C:\\Program Files\\Python312\\python.exe",
        "args": ["D:\\clawdin\\tools\\relay\\clawdin_relay.py", "permission"], "timeout": 60}]}
    ],
    "Notification": [
      {"matcher": "*", "hooks": [{"type": "command", "command": "C:\\Program Files\\Python312\\python.exe",
        "args": ["D:\\clawdin\\tools\\relay\\clawdin_relay.py", "notification"], "timeout": 20, "async": true}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "C:\\Program Files\\Python312\\python.exe",
        "args": ["D:\\clawdin\\tools\\relay\\clawdin_relay.py", "stop"], "timeout": 20, "async": true}]}
    ]
  }
}
```

- Va en forma "exec" (`command` + `args`): sin shell en el medio, así las rutas con espacios no se rompen ni en Git Bash ni en PowerShell.
- `timeout` está en segundos (el de fábrica de Claude Code es 600). El permiso **sí** espera (sin `async`): la documentación de Claude Code dice que el cuadro de permiso espera la decisión del hook. Los avisos van en segundo plano (`async`) y no frenan a Claude Code.
- Si tu versión de Claude Code no acepta `args`, la forma con shell es `"command": "\"C:\\Program Files\\Python312\\python.exe\" D:\\clawdin\\tools\\relay\\clawdin_relay.py permission"`.

### Formato de los hooks de Claude Code que usa

Según la documentación actual de hooks (https://code.claude.com/docs/en/hooks):

- **PermissionRequest** corre *antes* de mostrar el cuadro de permiso y el cuadro espera. Entra por stdin `{"hook_event_name": "PermissionRequest", "tool_name", "tool_input", "tool_use_id", "session_id", "cwd", "permission_mode", ...}`. Para decidir, sale por stdout `{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow" | "deny", "message": "..."}}}`. Salir con 0 sin escribir nada = no decide (el flujo de siempre). El código 2 se ignora en este evento.
- **Notification**: `notification_type` (`permission_prompt`, `idle_prompt`, `elicitation_dialog`, `agent_needs_input`, `auth_success`...), `message`, `title`. No decide nada.
- **Stop**: `stop_reason`, `last_assistant_message`... No se usa para bloquear.
- Los hooks que coinciden corren en paralelo; los de tipo `command` tienen 600 s por defecto.

¿Por qué PermissionRequest y no PreToolUse? PreToolUse corre en **cada** llamada a una herramienta, también las que ya están permitidas: Clawdin terminaría preguntándote por cosas que Claude Code no te iba a preguntar. PermissionRequest corre justo cuando Claude Code te iba a preguntar.

### ¿Y si estoy en la compu? (`away_after_s`)

Como el cuadro de permiso espera al hook, si el relay le preguntara siempre a Clawdin, en la compu verías cada cuadro hasta 30 s tarde (o tendrías que aprobar en Clawdin). Por eso, por defecto, sólo le pregunta a Clawdin si no tocaste el mouse ni el teclado en los últimos 90 s: en Windows con `GetLastInputInfo`, en macOS con `ioreg` (HIDIdleTime). En Linux no hay una forma estándar y le pregunta siempre. Con `"away_after_s": 0` le pregunta siempre. Los avisos (te necesita, terminó) van siempre.

## Esquema de los mensajes (versión 1)

JSON plano (sin objetos ni listas adentro), UTF-8, **1024 bytes como mucho**, QoS 1. Tópicos por aparato:

| Tópico | Quién publica | Retenido | Qué |
|---|---|---|---|
| `clawdin/<id>/req` | PC | no | Pedido de permiso |
| `clawdin/<id>/dec` | Clawdin | no | La decisión |
| `clawdin/<id>/evt` | PC | no | Avisos: `needs`, `done`, `cancel` |
| `clawdin/<id>/presence` | Clawdin | **sí** | `online`, `ble`; también es su última voluntad (LWT, `online: false`) |

Campos comunes: `v` (1), `type` (`req` \| `dec` \| `evt` \| `presence`, igual al final del tópico), `id` y `nonce` (16 a 32 hex en minúscula, al azar), `ts` (segundos Unix, UTC) y `sig` (64 hex).

| Tipo | Campos propios |
|---|---|
| `req` | `tool` (1 a 64 bytes), `hint` (0 a 400 bytes: el comando, el archivo o la URL que verías en el cuadro) |
| `dec` | `ref` (el `id` del pedido), `outcome` (`approved` \| `denied` \| `no_decision` \| `needs_pc`) |
| `evt` | `kind` (`needs` \| `done` \| `cancel`); `ref` sólo y siempre en `cancel` |
| `presence` | `online`, `ble` (booleanos) |

Ejemplo de pedido:

```json
{"v":1,"type":"req","id":"9f1c2a7b3d4e5f60","ts":1760000000,"nonce":"0a1b2c3d4e5f6071","tool":"Bash","hint":"npm test","sig":"<64 hex>"}
```

**Firma.** `sig = HMAC-SHA256(clave, bytes canónicos)`, en hex minúscula. Los bytes canónicos no dependen de cómo se escribió el JSON (espacios, orden, escapes `\u`):

```
"clawdin-relay/1\n" + tópico + "\n"
+ por cada campo menos sig, en orden de nombre:  nombre "=" valor "\n"
    texto:    "s" + largo en bytes UTF-8 + ":" + los bytes
    entero:   "i" + decimal
    booleano: "b1" o "b0"
```

El tópico va firmado: un mensaje no se puede pasar de un tópico a otro (por ejemplo, devolver un pedido de la PC como si fuera una decisión) ni de un aparato a otro.

**Al recibir** se revisa en este orden; el primer problema descarta el mensaje con ese código (el mismo en Python y en C++):

| Código | Qué |
|---|---|
| `too_big` | Más de 1024 bytes |
| `json` | No es un objeto JSON plano válido: UTF-8 inválido, claves repetidas, decimales o exponentes, `NaN`, objetos o listas adentro, surrogates sueltos, basura al final |
| `version` | `v` no es el entero 1 |
| `field` | Faltan campos, sobran, o tienen el tipo o el largo equivocado (`null` incluido; enteros entre 0 y 2^53−1) |
| `topic` | El tipo no coincide con el tópico, o el tópico es de otro aparato |
| `sig` | La firma no coincide (comparación en tiempo constante) |
| `clock` | El que recibe no tiene hora todavía (sólo el aparato, hasta el primer NTP) |
| `old` | `ts` a más de **60 s** de la hora del que recibe (no aplica a `presence`, que es un estado retenido) |
| `replay` | Ese `nonce` ya se vio en los últimos 120 s, o la caché (64) está llena de nonces vivos: falla cerrado |

`firmware/clawdin/tests/relay_vectors.json` (60 casos, generado por `tools/relay/tests/relay_vectors_gen.py`) fija todo esto: lo verifican en orden, con un solo verificador, el C++ del aparato (fw-host) y el Python de la PC (relay), y los dos tienen que dar el mismo código y los mismos bytes canónicos.

## Seguridad

- **Lo que protege la firma.** Quien tenga acceso al broker (el operador del broker, alguien que robe una de las dos claves de MQTT o un usuario de otra cuenta si el broker se equivoca) **no puede aprobar nada**: la PC sólo devuelve `allow` con una decisión `approved` firmada con la clave HMAC, con `ts` a ±60 s, un nonce que no vio y el `ref` del pedido que acaba de publicar (16 hex al azar). Tampoco puede repetir una decisión vieja ni reenviar un pedido de la PC como decisión.
- **Lo que no protege.** El broker ve los pedidos (herramienta y comando) y los avisos: TLS los cifra en el camino, pero no al broker. No pongas secretos en los comandos que le pedís a Claude Code. Alguien con acceso al broker sí puede *molestar*: tirar la conexión, borrar la presencia o publicar basura; todo eso termina en "no decide" y en el cuadro de permiso de siempre.
- **Destructivos.** El hook revisa la herramienta, el texto y toda la entrada (`tool_input`) con el mismo detector que el firmware (`destructive_vectors.json` los mantiene iguales). Un destructivo no se publica: Claude Code te pregunta en la compu. Si igual llegara uno a Clawdin, el director no lo aprueba (`needs_pc`), y la PC vuelve a revisarlo antes de devolver `allow`.
- **Nunca aprueba por error.** Cualquier error (configuración, red, broker caído, TLS, firma, hora, JSON, tiempo) termina en "no decide". El hook sale siempre con 0 y sólo escribe en stdout el JSON de la decisión.
- **Las claves.** En la PC, `relay.json` es legible sólo por tu usuario. En Clawdin, la configuración queda en NVS **sin cifrar**: quien tenga la placa y un cable puede leerla. Si perdés la placa: borrá los dos usuarios del broker, borrá `relay.json` y volvé a correr el instalador (clave e id nuevos). Para rotar la clave HMAC, lo mismo: `relay.json` nuevo y la línea nueva en el aparato.
- **Usuarios separados** en el broker, con permisos por tópico: la clave de la PC no sirve para publicar decisiones ni la del aparato para publicar pedidos.
- **El aparato** sólo se conecta con TLS verificando el certificado del broker contra el bundle de certificados de ESP-IDF.
- **Logs.** `~/.clawdin/relay.log` (rota a los 256 KB) dice qué pasó con cada permiso, sin el comando ni las claves. El aparato tampoco escribe los comandos en el log.

## Qué pasa si algo falla

| Situación | Qué pasa |
|---|---|
| No existe `relay.json` o le falta algo | No decide; el log dice qué falta |
| Sin Internet, broker caído, usuario o clave mal, certificado inválido | No decide (el cuadro aparece después del intento: hasta 8 s de conexión) |
| Clawdin apagado o sin WiFi | Su última voluntad dejó `online: false`: no decide enseguida |
| Clawdin conectado por BLE con Claude Desktop | No decide; los permisos van por Claude Desktop |
| Estás usando la compu | No decide: el cuadro aparece enseguida |
| Comando destructivo, o que no entra en 1 KB | No decide, ni se publica |
| No decidiste en Clawdin en 30 s | Clawdin manda `no_decision` y la PC vuelve al cuadro; si ni eso llegó, a los 33 s la PC manda `cancel` y vuelve al cuadro |
| Intentaste aprobar un destructivo en Clawdin | `needs_pc`: vuelve al cuadro enseguida |
| Llegan dos pedidos juntos (dos sesiones) | Clawdin muestra el último; el anterior recibe `no_decision` |
| Clawdin pasa a BLE o se desconecta mientras esperás | La PC lo ve en la presencia y vuelve al cuadro |
| Firma inválida, mensaje viejo o repetido | Se descarta y se sigue esperando (o se vence el tiempo) |
| Clawdin sin hora (NTP bloqueado) | No se conecta al broker hasta tener hora: queda "offline" y la PC no le pregunta |
| Clawdin se reinicia con un permiso abierto | La PC espera hasta 33 s y vuelve al cuadro |

## En el firmware

`clawdin::relay::Start(display)` arranca todo desde la placa. El núcleo (`RelayCore`) no sabe de ESP-IDF; el glue (`relay_esp.cc`):

1. Registra los comandos de la consola (`clawdin-relay-config`, `clawdin-relay-estado`, `clawdin-relay-borrar`) en una consola REPL de ESP-IDF sobre el USB (USB-Serial-JTAG si es la consola, o la UART). Sin historial: la línea de configuración tiene claves.
2. Si hay configuración en NVS, espera el WiFi y pide la hora UTC por NTP (`pool.ntp.org`, `time.google.com`, `time.cloudflare.com`; cada 6 horas). xiaozhi pone el reloj del sistema en **hora local** (la del OTA con `timezone_offset`) y el director cuenta con eso, así que el relay guarda su propio desfase contra `esp_timer` y no toca el reloj del sistema.
3. Se conecta con esp-mqtt por `mqtts` (TLS, `esp_crt_bundle_attach`), keepalive de 30 s, reconexión cada 10 s, con su última voluntad (`presence` firmada, `online: false`, retenida) y publica `presence` `online: true` al conectarse. HMAC con PSA crypto (`psa_mac_compute`, `PSA_ALG_HMAC(PSA_ALG_SHA_256)`), al azar con `esp_fill_random`.
4. Un pedido válido pasa por el **mismo camino de permisos que la capa BLE**: `RelayBuddyAdapter` arma un `BuddyHeartbeat` con el prompt `r-<id>` y llama a `ClawdinFaceDisplay::OnBuddyHeartbeat`. El director hace lo de siempre: `esperando` con el ícono de la herramienta, guarda de 600 ms, anillo para aprobar, deslizar o BOOT para rechazar, 30 s, destructivos a la compu, y la decisión sale por el callback de la placa.
5. Las decisiones se publican con `esp_mqtt_client_enqueue` (nunca bloquea la tarea de la cara) desde la tarea del relay.

**Puntos de enganche** (lo único que se tocó fuera de `firmware/clawdin/relay/`):

1. `boards/clawdin-amoled-1.75/clawdin_amoled_1_75.cc` llama a `clawdin::relay::Start(display_)` al final del constructor.
2. El callback de aprobación de la misma placa le ofrece cada decisión primero a `clawdin_relay_on_approval_decision(prompt_id, outcome)`; si devuelve `true` (prompt `r-...`), no sigue a `clawdin_on_approval_decision` (la capa BLE).
3. Para la capa BLE: que defina `extern "C" bool clawdin_buddy_ble_connected(void)` (en el relay es débil y devuelve `false`). Mientras devuelva `true`, el relay publica `presence {ble: true}`, cierra un permiso del relay que estuviera abierto e ignora pedidos y avisos (no pisa los heartbeats de Claude Desktop).

`cmake/clawdin.cmake` compila las fuentes de `relay/`; `tools/install_into_xiaozhi.py` copia la carpeta. esp-mqtt entra al build de xiaozhi por `esp-ml307` (el MQTT propio de xiaozhi); si algún día no está, el firmware compila igual (`__has_include`) y el relay lo dice en el log en vez de conectarse.

## Tests

| Qué | Dónde | Suite |
|---|---|---|
| Hook entero contra un broker MQTT falso (asyncio) y un Clawdin de mentira: aprobar, rechazar, `no_decision`, `needs_pc`, tiempo y `cancel`, destructivos (también escondidos en otro campo), demasiado largo, estás en la compu, BLE, offline por la última voluntad, offline mientras espera, decisiones falsificadas, viejas, de otro pedido, repetidas o basura, presencia con otra clave, broker caído, avisos, la línea de comandos tal como la corre Claude Code (stdout sólo con la decisión, log sin comandos ni claves) | `tools/relay/tests/test_hook.py` | relay |
| Cliente MQTT: QoS 1, retenidos, usuario y clave, permisos por tópico, última voluntad, keepalive, paquetes cortados, sin TLS sólo a 127.0.0.1, TLS con verificación | `tools/relay/tests/test_mqtt_min.py` | relay |
| Protocolo y vectores compartidos, detector destructivo contra los mismos vectores que el C++ | `tools/relay/tests/test_protocol.py`, `test_vectors.py` | relay |
| Instalador: `relay.json` con permisos restringidos, no pisa, no imprime la clave, bloque de hooks, no toca `~/.claude`, línea del aparato | `tools/relay/tests/test_install.py` | relay |
| `--self-test` | `tools/relay/relay_selftest.py` | relay |
| Códec, protocolo con los vectores, caché de nonces, `RelayCore`, y el adaptador con el `GestureDirector` real (anillo → `approved` firmado, 30 s → `no_decision`, destructivo → `needs_pc`, avisos) | `firmware/clawdin/tests/test_relay.cc`, `test_destructive_vectors.cc` | fw-host |
| El glue compila contra stubs de esp-mqtt, PSA, esp_console, NVS y esp_netif (consola por UART y por USB-Serial-JTAG, y sin esp-mqtt) | `firmware/clawdin/tests/relay_esp_stubs.py` | fw-esp |
| La consola del Studio manda la línea y la oculta | `studio/test/relay-console.test.mjs` | studio |

## Probar con la placa

- [ ] La primera compilación real con ESP-IDF 6.1: que `mqtt_client.h` esté (si en el log aparece "Este firmware se compiló sin esp-mqtt", hay que sumar `espressif/mqtt` o `mqtt` a los requisitos de `main`), las firmas de `esp_mqtt_client_config_t`, `esp_console_new_repl_*` y PSA (`psa_mac_compute`).
- [ ] La consola: que la REPL ande por el USB-C de la placa (USB-Serial-JTAG como consola secundaria de xiaozhi), que el Studio pueda mandar la línea (`\r\n`) y que la configuración se guarde y sobreviva a un reinicio y a un OTA. Que el eco de la placa no muestre la clave (el Studio la oculta igual) y que la REPL no se lleve los logs.
- [ ] `clawdin-relay-estado` muestra hora UTC, MQTT conectado y sin claves.
- [ ] NTP desde tu red (puerto UDP 123); la hora UTC del relay contra la del celular, y que el reloj de la cara siga en hora local.
- [ ] TLS contra EMQX o HiveMQ con el bundle de certificados de ESP-IDF; memoria libre con dos conexiones TLS a la vez (la del servidor de voz y la del broker).
- [ ] `--check` desde la PC ve a Clawdin "conectado"; al desenchufarlo pasa a "desconectado" en menos de un minuto (keepalive 30 s × 1,5).
- [ ] Un permiso real de Claude Code (Bash `npm test`) con la PC sin tocar: Clawdin muestra `esperando` con el ícono de consola y "Bash: npm test"; girar el anillo aprueba y el comando corre. Deslizar hacia abajo rechaza. No hacer nada: a los 30 s el cuadro aparece en la PC.
- [ ] Un `rm -rf` no llega a Clawdin; el cuadro aparece enseguida y el aviso "te necesita" sí llega.
- [ ] Con la PC en uso (mouse en movimiento) el cuadro aparece enseguida y Clawdin no se entera del permiso (sí del aviso).
- [ ] En el bolsillo (pantalla apagada): llegan los permisos y los avisos; al sacarlo se ven. Medir cuánto dura la batería con WiFi y MQTT siempre conectados.
- [ ] Cortar el WiFi con un permiso abierto y volverlo: la decisión encolada sale al reconectar (o la PC vuelve al cuadro a los 33 s).
- [ ] Con la capa BLE (cuando exista y defina `clawdin_buddy_ble_connected`): la presencia pasa a `ble: true` y la PC deja de mandar pedidos.
- [ ] El permiso del relay convive con la voz: un pedido mientras Clawdin habla.
