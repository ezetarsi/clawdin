// Relay settings on the device: broker, the device's own MQTT user, the
// shared HMAC key and the device id.
//
// They arrive once over USB as one line typed in Clawdin Studio's console
// (made by tools/relay/install_relay.py --device-line):
//
//   clawdin-relay-config <base64 of {"v":1,"host":...,"port":8883,"user":...,
//                                    "pass":...,"key":"<64 hex>","id":...}>
//
// and the glue stores the JSON in NVS (namespace "clawdin_relay"). Pure C++17.
#pragma once

#include <cstdint>
#include <string>

#include "relay_protocol.h"

namespace clawdin {
namespace relay {

constexpr const char kConfigCommand[] = "clawdin-relay-config";
constexpr size_t kConfigTextMax = 128;  // host, user, pass

struct RelaySettings {
    std::string host;
    int port = 8883;
    std::string user;
    std::string pass;
    std::string device_id;
    uint8_t key[kKeyBytes] = {};
};

// The JSON (as stored in NVS). On error, `error` says what is wrong (in
// Spanish, for the serial console) and never echoes a secret.
bool ParseSettingsJson(const std::string& json, RelaySettings* out, std::string* error);
// The base64 argument of the console command -> JSON (to store) + settings.
bool ParseSettingsArg(const std::string& base64, std::string* json, RelaySettings* out, std::string* error);
// For "clawdin-relay-status": host, port, user, id and the key's first
// 4 hex digits; never the password or the whole key.
std::string DescribeSettings(const RelaySettings& settings);

}  // namespace relay
}  // namespace clawdin
