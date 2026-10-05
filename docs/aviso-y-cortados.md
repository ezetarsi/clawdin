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
| la pantalla ya está prendida (en la mano, en el dock, durmiendo con brillo bajo) | como siempre | no |
| es un permiso de Claude Desktop por BLE (estás en la compu) | como siempre: en el bolsillo sigue apagada | no |

- **Qué se ve:** `esperando` con el ícono y el cartel, como cualquier permiso. El brillo es el tuyo; si lo tenés en 0, se prende al 40 % (`prompt_wake_brightness`). Con la pantalla prendida corren la guarda de 600 ms, el giro, deslizar, BOOT y los 30 s de siempre.
- **Se decide sin sacarlo del bolsillo:** mientras dura el aviso, un toque o BOOT no te sacan del modo bolsillo (antes cualquier toque lo sacaba). Si lo das vuelta para mirarlo, el acelerómetro sí lo saca (boca arriba, como siempre).
- **Después:** al aprobar, rechazar o mandar a la compu se ve `aprobado`, `denegado` o `en_la_compu`, y la pantalla vuelve a como estaba: si seguía en el bolsillo, se apaga; con el brillo en 0, también. Lo mismo a los 30 s sin decisión o si lo resolviste en la compu.
- **El "pip"** es `popup.ogg` de los sonidos comunes de xiaozhi (`Lang::Sounds::OGG_POPUP`, el mismo que suena al despertarlo), que está en todos los idiomas. Suena al volumen del aparato; con el volumen en 0 no suena. No depende del modo oficina o drama. Como mucho uno cada 5 s (`prompt_chime_cooldown_ms`): si llegan varios permisos seguidos, la pantalla se prende con cada uno y suena el primero.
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
| `firmware/clawdin/director/gesture_director.cc` | `WakeForPrompt` (¿pantalla apagada? ¿pip?), `BrightnessPercent` (prende mientras dura), los toques que no sacan del bolsillo, `aprobado`/`denegado` en el bolsillo |
| `firmware/clawdin/boards/clawdin-amoled-1.75/clawdin_amoled_1_75.cc` | `PlayPromptChime`: `Schedule` + estado + volumen + `PlaySound(OGG_POPUP)` |

## 2. Comandos cortados: la misma regla por BLE y por el relay

El cartel del permiso es una sola línea: `<herramienta>: <texto>`, hasta **35 caracteres** (los que entran con el corrimiento de 2 px contra el quemado; `kBannerMaxChars`, verificado contra el dibujo real en fw-host). Antes, por el relay lo que no entraba se decidía en la compu, y por BLE un comando seguro más largo se veía cortado con ".." y el giro lo aprobaba igual. Ahora los dos caminos usan la misma función, `PromptFitsBanner` (`firmware/clawdin/director/prompt_banner.h`), dentro de `PromptNeedsPc`:

- hace falta la herramienta (sin herramienta no sabés qué aprobás);
- nada de caracteres de control (C0, DEL y C1: un salto de línea escondería otro comando) ni UTF-8 roto;
- y `"<herramienta>: <texto>"` (o sólo la herramienta, si no hay texto) en 35 caracteres como mucho, contados en caracteres y no en bytes: la fuente dibuja cada uno como uno solo ("ñ" sale "N"; uno que no tiene, como "?").

Lo que no entra se trata como un destructivo: el cartel dice "En la compu: ...", el giro contesta `needs_pc` (`en_la_compu`) y no aprueba; deslizar hacia abajo o BOOT 1 s rechazan como siempre. Por BLE, además, la capa vuelve a revisar antes de mandar `once` y el permiso queda marcado para la compu aunque la PC cambie el texto. Por el relay, la PC ya no lo manda (`fits_banner` en `tools/relay/clawdin_relay.py`, con el mismo criterio) y, si llega, el adaptador lo marca.

El costo: por BLE, muchos comandos reales (un `npm run build -- --watch=false`, un `cd ... && ...`) ahora se aprueban en la compu. Es lo que se decidió: lo que no se ve no se aprueba. Si resulta incómodo, la salida es un cartel de más líneas (con el mismo límite para los dos caminos), no volver a aprobar cortado.

## Tests

| Qué | Dónde | Suite |
|---|---|---|
| La regla: justo el largo máximo, uno más, UTF-8 de 2, 3 y 4 bytes, caracteres de control, UTF-8 roto, sin herramienta | `firmware/clawdin/tests/test_prompt_rules.cc` | fw-host |
| Los dos caminos con el director de verdad: relay (`RelayBuddyAdapter`) y BLE (`BuddyLink`), giro (`approved` o `needs_pc`), deslizar (`denied`) y el `once` bloqueado | `firmware/clawdin/tests/test_prompt_rules.cc` | fw-host |
| El simulador de Claude Desktop contra el núcleo BLE: los mismos casos, y el límite igual al del firmware | `tools/ble/tests/test_sim_against_firmware.py` | ble |
| El hook de la PC con el mismo criterio | `tools/relay/tests/test_hook.py` | relay |
| El aviso: bolsillo y brillo 0, de día (pip) y de noche (sin), charla, BLE, pantalla prendida, aprobar/rechazar/BOOT/30 s/resuelto en la compu y vuelve a apagarse, avisos de una sola vía, un pip cada 5 s, sacarlo del bolsillo | `firmware/clawdin/tests/test_pocket_alert.cc` | fw-host |
| La placa con `PlaySound`, `Schedule` y `Lang::Sounds::OGG_POPUP` contra los headers de xiaozhi | `firmware/clawdin/tests/check_esp_sources.py` | fw-esp |

## Probar con la placa

- [ ] **Pip en el bolsillo, de día.** Clawdin boca abajo hasta que se apague la pantalla; desde la compu (lejos del mouse) un permiso seguro y corto. Que suene el pip una sola vez, al volumen del aparato, y que la pantalla se prenda con el pedido. Que el audio siga bien después (hablarle).
- [ ] **Decidir:** rechazar con BOOT 1 s sin sacarlo del bolsillo: que se vea `denegado` y la pantalla se vuelva a apagar. Sacarlo, mirarlo y aprobar con el giro: que al ponerlo boca arriba salga del bolsillo y después de `aprobado` quede prendida. Si el acelerómetro no ve "boca arriba" al sacarlo del bolsillo (según cómo lo lleves), anotarlo: en ese caso vuelve a apagarse después de decidir.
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
