// Clawdin's Claude Code relay over MQTT: the ESP-IDF glue (docs/relay.md).
//
// What it does on the device:
//   - reads its settings from NVS (namespace "clawdin_relay"); they are loaded
//     with the serial console command "clawdin-relay-config <base64>" (typed
//     in Clawdin Studio's console; see relay_config.h);
//   - waits for WiFi, gets UTC from NTP for the ±60 s window (xiaozhi's clock
//     is LOCAL time, so the system clock is not used or touched);
//   - connects to the broker with esp-mqtt over TLS (mqtts, ESP-IDF's
//     certificate bundle), with a signed retained presence as its last will,
//     always on ("enterarme siempre": WiFi and MQTT stay up in the pocket);
//   - runs RelayCore and feeds relay prompts through the director's normal
//     permission path (RelayBuddyAdapter -> ClawdinFaceDisplay::OnBuddy*).
//
// Hook points (the only changes outside this folder):
//   1. The board calls clawdin::relay::Start(display) once, after the display.
//   2. The board's approval callback first offers each decision to
//      clawdin_relay_on_approval_decision(); if it returns true the prompt
//      was a relay prompt ("r-...") and it does not go to the BLE layer.
//      Prompt ids starting with "r-" are the relay's namespace: the BLE
//      layer must not use them (Claude Desktop's ids never do).
// And one for the BLE layer (ble/buddy_ble.cc defines it):
//   3. bool clawdin_buddy_ble_connected(void) (weak here, false without NimBLE):
//      while it returns true the relay publishes presence {ble: true}, the PC
//      hook sends nothing and the relay ignores notices (and answers each
//      request "needs_pc" without showing it). Read from the relay task once a
//      second, from esp-mqtt's task on every event and by the adapter before
//      anything reaches the director, with the relay's lock held: it must not
//      block nor take locks (buddy_ble.cc: an atomic load).
// The console needs USB-Serial-JTAG as the PRIMARY console
// (CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y in the board's config.json): the relay
// installs the driver with a 1.5 KB receive buffer and reads it from its own
// task (clawdin_console), without echo; see StartConsole() in relay_esp.cc.
#pragma once

namespace clawdin {
class ClawdinFaceDisplay;

namespace relay {

// Starts the relay task and registers the console commands. Safe to call once
// from the board constructor (it does not block and needs no network yet).
void Start(ClawdinFaceDisplay* display);

}  // namespace relay
}  // namespace clawdin

// Hook 2: true if the prompt belonged to the relay (handled here): an "r-..."
// id while the relay is configured.
extern "C" bool clawdin_relay_on_approval_decision(const char* prompt_id, const char* outcome);

// Hook 3: defined (strong) by the BLE buddy layer; the weak default says false.
extern "C" bool clawdin_buddy_ble_connected(void);
