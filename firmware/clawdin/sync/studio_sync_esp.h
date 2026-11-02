// Clawdin Studio -> Clawdin right away while it is online: the ESP-IDF side
// of the long-poll (protocol in studio_sync_protocol.h, server in
// server/clawdin/device_sync/http_sync.py).
//
// A low-priority task that only works while xiaozhi is idle with WiFi up
// (never while talking, listening, connecting, upgrading or in WiFi config;
// the server also lets go of the poll as soon as the voice websocket opens).
// It asks the server with the websocket's token and ids, holds one
// keep-alive HTTPS connection (esp_http_client; its buffers and mbedTLS's go
// to PSRAM with xiaozhi's sdkconfig), applies what comes back on xiaozhi's
// main task through device_settings.h (the same code the MCP tools run),
// reports and, if asked, reboots last (or asks xiaozhi's OTA for the version
// the Studio offers, the same check as at boot). On any error (no network, 401, 404 from
// a server without the endpoint, a bad plan) it backs off from 5 s to 5 min.
//
// The connection-time sync through MCP (device_sync's hello hook) stays: it is
// the fallback when this path is off or the server is older.
#pragma once

namespace clawdin {
class ClawdinFaceDisplay;

namespace studio_sync {

// Starts the task. Call once from the board, after the display.
void Start(ClawdinFaceDisplay* display);

}  // namespace studio_sync
}  // namespace clawdin
