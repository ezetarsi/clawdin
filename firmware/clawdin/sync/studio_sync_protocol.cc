// See studio_sync_protocol.h.
#include "studio_sync_protocol.h"

#include <cstdio>
#include <cstring>

#include "json_lite.h"

namespace clawdin {
namespace studio_sync {
namespace {

bool ReadInt(const json::Value& object, const char* key, int64_t min, int64_t max, bool* present, int64_t* out,
             std::string* error) {
    const json::Value v = json::Get(object, key);
    *present = v.valid() && !v.is(json::Type::Null);
    if (!*present) return true;
    if (!json::AsInt64(v, out) || *out < min || *out > max) {
        *error = std::string("bad ") + key;
        return false;
    }
    return true;
}

// A string of 1..max bytes (0..max with allow_empty), without control characters.
bool ReadString(const json::Value& v, size_t max, bool allow_empty, std::string* out) {
    if (!v.is(json::Type::String)) return false;
    char buffer[kMaxPasswordBytes + 1];
    json::StringInfo info;
    if (!json::CopyString(v, buffer, sizeof(buffer), &info)) return false;
    if (info.truncated || info.has_nul || info.has_control || info.length > max) return false;
    if (info.length == 0 && !allow_empty) return false;
    // json_lite lets \t, \n and \r through; a network name or password never has them.
    for (size_t i = 0; i < info.length; ++i) {
        if (buffer[i] == '\t' || buffer[i] == '\n' || buffer[i] == '\r') return false;
    }
    out->assign(buffer, info.length);
    return true;
}

bool ParseWifi(const json::Value& array, Plan* plan, std::string* error) {
    if (!array.is(json::Type::Array)) {
        *error = "bad wifi";
        return false;
    }
    if (json::ArraySize(array) > kMaxWifiOps) {
        *error = "too many wifi ops";
        return false;
    }
    json::ArrayIter it;
    json::Value item;
    if (!json::BeginArray(array, &it)) return true;
    while (json::NextElement(&it, &item)) {
        WifiOp op;
        int64_t id = 0;
        if (!item.is(json::Type::Object) || !json::AsInt64(json::Get(item, "id"), &id) || id <= 0) {
            *error = "bad wifi id";
            return false;
        }
        op.id = id;
        const json::Value kind = json::Get(item, "op");
        if (json::StringEquals(kind, "add")) {
            op.add = true;
        } else if (!json::StringEquals(kind, "remove")) {
            *error = "bad wifi op";
            return false;
        }
        if (!ReadString(json::Get(item, "ssid"), kMaxSsidBytes, false, &op.ssid)) {
            *error = "bad ssid";
            return false;
        }
        if (op.add) {
            const json::Value password = json::Get(item, "password");
            if (password.valid() && !ReadString(password, kMaxPasswordBytes, true, &op.password)) {
                *error = "bad password";  // never the password itself
                return false;
            }
            if (!op.password.empty() && op.password.size() < 8) {
                *error = "bad password";
                return false;
            }
        }
        plan->wifi.push_back(std::move(op));
    }
    return true;
}

// "1.2" to "1.2.3.4", like the versions the Studio takes (and Ota::ParseVersion reads).
bool ValidVersion(const std::string& text) {
    if (text.empty() || text.size() > kMaxVersionBytes) return false;
    int parts = 0;
    size_t digits = 0;
    for (const char ch : text) {
        if (ch == '.') {
            if (digits == 0) return false;
            ++parts;
            digits = 0;
        } else if (ch >= '0' && ch <= '9') {
            ++digits;
        } else {
            return false;
        }
    }
    return digits > 0 && parts >= 1 && parts <= 3;
}

void AppendResult(std::string* out, bool* first, const char* key, const std::string& result) {
    if (result.empty()) return;
    if (!*first) out->push_back(',');
    *first = false;
    out->append(JsonString(key));
    out->push_back(':');
    out->append(JsonString(result));
}

// A raw JSON object as is, or null if it does not look like one.
std::string ObjectOrNull(const std::string& text) {
    json::Value root;
    if (text.empty() || !json::Parse(text.data(), text.size(), &root) || !root.is(json::Type::Object)) return "null";
    return text;
}

}  // namespace

std::string JsonString(const std::string& text) {
    std::string out;
    out.reserve(text.size() + 2);
    out.push_back('"');
    for (const char ch : text) {
        const unsigned char c = static_cast<unsigned char>(ch);
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char escaped[8];
                    std::snprintf(escaped, sizeof(escaped), "\\u%04x", c);
                    out += escaped;
                } else {
                    out.push_back(ch);
                }
        }
    }
    out.push_back('"');
    return out;
}

