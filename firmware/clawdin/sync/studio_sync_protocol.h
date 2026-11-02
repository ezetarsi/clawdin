// Clawdin Studio -> Clawdin while it is online: the portable part of the
// long-poll (C++17, no ESP-IDF; the host tests cover all of it).
//
// While xiaozhi is idle with WiFi up, the board asks the server
//
//     GET <sync url>?rev=<last applied revision>&wait=<seconds>
//
// with the websocket's headers (Authorization, Device-Id, Client-Id). The
// server (server/clawdin/device_sync/http_sync.py) holds it up to `wait`
// seconds and answers 204 (nothing pending) or 200 with a plan:
//
//     {"rev": 1730000000123,
//      "volume": 40, "brightness": 80, "drama_mode": true,
//      "night": {"start_hour": 22, "end_hour": 7},
//      "wifi": [{"id": 1730000000100, "op": "add", "ssid": "Casa", "password": "..."},
//               {"id": 1730000000101, "op": "remove", "ssid": "Vieja"}],
//      "reboot": true, "update": "0.0.0.41"}
//
// Every key but "rev" is optional. "update" is the firmware version the
// Studio offers by OTA, newer than the board's: the board asks xiaozhi's OTA
// right away (the same check as at boot) instead of waiting for a reboot. The
// board applies it (reboot and update last) and POSTs the report to the same URL:
//
//     {"rev": ..., "results": {"volume": "ok", "night": "error: ..."},
//      "wifi": [{"id": ..., "result": "ok"}], "reboot": "ok", "update": "0.0.0.41",
//      "settings": {self.clawdin.get_settings}, "device": {self.get_device_status}}
//
// The report never carries a password (only the ids of the operations).
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace clawdin {
namespace studio_sync {

constexpr size_t kMaxWifiOps = 10;
constexpr size_t kMaxSsidBytes = 32;
constexpr size_t kMaxPasswordBytes = 64;
constexpr size_t kMaxPlanBytes = 4096;
constexpr size_t kMaxVersionBytes = 32;

struct WifiOp {
    int64_t id = 0;
    bool add = false;  // false: remove
    std::string ssid;
    std::string password;  // only for add; never logged or reported
};

struct Plan {
    int64_t rev = 0;
    bool has_volume = false;
    int volume = 0;
    bool has_brightness = false;
    int brightness = 0;
    bool has_drama = false;
    bool drama = false;
    bool has_night = false;
    int night_start = 0;
    int night_end = 0;
    std::vector<WifiOp> wifi;
    bool reboot = false;
    std::string update;  // a version ("0.0.0.41"), or empty

    bool empty() const {
        return !has_volume && !has_brightness && !has_drama && !has_night && wifi.empty() && !reboot &&
               update.empty();
    }
};

// Parses a 200 body. false (with a short reason, never the body) if it is not
// a valid plan: bad JSON, out-of-range values, too many or malformed WiFi
// operations, an update that is not a version. A plan with unknown keys is fine (a newer server).
bool ParsePlan(const char* body, size_t len, Plan* plan, std::string* error);

// What happened with each part of the plan: "ok" or "error: <why>"; `update`
// is the version the board goes to look for (empty: it did not).
struct Results {
    std::string volume, brightness, drama, night, reboot, update;
    std::vector<std::pair<int64_t, std::string>> wifi;  // id -> result
};

// The POST body. `settings_json` and `device_json` are complete JSON objects
// (self.clawdin.get_settings and self.get_device_status); anything else (empty,
// not an object) goes as null.
std::string BuildReport(const Plan& plan, const Results& results, const std::string& settings_json,
                        const std::string& device_json);

// The sync URL from the OTA URL (CONFIG_OTA_URL or the one stored in NVS):
// "https://host[:port]/xiaozhi/ota/" -> "https://host[:port]/xiaozhi/clawdin/sync".
// false if it is not http(s) or has no "/xiaozhi/ota" in its path.
bool DeriveSyncUrl(const std::string& ota_url, std::string* sync_url);

// "<sync url>?rev=<rev>&wait=<seconds>".
std::string PollUrl(const std::string& sync_url, int64_t rev, int wait_s);

// How long the server may hold the request: 20 to 25 s, from a random number,
// so many boards do not line up.
int PollWaitSeconds(uint32_t random);

// Back-off after an error (network, 404 from an old server, 401, bad plan):
// the base doubles from 5 s up to 5 minutes (0 = no error yet), and each wait
// adds up to 20 % of jitter on top of the base.
uint32_t NextBackoffMs(uint32_t previous_base_ms);
uint32_t BackoffDelayMs(uint32_t base_ms, uint32_t random);
constexpr uint32_t kFirstBackoffMs = 5000;
constexpr uint32_t kMaxBackoffMs = 5 * 60 * 1000;

// JSON string escaping (quotes included), for the report.
std::string JsonString(const std::string& text);

}  // namespace studio_sync
}  // namespace clawdin
