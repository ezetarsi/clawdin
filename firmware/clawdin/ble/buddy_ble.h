// La capa BLE de Clawdin: habla el protocolo "Hardware Buddy" de Claude
// Desktop (Developer -> Open Hardware Buddy) por el servicio Nordic UART, con
// NimBLE. Ver docs/ble.md.
//
//   Claude Desktop ──BLE "Claude Clawdin" (LE Secure Connections + bonding)──▶
//     tarea de NimBLE ─▶ ByteRing ─▶ tarea clawdin_ble ─▶ BuddyLink ─▶ ClawdinFaceDisplay
//     tarea de la cara ─▶ clawdin_on_approval_decision ─▶ cola ─▶ BuddyLink ─▶ notificación
//
// Depende de ESP-IDF. Sin CONFIG_BT_NIMBLE_ENABLED (o con el aprovisionamiento
// de WiFi por BluFi, que usa el mismo stack) StartBuddyBle() sólo deja una
// línea en el log y el firmware sigue como antes.
#pragma once

namespace clawdin {

class ClawdinFaceDisplay;

// Prepara el BLE. Una sola vez, desde el constructor de la placa, después de
// crear el display (NVS ya está inicializado en app_main). Acá sólo se
// reservan los buffers (PSRAM) y se crea la tarea clawdin_ble: el
// controlador y NimBLE se prenden después, cuando xiaozhi ya tiene el audio y
// el WiFi andando (o a los 45 s, si no hay WiFi) y sólo si sobra RAM interna.
void StartBuddyBle(ClawdinFaceDisplay* display);

}  // namespace clawdin
