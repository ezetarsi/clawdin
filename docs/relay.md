# Relay de Claude Code por MQTT

Clawdin lejos de la compu, por WiFi: cuando Claude Code te pide un permiso y no estás en la compu, el pedido le llega a Clawdin a través de un broker MQTT de terceros; lo aprobás girando el dedo por el anillo (o lo rechazás deslizando hacia abajo) y la decisión vuelve a la compu. Además te avisa cuando Claude Code te necesita y cada vez que termina de responder.

Decisiones del diseño (las tomaste vos):

- Clawdin puede aprobar cualquier permiso que le llegue **menos los comandos destructivos**: esos se deciden en la compu (ni siquiera se le mandan).
- Espera **30 s**; si no decidiste, vuelve a la compu y Claude Code te pregunta como siempre.
- Broker de terceros con **TLS** y mensajes **firmados con HMAC-SHA256**.
- En el bolsillo, **"enterarme siempre"**: WiFi y MQTT siempre conectados (la batería se mide después).
- Si Clawdin está conectado por **BLE con Claude Desktop**, los permisos van por ahí y el relay no los duplica.

Y una regla que sale de la primera: **por el relay, Clawdin aprueba, como mucho, lo que muestra entero**. La pantalla escribe el pedido en una sola línea ("Bash: npm test", hasta 35 caracteres); lo que no entra, o no se puede ver (una pregunta, un plan, el contenido de un archivo sensible), se decide en la compu. Ver [Qué le llega a Clawdin](#qué-le-llega-a-clawdin). Por BLE con Claude Desktop la regla es la misma (`PromptFitsBanner`; ver [aviso-y-cortados.md](aviso-y-cortados.md#2-comandos-cortados-la-misma-regla-por-ble-y-por-el-relay)).

**En el bolsillo te enterás de un permiso.** Si un pedido del relay encuentra la pantalla apagada (bolsillo o brillo en 0), Clawdin la prende con el pedido y hace un "pip" corto (el `popup.ogg` de xiaozhi, al volumen del aparato): de noche (23 a 8) o en medio de una charla, sólo la pantalla. Después de decidir, de los 30 s o de que lo resuelvas en la compu, la pantalla vuelve a como estaba. Los avisos de una sola vía ("te necesita", "terminó") no prenden la pantalla ni suenan: "te necesita" lo ves al sacarlo si no pasaron 45 s. Detalle y razones en [aviso-y-cortados.md](aviso-y-cortados.md#1-aviso-en-el-bolsillo).

```
 Claude Code (tu PC)                      broker MQTT (EMQX / HiveMQ)                 Clawdin (WiFi)
 ────────────────────                     ───────────────────────────                 ─────────────
 PermissionRequest ─▶ clawdin_relay.py
   CLAWDIN_RELAY=off / claude -p o Agent SDK ─▶ no hace nada
   destructivo / no se ve entero / estás en la compu ─▶ no decide (cuadro de permiso de siempre)
   ─TLS─▶ lee clawdin/<id>/presence (retenido) ◀───────────────────────────────── presence {online, ble}
          offline o ble:true ─▶ no decide                                          (y su última voluntad: offline)
   ─TLS─▶ publica clawdin/<id>/req {tool, hint} ─────────────────────────────────▶ RelayCore: firma, hora, nonce
                                                                                    ─▶ director: 'esperando', ícono,
                                                                                       anillo / deslizar / BOOT / 30 s
          espera hasta 33 s ◀──────────────── clawdin/<id>/dec {ref, outcome} ◀──── clawdin_relay_on_approval_decision
   approved ─▶ {"behavior":"allow"}   denied ─▶ {"behavior":"deny"}
   no_decision / needs_pc / tiempo ─▶ no decide (y si fue tiempo, evt cancel para cerrarlo en Clawdin)

 Notification ─▶ clawdin_relay.py notification ─▶ clawdin/<id>/evt {kind: needs} ─▶ 'esperando', "Te esperan en la compu"
 Stop (cada vez que termina de responder) ─▶ clawdin_relay.py stop ─▶ evt {kind: done} ─▶ 'tarea_lista'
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
| `wait_s` | 33 | Cuánto espera la decisión (los 30 s del aparato y margen para la red). Hasta 40: más no cambia nada mientras el aparato espere 30 s. |
| `away_after_s` | 90 | Sólo le pregunta a Clawdin si no tocaste el mouse ni el teclado en ese tiempo (ver abajo). 0 = siempre. |
| `connect_timeout_s`, `presence_wait_s` | 8, 2 | Plazos para conectarse al broker y leer la presencia (hasta 15 y 5). |

Pase lo que pase, el hook de permiso entra en 50 s (conectarse, la presencia y la espera, que se recorta si conectarse tardó), así siempre le avisa a Clawdin que cierre el pedido antes del timeout de 60 s de Claude Code; y a los 57 s el proceso se corta solo, sin decidir.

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

Te pide la clave de `clawdin-aparato` (no se guarda en la PC) e imprime una línea `clawdin-relay-config <base64>`. Con Clawdin enchufado por USB: Clawdin Studio → **Consola** → *Conectar* → pegá la línea en **Mandar a la placa** → *Mandar*. Clawdin contesta `relay: configuración guardada (...)` y se reinicia. La línea tiene las claves: el campo se tapa como una contraseña (sin ser de tipo contraseña, para que Chrome no ofrezca ahí el token del Studio ni proponga pisarlo con la línea), la consola la muestra como `clawdin-relay-config (oculto)` y no la guarda; no la pegues en chats. La placa no devuelve eco, y si algo la repitiera, la consola igual la tapa aunque llegue en pedazos: se acuerda (sólo en memoria) de lo que mandó y tapa cualquier pedazo de 8 caracteres o más, cualquier tira larga que parezca base64 y, en lo que mandás a mano, cualquier tira de 32 o más caracteres hexadecimales (por si pegás otra clave por error).

La consola de la placa es **USB-Serial-JTAG como consola primaria** (`CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y` en el `config.json` de las dos variantes): ESP-IDF sólo lee comandos por el USB-C si es la primaria (como secundaria, que es lo de fábrica en el S3, sólo escribe). Los logs siguen saliendo por el mismo USB-C. La lee una tarea propia del relay (`clawdin_console`), no la REPL de ESP-IDF: la REPL instala el driver con 256 bytes de recepción y tira lo que no entra (la línea mide unos 300), lee de a un byte con eco y, al arrancar, espera medio segundo una respuesta de la terminal. La CI (`tools/ci/build_in_idf.sh`) no deja salir un firmware sin esa opción ni con la consola de vuelta en la REPL.

En la consola también están `clawdin-relay-estado` (broker, aparato, hora, MQTT, BLE, mensajes rechazados; nunca las claves) y `clawdin-relay-borrar`.

¿Por qué por la consola serie? Es lo más simple y seguro que hay: hace falta tener la placa en la mano y el USB; nada viaja por Internet ni pasa por el servidor de voz. Se guarda en NVS (espacio `clawdin_relay`), así que sobrevive a los OTA; una instalación completa por USB la borra (como el WiFi): después volvé a mandar la línea.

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
        "args": ["D:\\clawdin\\tools\\relay\\clawdin_relay.py", "notification"], "async": true}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "C:\\Program Files\\Python312\\python.exe",
        "args": ["D:\\clawdin\\tools\\relay\\clawdin_relay.py", "stop"], "async": true}]}
    ]
  }
}
```

- Va en forma "exec" (`command` + `args`): sin shell en el medio, así las rutas con espacios no se rompen ni en Git Bash ni en PowerShell.
- `timeout` está en segundos (el de fábrica de Claude Code es 600). El permiso **sí** espera (sin `async`): la documentación de Claude Code dice que el cuadro de permiso espera la decisión del hook. Los avisos van en segundo plano (`async`) y no frenan a Claude Code; con `async` Claude Code no aplica ningún `timeout`, por eso no lleva: el hook se corta solo a los 30 s.
- Si tu versión de Claude Code no acepta `args`, la forma con shell (Git Bash, que es el shell de los hooks en Windows si está instalado) lleva las dos rutas entre comillas y con barras normales: `"command": "\"C:/Program Files/Python312/python.exe\" \"D:/clawdin/tools/relay/clawdin_relay.py\" permission"`. Con barras invertidas Git Bash se las come, el script no se encuentra y el relay no anda nunca sin avisar.
- Para apagar el relay en una sesión (por ejemplo, scripts con `claude -p`), corré Claude Code con la variable `CLAWDIN_RELAY=off`.

### Formato de los hooks de Claude Code que usa

Según la documentación actual de hooks (https://code.claude.com/docs/en/hooks):

- **PermissionRequest** corre *antes* de mostrar el cuadro de permiso y el cuadro espera. Entra por stdin `{"hook_event_name": "PermissionRequest", "tool_name", "tool_input", "session_id", "cwd", "permission_mode", "permission_suggestions", ...}` (sin `tool_use_id`; las MCP traen además `mcp_server`). Para decidir, sale por stdout `{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow" | "deny", "message": "..."}}}`. Salir con 0 sin escribir nada = no decide (el flujo de siempre). El código 2 se ignora en este evento.
- **Notification**: `notification_type` (`permission_prompt`, `idle_prompt`, `elicitation_dialog`, `agent_needs_input`, `auth_success`...), `message`, `title`. No decide nada.
- **Stop**: `stop_hook_active`, `last_assistant_message`, `background_tasks`, `session_crons`. Corre **cada vez que Claude termina de responder**, no sólo al terminar una tarea: Clawdin hace `tarea_lista` en cada turno. No se usa para bloquear.
- Los hooks que coinciden corren en paralelo; los de tipo `command` tienen 600 s por defecto (menos los `async`, que no tienen).

¿Por qué PermissionRequest y no PreToolUse? PreToolUse corre en **cada** llamada a una herramienta, también las que ya están permitidas: Clawdin terminaría preguntándote por cosas que Claude Code no te iba a preguntar. PermissionRequest corre cuando Claude Code te iba a preguntar **o cuando iba a rechazar solo una llamada que no puede preguntar**: con `claude -p` (fuera del modo `dontAsk`), en el Agent SDK y con agentes en segundo plano. Ahí el relay convertiría un rechazo automático en algo que Clawdin puede aprobar, y frenaría cada llamada hasta 33 s. Por eso:

- con `CLAWDIN_RELAY=off` en el entorno el relay no hace nada (ni permisos ni avisos);
- si `CLAUDE_CODE_ENTRYPOINT` es `sdk-cli`, `sdk-py` o `sdk-ts` (lo que pone Claude Code con `-p` y en el SDK), tampoco. La documentación no lista esos valores: verificalo con tu versión (`echo $CLAUDE_CODE_ENTRYPOINT` desde un hook). Claude Code en la terminal (`cli`), en Claude Desktop (`claude-desktop`) o en el editor sí usan el relay;
- los agentes en segundo plano de una sesión interactiva no se distinguen: si los usás mientras no estás, Clawdin te los va a preguntar.

### ¿Y si estoy en la compu? (`away_after_s`)

Como el cuadro de permiso espera al hook, si el relay le preguntara siempre a Clawdin, en la compu verías cada cuadro hasta 30 s tarde (o tendrías que aprobar en Clawdin). Por eso, por defecto, sólo le pregunta a Clawdin si no tocaste el mouse ni el teclado en los últimos 90 s: en Windows con `GetLastInputInfo`, en macOS con `ioreg` (HIDIdleTime). En Linux no hay una forma estándar y le pregunta siempre. Con `"away_after_s": 0` le pregunta siempre. Los avisos (te necesita, terminó) van siempre.

### Qué le llega a Clawdin

El director escribe el pedido en **una línea** entre los ojos y el ícono: `<herramienta>: <texto>`, hasta **35 caracteres** (los que entran con el corrimiento de 2 px contra el quemado de la pantalla; `kBannerMaxChars` en `firmware/clawdin/director/prompt_banner.h`, verificado contra el dibujo real en fw-host), sin caracteres de control (un salto de línea escondería otro comando), sólo con caracteres que la fuente dibuja tal cual (lo que saldría "?", los invisibles y los espacios raros no) y con la herramienta y el texto (los dos con algo visible). Lo que no entra se cortaría con "..", y lo que no se ve no se aprueba: es `PromptFitsBanner`, la misma regla que por BLE. El `<texto>` es:

| Herramienta | Texto |
|---|---|
| `Bash`, `PowerShell` | el comando (`command`) |
| `Read`, `Write`, `Edit`, `MultiEdit` | el archivo (`file_path`), relativo a la carpeta del proyecto si está adentro |
| `NotebookEdit` | el cuaderno (`notebook_path`), igual |
| `WebFetch` / `WebSearch` | la URL / la búsqueda |
| cualquier otra (MCP incluidas) | **todos** los valores de la entrada, sin escapar y en orden de clave; nunca sólo la `description`, que la escribe el modelo. Sin valores (una MCP sin argumentos) no hay texto, y va a la compu |

No se le mandan, y Claude Code te pregunta en la compu:

- los **comandos destructivos**: el detector se pasa por el texto, por la herramienta, por **cada texto de la entrada sin escapar** (también las claves y lo que está en listas u objetos adentro: un `rm -r` después de un salto de línea en el campo `script` de una MCP) y, de yapa, por la entrada entera como JSON;
- `AskUserQuestion` y `ExitPlanMode`: un "allow" no contesta la pregunta, y aprobar un plan sale del modo plan;
- un `Bash` con `dangerouslyDisableSandbox`;
- editar archivos sensibles: `~/.claude/` (ahí están los hooks y los permisos), `~/.clawdin/`, `.git/hooks/`, `.git/config`, `~/.ssh/`, los `rc` y `profile` del shell y de PowerShell, y el propio relay;
- lo que no entra en la línea, lo que tiene un `NUL` u otro carácter de control, o lo que no entra en un mensaje de 1 KB.

El aparato lo vuelve a revisar: si un pedido no entra en la línea (`PromptFitsBanner`), el adaptador lo marca para la compu (`pc_destructive`; el director lo vuelve a mirar en `PromptNeedsPc`) y el anillo contesta `needs_pc` ("En la compu: ..."); un texto con `\u0000` recibe `needs_pc` sin mostrarse. Y la PC, antes de devolver `allow`, revisa otra vez que no sea destructivo y que entre.

El contenido de un `Write` o un `Edit` no se ve en Clawdin (sólo el archivo): aprobar una edición desde el bolsillo es confiar en lo que Claude va a escribir, como con "aceptar ediciones" en la compu.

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
- **La presencia no tiene fecha de vencimiento** (es un estado retenido, puede tener horas). Quien controle el broker puede volver a publicar una presencia vieja firmada por Clawdin, por ejemplo "conectado, sin BLE" mientras está con Claude Desktop o apagado. Si está con BLE, el aparato contesta cada pedido con `needs_pc` firmado sin mostrarlo, y la PC vuelve al cuadro enseguida; si está apagado, la PC espera hasta 33 s. En los dos casos el broker llega a ver ese pedido, y nunca termina en `allow`.
- **Lo que se ve es lo que se aprueba.** Ver [Qué le llega a Clawdin](#qué-le-llega-a-clawdin): destructivos, preguntas, planes, archivos sensibles y todo lo que no entra en la línea de la pantalla se deciden en la compu. Si igual llegara uno a Clawdin, el director no lo aprueba (`needs_pc`), y la PC lo vuelve a revisar antes de devolver `allow`.
- **Nunca aprueba por error.** Cualquier error (configuración, red, broker caído, TLS, firma, hora, JSON, tiempo) termina en "no decide". El hook sale siempre con 0 y sólo escribe en stdout el JSON de la decisión.
- **Las claves.** En la PC, `relay.json` es legible sólo por tu usuario (si el instalador no puede restringir los permisos, no escribe la clave). En Clawdin, la configuración queda en NVS **sin cifrar**: quien tenga la placa, un cable y esptool puede sacar la clave HMAC y la del aparato en el broker, y con eso firmar `approved` para cualquier pedido que lea. El ESP32-S3 puede cifrar el NVS con el periférico HMAC y una clave en eFuse (`CONFIG_NVS_ENCRYPTION` con `CONFIG_NVS_SEC_KEY_PROTECT_USING_HMAC`) sin cifrar todo el flash: está en la lista de abajo para evaluarlo con la placa (quemar un eFuse no tiene vuelta atrás). Si perdés la placa: borrá los dos usuarios del broker, borrá `relay.json` y volvé a correr el instalador (clave e id nuevos). Para rotar la clave HMAC, lo mismo: `relay.json` nuevo y la línea nueva en el aparato.
- **Usuarios separados** en el broker, con permisos por tópico: la clave de la PC no sirve para publicar decisiones ni la del aparato para publicar pedidos.
- **El aparato** sólo se conecta con TLS verificando el certificado del broker contra el bundle de certificados de ESP-IDF.
- **La hora del aparato** sale de un pedido SNTP sin autenticar (como casi todo NTP). El pedido lleva una marca al azar que el servidor tiene que devolver, así que alguien en tu misma red no puede inventar una respuesta sin verla. Si igual le corrieran el reloj: o rechaza todo como viejo (no anda) o vuelve a mostrar un pedido vencido; un `approved` para un pedido viejo la PC no lo acepta (`ref` de un pedido que ya no espera).
- **Logs.** `~/.clawdin/relay.log` (rota a los 256 KB) dice qué pasó con cada permiso, sin el comando ni las claves. El aparato tampoco escribe los comandos en el log.

## Qué pasa si algo falla

| Situación | Qué pasa |
|---|---|
| No existe `relay.json` o le falta algo | No decide; el log dice qué falta |
| `CLAWDIN_RELAY=off`, `claude -p` o Agent SDK | No hace nada (ni permisos ni avisos) |
| Sin Internet, broker caído, usuario o clave mal, certificado inválido | No decide (el cuadro aparece después del intento: hasta 8 s de conexión) |
| Conectarse tardó tanto que no queda tiempo para esperar a Clawdin | No publica el pedido y no decide (todo entra en 50 s; el proceso se corta solo a los 57) |
| Clawdin apagado o sin WiFi | Su última voluntad dejó `online: false`: no decide enseguida |
| Clawdin conectado por BLE con Claude Desktop | No decide; los permisos van por Claude Desktop. Si la PC leyó una presencia vieja sin BLE, Clawdin contesta `needs_pc` y vuelve al cuadro enseguida. Sin confirmar: si Hardware Buddy no muestra las sesiones de `claude` en la terminal o en el editor, sus permisos no le llegan a Clawdin por ningún camino mientras Claude Desktop esté conectado (está en [Probar con la placa](#probar-con-la-placa)) |
| Estás usando la compu | No decide: el cuadro aparece enseguida |
| Destructivo, pregunta, plan, archivo sensible, no entra en la pantalla o en 1 KB | No decide, ni se publica |
| No decidiste en Clawdin en 30 s | Clawdin manda `no_decision` y la PC vuelve al cuadro; si ni eso llegó, a los 33 s la PC manda `cancel` y vuelve al cuadro |
| Intentaste aprobar un destructivo, o algo que no se veía entero, en Clawdin | `needs_pc`: vuelve al cuadro enseguida |
| Llegan dos pedidos juntos (dos sesiones) | Clawdin muestra el último; el anterior recibe `no_decision` |
| Clawdin pasa a BLE o se desconecta mientras esperás | La PC lo ve en la presencia y vuelve al cuadro. En el aparato, el permiso del relay se suelta sin tocar la pantalla: la maneja Claude Desktop |
| El broker publica la última voluntad vieja después de la reconexión (takeover) | Clawdin vuelve a publicar su presencia 5 s después de conectarse y cada 5 minutos |
| Firma inválida, mensaje viejo o repetido | Se descarta y se sigue esperando (o se vence el tiempo) |
| Clawdin sin hora (NTP bloqueado) | No se conecta al broker hasta tener hora: queda "offline" y la PC no le pregunta |
| Clawdin se reinicia con un permiso abierto | La PC espera hasta 33 s y vuelve al cuadro |

## En el firmware

`clawdin::relay::Start(display)` arranca todo desde la placa. El núcleo (`RelayCore`) no sabe de ESP-IDF; el glue (`relay_esp.cc`):

1. Registra los comandos de la consola (`clawdin-relay-config`, `clawdin-relay-estado`, `clawdin-relay-borrar`) con `esp_console` y los atiende sobre la **consola primaria**. Con USB-Serial-JTAG (el USB-C, lo que pone el `config.json` de la placa) instala el driver con 1,5 KB de recepción (entra la línea más larga, 1024, entera), le pasa también `stdout` (`usb_serial_jtag_vfs_use_driver`, como hace la REPL; sin la PC conectada descarta lo que escribe a los 50 ms) y una tarea propia (`clawdin_console`, 4 KB, prioridad 2) arma las líneas sin eco ni historial (`ConsoleLineReader`) y las corre con `esp_console_run`. Con la UART (si alguien la cambia) usa la REPL de ESP-IDF; sin consola que lea, lo dice en el log.
2. Si hay configuración en NVS, espera el WiFi y pide la hora UTC por NTP (`pool.ntp.org`, `time.google.com`, `time.cloudflare.com`; cada 6 horas), con una marca al azar que la respuesta tiene que devolver. xiaozhi pone el reloj del sistema en **hora local** (la del OTA con `timezone_offset`) y el director cuenta con eso, así que el relay guarda su propio desfase contra `esp_timer` y no toca el reloj del sistema.
3. Se conecta con esp-mqtt por `mqtts` (TLS, `esp_crt_bundle_attach`), keepalive de 30 s, reconexión cada 10 s, con su última voluntad (`presence` firmada, `online: false`, retenida) y publica `presence` `online: true` al conectarse, otra vez a los 5 s y después cada 5 minutos. HMAC con PSA crypto (`psa_mac_compute`, `PSA_ALG_HMAC(PSA_ALG_SHA_256)`), al azar con `esp_fill_random`.
4. Un pedido válido pasa por el **mismo camino de permisos que la capa BLE**: `RelayBuddyAdapter` arma un `BuddyHeartbeat` con el prompt `r-<id>` y llama a `ClawdinFaceDisplay::OnBuddyHeartbeat`. El director hace lo de siempre: `esperando` con el ícono de la herramienta, guarda de 600 ms, anillo para aprobar, deslizar o BOOT para rechazar, 30 s, destructivos a la compu, y la decisión sale por el callback de la placa. Si `"<herramienta>: <texto>"` no entra en la línea (`PromptFitsBanner`, `kBannerMaxChars`), el adaptador lo manda marcado para la compu. Cada pedido va con `wake_screen`: con la pantalla apagada, el director la prende y pide el pip ([aviso-y-cortados.md](aviso-y-cortados.md)).
5. Las decisiones se publican con `esp_mqtt_client_enqueue` desde la tarea del relay (la de la cara sólo las encola). `enqueue` no espera la red, pero sí el lock de esp-mqtt, que su tarea tiene tomado mientras se conecta (DNS, TCP y TLS): la tarea del relay puede quedar esperando unos segundos. La tarea de esp-mqtt va con prioridad 2 (por debajo del audio de xiaozhi; la de fábrica es 5) y 6 KB de pila; `clawdin-relay-estado` muestra lo mínimo que les sobró a las pilas de las dos tareas.

**Puntos de enganche** (lo único que se tocó fuera de `firmware/clawdin/relay/`):

1. `boards/clawdin-amoled-1.75/clawdin_amoled_1_75.cc` llama a `clawdin::relay::Start(display_)` al final del constructor.
2. El callback de aprobación de la misma placa le ofrece cada decisión primero a `clawdin_relay_on_approval_decision(prompt_id, outcome)`; si devuelve `true` (un prompt `r-...` con el relay configurado), no sigue a `clawdin_on_approval_decision` (la capa BLE). Los ids que empiezan con `r-` son del relay: la capa BLE no los tiene que usar (los de Claude Desktop nunca empiezan así). Con el relay sin configurar devuelve `false` y la decisión sigue de largo.
3. La capa BLE define `extern "C" bool clawdin_buddy_ble_connected(void)` en `ble/buddy_ble.cc` (en el relay es débil y devuelve `false`, para el firmware sin NimBLE): da `true` con el enlace cifrado y una foto de Claude Desktop de hace menos de 30 s (`BuddyLink::desktop_alive`). Es un atómico: la leen la tarea del relay una vez por segundo, la de esp-mqtt en cada evento (antes de la presencia al conectarse y de cada mensaje) y el adaptador antes de cada heartbeat, con el lock del relay tomado, así que no tiene que bloquear ni tomar locks. Mientras devuelva `true`, el relay publica `presence {ble: true}`, suelta un permiso del relay que estuviera abierto **sin mandarle nada al director** (un heartbeat vacío cerraría el prompt que Claude Desktop acaba de mandar, y el director no lo vuelve a abrir), ignora los avisos y contesta cada pedido con `needs_pc` sin mostrarlo. El adaptador cubre además el rato en que el núcleo todavía no se enteró: si la función ya dice `true`, nada del relay llega al director.
4. `boards/clawdin-amoled-1.75/config.json` y `boards/clawdin-amoled-1.75c/config.json`: `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y` (la consola del punto 1).

`cmake/clawdin.cmake` compila las fuentes de `relay/`; `tools/install_into_xiaozhi.py` copia la carpeta. esp-mqtt entra al build de xiaozhi por `esp-ml307` (el MQTT propio de xiaozhi); si algún día no está, el firmware compila igual (`__has_include`, con un `#pragma message`) y el relay lo dice en el log en vez de conectarse, pero la CI (`tools/ci/build_in_idf.sh`) ve ese mensaje en el log y no deja salir el firmware.

## Tests

| Qué | Dónde | Suite |
|---|---|---|
| Hook entero contra un broker MQTT falso (asyncio) y un Clawdin de mentira: aprobar, rechazar, `no_decision`, `needs_pc`, tiempo y `cancel`, destructivos (también escondidos en otro campo, después de un salto de línea, un tab o entre comillas, en claves y en listas), qué texto se muestra (nunca sólo la `description` de una MCP, rutas relativas), lo que no entra en la línea de la pantalla, preguntas y planes, archivos sensibles, sin sandbox, `CLAWDIN_RELAY=off` y sesiones `-p`/SDK, el presupuesto de 50 s, estás en la compu, BLE (y una presencia vieja repetida), offline por la última voluntad, offline mientras espera, decisiones falsificadas, viejas, de otro pedido, repetidas o basura, presencia con otra clave, broker caído, avisos, la línea de comandos tal como la corre Claude Code (stdout sólo con la decisión, log sin comandos ni claves) | `tools/relay/tests/test_hook.py` | relay |
| Cliente MQTT: QoS 1, retenidos, usuario y clave, permisos por tópico, última voluntad, keepalive, paquetes cortados, sin TLS sólo a 127.0.0.1, TLS con verificación | `tools/relay/tests/test_mqtt_min.py` | relay |
| Protocolo y vectores compartidos, detector destructivo contra los mismos vectores que el C++ | `tools/relay/tests/test_protocol.py`, `test_vectors.py` | relay |
| Instalador: `relay.json` con permisos restringidos (y sin clave si no se pudo), no pisa, no imprime la clave, bloque de hooks (sin `timeout` en los `async`), no toca `~/.claude`, línea del aparato; la consola primaria en el `config.json` de las dos placas | `tools/relay/tests/test_install.py` | relay |
| `--self-test` | `tools/relay/relay_selftest.py` | relay |
| Códec, protocolo con los vectores, caché de nonces, `RelayCore` (BLE, `needs_pc` con BLE o con un `NUL`, presencia otra vez a los 5 s y cada 5 min), el límite de la línea contra el dibujo real (`AddBanner`; la regla entera, igual que por BLE, en `test_prompt_rules.cc`; el aviso en el bolsillo en `test_pocket_alert.cc`), y el adaptador con el `GestureDirector` real (anillo → `approved` firmado, 30 s → `no_decision`, destructivo o largo → `needs_pc`, avisos, el traspaso a BLE no cierra el prompt de Claude Desktop) | `firmware/clawdin/tests/test_relay.cc`, `test_destructive_vectors.cc` | fw-host |
| El glue compila contra stubs de esp-mqtt, PSA, esp_console (con los mismos `#if` que ESP-IDF 6.1), el driver de USB-Serial-JTAG, NVS y esp_netif: con la consola de la placa (lector propio), sin los headers del driver (REPL de ESP-IDF 6.1 y 5.5), con la de fábrica del S3 (UART + USB-Serial-JTAG secundaria), sin consola y sin esp-mqtt | `firmware/clawdin/tests/relay_esp_stubs.py` | fw-esp |
| El lector de líneas de la consola (`\r\n`, Backspace, controles, líneas de más, la línea más larga entera); un mensaje del relay mientras Claude Desktop ya está conectado no cierra su prompt (y sin el adaptador sí: la razón) | `firmware/clawdin/tests/test_relay.cc` | fw-host |
| La CI no deja salir un firmware sin la consola por USB-Serial-JTAG, con la consola en la REPL de ESP-IDF ni con el relay sin esp-mqtt | `tools/ci/tests/test_build_in_idf.py` | ci |
| La consola del Studio manda la línea y la oculta, también en pedazos (`\r`, redibujado, a los 300 ms); el campo se tapa sin ser de tipo contraseña (el token del Studio que guarda Chrome) y lo que se manda a mano tapa una clave hexadecimal | `studio/test/relay-console.test.mjs` | studio |

## Probar con la placa

- [ ] La primera compilación real con ESP-IDF 6.1: que `mqtt_client.h` esté (si no, la CI corta con "el relay se compiló sin esp-mqtt": hay que sumar `espressif/mqtt` o `mqtt` a los requisitos de `main`) y `driver/usb_serial_jtag.h` (si no, corta con "el relay se compiló sin driver/usb_serial_jtag.h": sumar `esp_driver_usb_serial_jtag`), las firmas de `esp_mqtt_client_config_t` (`task.priority`), `usb_serial_jtag_driver_install`, `esp_console_init`/`esp_console_run` y PSA (`psa_mac_compute`).
- [ ] La consola: con USB-Serial-JTAG como consola **primaria**, que la tarea `clawdin_console` lea por el USB-C, que el Studio pueda mandar la línea (`\r\n`) y que la configuración se guarde y sobreviva a un reinicio y a un OTA. **Pegar la línea 10 veces seguidas y que se guarde siempre** (antes, con la REPL de ESP-IDF, llegaba cortada: "no es base64 válido"). Que la placa no devuelva eco, que los logs sigan saliendo y que el arranque no tenga la espera de 500 ms ni el cartel "Your terminal application does not support escape sequences".
- [ ] Con la consola primaria por USB-Serial-JTAG y **sin la PC conectada** (cargador o batería): que arranque igual y que los logs no traben nada (voz, cara, WiFi).
- [ ] `clawdin-relay-estado` muestra hora UTC, MQTT conectado y sin claves.
- [ ] NTP desde tu red (puerto UDP 123), con los tres servidores devolviendo la marca: la hora UTC del relay contra la del celular, y que el reloj de la cara siga en hora local.
- [ ] TLS contra EMQX o HiveMQ con el bundle de certificados de ESP-IDF; memoria libre con dos conexiones TLS a la vez (la del servidor de voz y la del broker) **y Claude Desktop conectado por BLE** (las dos capas juntas; ver el orden de arranque en [ble.md](ble.md#probar-con-la-placa)). Que el BLE haya podido prender igual.
- [ ] `clawdin-relay-estado` después de un rato con permisos y una reconexión: lo mínimo que les sobró a las pilas de la tarea del relay y de la de MQTT tiene que ser más de 1 KB (si no, subirlas). Que un handshake TLS (por ejemplo, con el broker rechazando la clave, cada 10 s) no trabe el audio mientras Clawdin habla.
- [ ] `--check` desde la PC ve a Clawdin "conectado"; al desenchufarlo pasa a "desconectado" en menos de un minuto (keepalive 30 s × 1,5).
- [ ] Cortar y volver el WiFi en menos de 45 s: a los 5 s de reconectar, `--check` lo ve "conectado" (la última voluntad vieja no gana).
- [ ] Un permiso real de Claude Code (Bash `npm test`) con la PC sin tocar: Clawdin muestra `esperando` con el ícono de consola y "Bash: npm test"; girar el anillo aprueba y el comando corre. Deslizar hacia abajo rechaza. No hacer nada: a los 30 s el cuadro aparece en la PC.
- [ ] Un comando largo (más de 35 caracteres con "Bash: ") o con un salto de línea no le llega a Clawdin; el cuadro aparece enseguida. Medir cuántos permisos reales de un día quedan afuera por largo, para decidir si el cartel del prompt tiene que tener más líneas (la regla es la misma por BLE).
- [ ] Un `rm -rf` no llega a Clawdin; el cuadro aparece enseguida y el aviso "te necesita" sí llega.
- [ ] Con la PC en uso (mouse en movimiento) el cuadro aparece enseguida y Clawdin no se entera del permiso (sí del aviso).
- [ ] En el bolsillo (pantalla apagada): un permiso prende la pantalla y suena el pip (la lista entera en [aviso-y-cortados.md](aviso-y-cortados.md#probar-con-la-placa)); los avisos no suenan y se ven al sacarlo si no pasaron 45 s. Medir cuánto dura la batería con WiFi y MQTT siempre conectados.
- [ ] Cortar el WiFi con un permiso abierto y volverlo: la decisión encolada sale al reconectar (o la PC vuelve al cuadro a los 33 s).
- [ ] Con Claude Desktop conectado por BLE: la presencia pasa a `ble: true`, la PC deja de mandar pedidos, y un permiso del relay abierto al conectar BLE no cierra el prompt de Claude Desktop.
- [ ] El permiso del relay convive con la voz: un pedido mientras Clawdin habla.
- [ ] Con Claude Desktop conectado por BLE, un permiso de `claude` en la terminal: ¿aparece en Hardware Buddy? Si no, mientras Claude Desktop esté conectado esos permisos no le llegan a Clawdin (el relay no decide): decidir si el relay sigue con las sesiones de la terminal (ver [ble.md](ble.md#probar-con-la-placa), paso 23).
- [x] ~~Decidir un aviso audible corto al llegar un pedido del relay, y qué pasa de noche y en modo oficina.~~ Decidido: un pip de día con la pantalla apagada, sólo pantalla de noche, en una charla o sin hora, igual en modo oficina ([aviso-y-cortados.md](aviso-y-cortados.md#1-aviso-en-el-bolsillo)).
- [ ] Evaluar el cifrado del NVS con el periférico HMAC (`CONFIG_NVS_ENCRYPTION`, `CONFIG_NVS_SEC_KEY_PROTECT_USING_HMAC`): que xiaozhi siga andando (WiFi, OTA) y qué eFuse usa. Quemar un eFuse no tiene vuelta atrás: decidirlo antes.
