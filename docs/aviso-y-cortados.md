# Aviso en el bolsillo y comandos cortados

Dos decisiones sobre los permisos de Claude Code que le llegan a Clawdin (ver la §4 de [arquitectura.md](arquitectura.md)):

1. **Aviso en el bolsillo.** Un permiso que llega por el relay con la pantalla apagada prende la pantalla y hace un "pip" corto.
2. **La misma regla para lo que no entra en el cartel**, por BLE y por el relay: desde Clawdin se aprueba, como mucho, lo que se ve entero.

Estado: **probado en la PC** (el director, el adaptador del relay y el núcleo BLE de verdad en fw-host, el simulador de Claude Desktop en la suite `ble`, el hook en la suite `relay`, y la placa compilando contra los headers de xiaozhi en fw-esp). Falta [probarlo con la placa](#probar-con-la-placa).

## 1. Aviso en el bolsillo

Antes, con Clawdin en el bolsillo no te enterabas de un permiso: la pantalla seguía apagada y a los 30 s volvía a la compu. Ahora:

| Cuando llega un permiso por el relay y... | Pantalla | Sonido |
|---|---|---|
| está en el bolsillo (boca abajo) o con el brillo en 0, de día y sin charla | se prende con el pedido | un "pip" |
| lo mismo, de noche (23 a 8, el modo noche del director) | se prende (brillo de noche, 10 %) | no |
| lo mismo, mientras escucha, habla o se conecta (una charla) | se prende | no: no interrumpe |
| lo mismo, sin hora todavía (la OTA de xiaozhi no contestó: podría ser de noche) | se prende | no |
| la pantalla ya está prendida (en la mano, en el dock, durmiendo con brillo bajo) | como siempre | no |
| es un permiso de Claude Desktop por BLE (estás en la compu) | como siempre: en el bolsillo sigue apagada | no |

- **Qué se ve:** `esperando` con el ícono y el cartel, como cualquier permiso. El brillo es el tuyo; si lo tenés en 0, se prende al 40 % (`prompt_wake_brightness`). Con la pantalla prendida corren la guarda de 600 ms, el giro, deslizar, BOOT y los 30 s de siempre.
- **Rechazar se puede sin sacarlo del bolsillo; aprobar, no.** Mientras dura el aviso, un toque o BOOT no te sacan del modo bolsillo (antes cualquier toque lo sacaba), así que deslizar hacia abajo o BOOT 1 s rechazan y la pantalla se vuelve a apagar. Pero boca abajo nadie está mirando el cartel: un giro ahí es la tela o la pierna, así que **no aprueba** (ni lo manda a la compu: no hace nada). Para aprobar, sacalo: al quedar boca arriba (o de costado: basta con que deje de estar boca abajo, 300 ms) el acelerómetro lo saca del bolsillo, y ahí el giro aprueba como siempre. Un toque que empezó boca abajo tampoco aprueba aunque en el medio lo des vuelta. Riesgo aceptado: un toque fantasma en el bolsillo puede **rechazar** (deslizar); rechazar nunca corre nada.
- **Después:** al rechazar o mandar a la compu se ve `denegado` o `en_la_compu`, y la pantalla vuelve a como estaba: si seguía en el bolsillo, se apaga; con el brillo en 0, también. Lo mismo a los 30 s sin decisión, si lo resolviste en la compu o si se cortó el enlace. Si lo sacaste para aprobar, ya no está en el bolsillo y queda prendida, como siempre. Mientras se ve `aprobado`/`denegado` del aviso, un BOOT corto no abre una charla (sería en el bolsillo, con la pantalla por apagarse).
- **Sólo se decide lo que se ve.** Si el cartel está tapado (xiaozhi se está activando y muestra su texto, o la clave de emparejamiento BLE está en pantalla), el permiso no cuenta como visible: ni el giro ni deslizar ni BOOT deciden, y la guarda de 600 ms vuelve a contar cuando el cartel aparece (`SetBannerCovered`, `BannerCovered()` en el director).
- **El "pip"** es `popup.ogg` de los sonidos comunes de xiaozhi (`Lang::Sounds::OGG_POPUP`, el mismo que suena al despertarlo), que está en todos los idiomas. Suena al volumen del aparato; con el volumen en 0 no suena. **No depende del modo oficina o drama:** oficina es el modo por defecto, y respetarlo dejaría el pip mudo casi siempre, justo cuando más sirve (estás lejos de la compu); de noche ya no suena. Si se hace el pendiente "silenciar los sonidos propios de xiaozhi en modo oficina" del README, el pip queda afuera. Sin hora conocida no suena (no se sabe si es de noche; el relay tiene su propia hora UTC, pero no la local). Como mucho uno cada 5 s (`prompt_chime_cooldown_ms`): si llegan varios permisos seguidos, la pantalla se prende con cada uno y suena el primero.
- **Cómo suena sin romper el audio:** el director pide `BoardAction::PromptChime`; la placa no toca el audio desde la tarea de la cara, sino que lo agenda en la tarea principal de xiaozhi (`Application::Schedule`, como el aviso de batería baja de su display de LVGL). Ahí, justo antes de sonar, vuelve a mirar: sólo con xiaozhi en reposo (`kDeviceStateIdle`) y con el volumen arriba de 0. Si en el medio empezó una charla, no suena.

### Los avisos de una sola vía ("te necesita", "terminó")

**No prenden la pantalla ni suenan.** Son avisos, no hay nada que decidir desde Clawdin:

- en el bolsillo nadie ve una pantalla prendida sin sonido, y gasta batería; y un pip por cada "terminó" (cada vez que Claude termina de responder) sería ruido;
- "te necesita" queda como estaba: `esperando` con "Te esperan en la compu" mientras esté fresco (45 s); si lo sacás del bolsillo antes, lo ves;
- "terminó" (`tarea_lista`) no se muestra en el bolsillo, como antes.

Si querés enterarte de algo que hace falta decidir, eso es un permiso, y ése sí avisa.

### Dónde está

| Pieza | Qué hace |
|---|---|
| `firmware/clawdin/relay/relay_buddy_adapter.cc` | Manda cada permiso del relay con `BuddyPrompt::wake_screen` |
| `firmware/clawdin/director/gesture_director.cc` | `WakeForPrompt` (¿pantalla apagada? ¿pip?), `BrightnessPercent` (prende mientras dura), los toques que no sacan del bolsillo, el giro que no aprueba boca abajo, el BOOT corto que no abre una charla, `BannerCovered` |
| `firmware/clawdin/display/clawdin_face_display.cc` | `SetBannerCovered` mientras se ve la clave de emparejamiento |
| `firmware/clawdin/boards/clawdin-amoled-1.75/clawdin_amoled_1_75.cc` | `PlayPromptChime`: `Schedule` + estado + volumen + `PlaySound(OGG_POPUP)` |

## 2. Comandos cortados: la misma regla por BLE y por el relay

El cartel del permiso es una sola línea: `<herramienta>: <texto>`, hasta **35 caracteres** (los que entran con el corrimiento de 2 px contra el quemado; `kBannerMaxChars`, verificado contra el dibujo real en fw-host). Antes, por el relay lo que no entraba se decidía en la compu, y por BLE un comando seguro más largo se veía cortado con ".." y el giro lo aprobaba igual. Ahora los dos caminos usan la misma función, `PromptFitsBanner` (`firmware/clawdin/director/prompt_banner.h`), dentro de `PromptNeedsPc`:

- hacen falta la herramienta y el texto, cada uno con algo visible además de espacios: sin herramienta no sabés qué aprobás, y sin texto no sabés con qué corre (por BLE ya era así; por el relay, una herramienta MCP sin argumentos ahora se decide en la compu);
- nada de caracteres de control (C0, DEL y C1: un salto de línea escondería otro comando) ni UTF-8 roto;
- sólo caracteres que la fuente dibuja tal cual, con un glifo propio: ASCII, las letras con acento y la ñ (salen sin acento, en mayúscula), comillas y rayas tipográficas, `º`, `ª`, `·`, `•` y los signos de ancho completo. Lo que la fuente dibuja como "?" (emoji, chino, cirílico, el euro: varios seguidos se ven como un solo "?"), los invisibles y los de dirección (U+200B, U+202E, U+2028, el BOM...), los espacios raros (NBSP, U+3000: la fuente los junta con los espacios, pero un shell no corta ahí) y "¿" "¡" (no se dibujan) **no** se aprueban: aprobar un "?" es aprobar algo que no viste (`curl ?aypal.com` con una p cirílica). La tabla es una sola, `firmware/clawdin/director/banner_fold.h`: la usan la fuente (`font::ToBannerAscii`) y la regla, así que no se pueden separar;
- y `"<herramienta>: <texto>"` en 35 caracteres como mucho, contados en caracteres y no en bytes: la fuente dibuja cada uno de los aceptados como uno solo ("ñ" sale "N", "–" sale "-").

Lo que no entra se trata como un destructivo: el cartel dice "En la compu: ...", el giro contesta `needs_pc` (`en_la_compu`) y no aprueba; deslizar hacia abajo o BOOT 1 s rechazan como siempre. Por BLE, además, la capa vuelve a revisar antes de mandar `once` y el permiso queda marcado para la compu aunque la PC cambie el texto, aunque se corte el enlace y aunque mande el mismo id con otros escapes. Lo recuerda en una memoria propia (8 ids), aparte de la de los destructivos: así muchos comandos largos seguidos no hacen olvidar un `rm -rf` que vuelve con un texto corto. Por el relay, la PC ya no lo manda (`fits_banner` en `tools/relay/clawdin_relay.py`, con el mismo criterio) y, si llega, el adaptador lo marca. Los dos `fits_banner` de Python (el hook y el simulador BLE) y `PromptFitsBanner` corren los mismos casos y comparan la misma tabla de caracteres (`firmware/clawdin/tests/banner_vectors.json`).

**Por BLE, la regla confía en el `hint` de Claude Desktop.** Se aprueba lo que se ve entero, pero eso vale si el `hint` es el comando completo. La referencia del protocolo no lo dice (sólo trae un ejemplo, `"hint": "rm -rf /tmp/foo"`). El relay arma el texto él mismo con lo que de verdad corre; por BLE no se puede verificar desde el aparato. Queda en [Probar con la placa](#probar-con-la-placa): si Desktop recorta o resume, todo lo de BLE que no se pueda verificar va a la compu.

**Rayas de PowerShell.** Ya pasaba antes, pero es la misma promesa: PowerShell toma las rayas tipográficas (U+2013, U+2014, U+2015) por `-`, así que `rm C:\p –r` es `Remove-Item -Recurse`, y la fuente lo dibuja "RM C:\P -R". Los dos detectores de destructivos (`destructive_command.cc` y `tools/relay/destructive_command.py`) pasan primero esas rayas a `-`, las comillas tipográficas a comillas y los espacios raros a espacios; los casos están en `destructive_vectors.json` (fw-host y relay).

El costo: por BLE, muchos comandos reales (un `npm run build -- --watch=false`, un `cd ... && ...`) ahora se aprueban en la compu. Es lo que se decidió: lo que no se ve no se aprueba. Si resulta incómodo, la salida es un cartel de más líneas (con el mismo límite para los dos caminos), no volver a aprobar cortado.

## Tests

| Qué | Dónde | Suite |
|---|---|---|
| La regla: justo el largo máximo, uno más, UTF-8 de 2 y 3 bytes, lo que la fuente no dibuja (emoji, CJK, cirílico, invisibles, bidi, espacios raros, ¿¡), caracteres de control, UTF-8 roto, sin herramienta o sin texto, en blanco; la tabla de la fuente contra la regla, code point por code point | `firmware/clawdin/tests/test_prompt_rules.cc` | fw-host |
| Los casos compartidos (`banner_vectors.json`) | `test_prompt_rules.cc`, `tools/relay/tests/test_hook.py`, `tools/ble/tests/test_sim_against_firmware.py` | fw-host, relay, ble |
| Los dos caminos con el director de verdad: relay (`RelayBuddyAdapter`) y BLE (`BuddyLink`), giro (`approved` o `needs_pc`), deslizar (`denied`) y el `once` bloqueado; por BLE, el mismo id corto → largo → corto, largo → corte → corto, con otros escapes, y un destructivo que vuelve corto después de 8, 9 y 20 largos | `firmware/clawdin/tests/test_prompt_rules.cc` | fw-host |
| El simulador de Claude Desktop contra el núcleo BLE: los mismos casos, y el límite igual al del firmware | `tools/ble/tests/test_sim_against_firmware.py` | ble |
| El hook de la PC con el mismo criterio; una MCP sin argumentos y la raya de PowerShell quedan en la compu | `tools/relay/tests/test_hook.py` | relay |
| Rayas, comillas y espacios de PowerShell en los dos detectores | `firmware/clawdin/tests/destructive_vectors.json` | fw-host, relay |
| El aviso: bolsillo y brillo 0, de día (pip), de noche y sin hora (sin), charla, BLE, pantalla prendida; boca abajo el giro no aprueba (tampoco un toque que empezó boca abajo) y rechazar sí; BOOT 1 s, 30 s, resuelto en la compu, enlace cortado y vuelve a apagarse; BOOT corto después de la respuesta; un permiso que reemplaza a otro; cartel tapado (activándose, emparejamiento); avisos de una sola vía; un pip cada 5 s; sacarlo del bolsillo | `firmware/clawdin/tests/test_pocket_alert.cc` | fw-host |
| La placa con `PlaySound`, `Schedule` y `Lang::Sounds::OGG_POPUP` contra los headers de xiaozhi | `firmware/clawdin/tests/check_esp_sources.py` | fw-esp |

## Probar con la placa

- [ ] **Pip en el bolsillo, de día.** Clawdin boca abajo hasta que se apague la pantalla; desde la compu (lejos del mouse) un permiso seguro y corto. Que suene el pip una sola vez, al volumen del aparato, y que la pantalla se prenda con el pedido. Que el audio siga bien después (hablarle).
- [ ] **Decidir:** rechazar con BOOT 1 s sin sacarlo del bolsillo: que se vea `denegado` y la pantalla se vuelva a apagar. Sacarlo, mirarlo y aprobar con el giro: que al sacarlo salga del bolsillo (en la mano, de costado o boca arriba) y después de `aprobado` quede prendida. Si al sacarlo el giro no aprueba (el acelerómetro todavía lo ve boca abajo), anotarlo: habría que ajustar `face_up_z`.
- [ ] **Toques fantasma:** un rato caminando con permisos de prueba abiertos en el bolsillo (tela y pierna, 30 s cada uno, varios): que nunca se apruebe nada; anotar cuántos se rechazan solos (deslizar fantasma).
- [ ] **Cartel tapado:** con el servidor de voz caído (xiaozhi se queda activándose) y el broker andando, un permiso del relay: el giro no aprueba mientras se ve el texto de activación. Lo mismo durante el emparejamiento BLE (la clave en pantalla).
- [ ] **Sin hora:** reiniciar con el servidor de voz/OTA caído y un permiso del relay en el bolsillo: se prende la pantalla y no suena.
- [ ] **El `hint` de Claude Desktop:** que sea el comando que de verdad corre (paso 25 de [ble.md](ble.md#probar-con-la-placa)).
- [ ] **Caracteres:** un permiso con un emoji, con "€" o con una raya: los dos primeros van a la compu, la raya se aprueba y se ve "-".
- [ ] **30 s sin decidir:** vuelve a la compu y la pantalla se apaga sola.
- [ ] **Volumen en 0** ("volumen cero" por voz o desde la herramienta MCP): la pantalla se prende y no suena nada (en el log, `Prompt chime skipped: volume 0`).
- [ ] **De noche** (23 a 8, o cambiando `night_start_hour` en un build de prueba): sólo pantalla, al 10 %.
- [ ] **En una charla:** con la pantalla apagada (brillo 0) y Clawdin escuchando o hablando, que llegue un permiso: se prende la pantalla, no suena y la charla sigue. Probar también el borde: el permiso llega justo cuando decís la palabra de activación (el pip no tiene que sonar encima de la escucha; en el log, `Prompt chime skipped: not idle`).
- [ ] **El pip no dispara la palabra de activación** ni deja el audio en un estado raro (que la siguiente charla arranque normal).
- [ ] **Brillo en 0 sin bolsillo:** se prende al 40 % y se vuelve a apagar.
- [ ] **Un permiso de Claude Desktop por BLE en el bolsillo:** no suena ni prende (como antes).
- [ ] **"Te necesita" y "terminó" en el bolsillo:** no suenan ni prenden; "te necesita" se ve al sacarlo si no pasaron 45 s.
- [ ] **Batería:** cuánto gasta un aviso (pantalla unos segundos y el códec prendido para el pip) contra el bolsillo apagado.
- [ ] **Comandos cortados por BLE:** con Claude Desktop, `Bash: ` y un comando de 29 caracteres se aprueba con el giro; con 30, el cartel dice "En la compu: ..." y el giro muestra `en_la_compu`; deslizar lo rechaza. Medir cuántos permisos reales de un día quedan para la compu (por BLE y por el relay) para decidir si el cartel necesita más líneas.
