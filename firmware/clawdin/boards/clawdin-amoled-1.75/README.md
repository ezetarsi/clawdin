# Clawdin en la Waveshare ESP32-S3-Touch-AMOLED-1.75

Variante de placa de xiaozhi-esp32 para Clawdin. Usa los mismos pines, la misma inicialización del CO5300 y del AXP2101 y el mismo códec de audio que `main/boards/waveshare/esp32-s3-touch-amoled-1.75`, pero la pantalla muestra la cara de Clawdin en lugar de la interfaz de LVGL.

| Compilación | Placa |
|---|---|
| `clawdin-amoled-1.75` | ESP32-S3-Touch-AMOLED-1.75 (con TCA9554) |
| `clawdin-amoled-1.75c` | ESP32-S3-Touch-AMOLED-1.75C (pines de la variante C). Usa este mismo código; su `config.json` está en [`../clawdin-amoled-1.75c`](../clawdin-amoled-1.75c/README.md) para que reporte su propio `BOARD_TYPE` y el OTA no mezcle las dos placas. |

Cambios respecto de la placa original:

- `ClawdinFaceDisplay` en lugar de `CustomLcdDisplay`: sin pantalla de LVGL, sin subtítulos ni emojis.
- El táctil va al director de gestos (aprobar girando por el anillo, rechazar deslizando hacia abajo, toques).
- BOOT: un toque corto abre o cierra la charla; mantenerlo 1 s rechaza el permiso pendiente. Se quitó el doble toque que cambiaba el modo AEC.
- Acelerómetro QMI8658: sacudón, levantarlo y modo bolsillo (boca abajo).
- VBUS del AXP2101: detecta el dock (`en_casa` y `upa`).
- Sin apagado automático a los 5 minutos en batería: el modo bolsillo mantiene vivas las notificaciones.
- Herramientas MCP: `self.clawdin.start_pomodoro`, `self.clawdin.stop_pomodoro`, `self.clawdin.set_drama_mode` y `self.game.start` (la viborita: ocupa toda la pantalla, se juega deslizando el dedo o diciendo "arriba", "abajo", "izquierda" o "derecha" (más lenta: la voz tarda), un toque después de perder arranca otra; la terminan BOOT, "Hola Clawdin", un permiso de Claude Code o un rato sin jugar; el récord queda guardado).
- Herramientas "sólo del usuario" para Clawdin Studio: `self.clawdin.get_settings`, `self.clawdin.set_night_hours`, `self.clawdin.wifi_add` y `self.clawdin.wifi_remove` (ver `firmware/clawdin/README.md`, "Herramientas MCP nuevas"), y el long-poll del Studio (`clawdin::studio_sync::Start`, ver "Lo del Studio al toque").
- BLE "Claude Clawdin" con Claude Desktop (`ble/`, [docs/ble.md](../../../../docs/ble.md)): la placa lo arranca con `StartBuddyBle`, y su `config.json` prende Bluetooth con NimBLE.
- Relay de Claude Code por MQTT (`relay/`, [docs/relay.md](../../../../docs/relay.md)): la placa lo arranca con `clawdin::relay::Start` y le ofrece primero cada decisión de un permiso `r-...`.
- Consola primaria por USB-Serial-JTAG (`CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`; en el S3 de fábrica es la UART y el USB-C sólo escribe): el USB-C lee comandos, como la línea del relay.

Ajustes en `config.h`: `CLAWDIN_DISPLAY_FPS` (30 por defecto), `CLAWDIN_IMU_SCREEN_UP_SIGN` (signo del eje Z con la pantalla hacia arriba; hay que verificarlo en la placa real) y `CLAWDIN_BUDDY_BLE` (1; en 0 no prende el BLE con Claude Desktop).

Instrucciones de instalación y compilación: `firmware/clawdin/README.md`.