bool ParsePlan(const char* body, size_t len, Plan* plan, std::string* error) {
    *plan = Plan();
    error->clear();
    if (body == nullptr || len == 0 || len > kMaxPlanBytes) {
        *error = "bad size";
        return false;
    }
    json::Value root;
    if (!json::Parse(body, len, &root, 8) || !root.is(json::Type::Object)) {
        *error = "bad json";
        return false;
    }
    int64_t value = 0;
    bool present = false;
    if (!json::AsInt64(json::Get(root, "rev"), &value) || value < 0) {
        *error = "bad rev";
        return false;
    }
    plan->rev = value;
    if (!ReadInt(root, "volume", 0, 100, &present, &value, error)) return false;
    plan->has_volume = present;
    plan->volume = static_cast<int>(value);
    if (!ReadInt(root, "brightness", 0, 100, &present, &value, error)) return false;
    plan->has_brightness = present;
    plan->brightness = static_cast<int>(value);

    const json::Value drama = json::Get(root, "drama_mode");
    if (drama.valid() && !drama.is(json::Type::Null)) {
        if (!json::AsBool(drama, &plan->drama)) {
            *error = "bad drama_mode";
            return false;
        }
        plan->has_drama = true;
    }
    const json::Value night = json::Get(root, "night");
    if (night.valid() && !night.is(json::Type::Null)) {
        int64_t start = 0, end = 0;
        bool has_start = false, has_end = false;
        if (!night.is(json::Type::Object) || !ReadInt(night, "start_hour", 0, 23, &has_start, &start, error) ||
            !ReadInt(night, "end_hour", 0, 23, &has_end, &end, error) || !has_start || !has_end) {
            *error = "bad night";
            return false;
        }
        plan->has_night = true;
        plan->night_start = static_cast<int>(start);
        plan->night_end = static_cast<int>(end);
    }
    const json::Value wifi = json::Get(root, "wifi");
    if (wifi.valid() && !wifi.is(json::Type::Null) && !ParseWifi(wifi, plan, error)) return false;
    const json::Value reboot = json::Get(root, "reboot");
    if (reboot.valid() && !reboot.is(json::Type::Null) && !json::AsBool(reboot, &plan->reboot)) {
        *error = "bad reboot";
        return false;
    }
    const json::Value update = json::Get(root, "update");
    if (update.valid() && !update.is(json::Type::Null) &&
        (!ReadString(update, kMaxVersionBytes, false, &plan->update) || !ValidVersion(plan->update))) {
        plan->update.clear();
        *error = "bad update";
        return false;
    }
    return true;
}

std::string BuildReport(const Plan& plan, const Results& results, const std::string& settings_json,
                        const std::string& device_json) {
    std::string out = "{\"rev\":" + std::to_string(plan.rev) + ",\"results\":{";
    bool first = true;
    AppendResult(&out, &first, "volume", results.volume);
    AppendResult(&out, &first, "brightness", results.brightness);
    AppendResult(&out, &first, "drama_mode", results.drama);
    AppendResult(&out, &first, "night", results.night);
    out += "},\"wifi\":[";
    for (size_t i = 0; i < results.wifi.size(); ++i) {
        if (i) out.push_back(',');
        out += "{\"id\":" + std::to_string(results.wifi[i].first) + ",\"result\":" + JsonString(results.wifi[i].second) + "}";
    }
    out += "]";
    if (!results.reboot.empty()) out += ",\"reboot\":" + JsonString(results.reboot);
    if (!results.update.empty()) out += ",\"update\":" + JsonString(results.update);
    out += ",\"settings\":" + ObjectOrNull(settings_json);
    out += ",\"device\":" + ObjectOrNull(device_json);
    out += "}";
    return out;
}

bool DeriveSyncUrl(const std::string& ota_url, std::string* sync_url) {
    const char* scheme_end = nullptr;
    if (ota_url.compare(0, 8, "https://") == 0) {
        scheme_end = ota_url.c_str() + 8;
    } else if (ota_url.compare(0, 7, "http://") == 0) {
        scheme_end = ota_url.c_str() + 7;
    } else {
        return false;
    }
    const size_t host_start = static_cast<size_t>(scheme_end - ota_url.c_str());
    const size_t path = ota_url.find('/', host_start);
    if (path == std::string::npos || path == host_start) return false;
    const size_t marker = ota_url.find("/xiaozhi/ota", path);
    if (marker == std::string::npos) return false;
    *sync_url = ota_url.substr(0, marker) + "/xiaozhi/clawdin/sync";
    return true;
}

std::string PollUrl(const std::string& sync_url, int64_t rev, int wait_s) {
    return sync_url + "?rev=" + std::to_string(rev < 0 ? 0 : rev) + "&wait=" + std::to_string(wait_s);
}

int PollWaitSeconds(uint32_t random) { return 20 + static_cast<int>(random % 6); }

uint32_t NextBackoffMs(uint32_t previous_base_ms) {
    if (previous_base_ms < kFirstBackoffMs) return kFirstBackoffMs;
    if (previous_base_ms >= kMaxBackoffMs / 2) return kMaxBackoffMs;
    return previous_base_ms * 2;
}

uint32_t BackoffDelayMs(uint32_t base_ms, uint32_t random) { return base_ms + random % (base_ms / 5 + 1); }

}  // namespace studio_sync
}  // namespace clawdin
