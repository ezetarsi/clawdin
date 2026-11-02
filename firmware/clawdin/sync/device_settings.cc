// See device_settings.h.
#include "device_settings.h"

#include <esp_app_desc.h>
#include <esp_log.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <ssid_manager.h>

#include "application.h"
#include "audio_codec.h"
#include "board.h"
#include "clawdin_face_display.h"
#include "gesture_director.h"
#include "settings.h"
#include "studio_sync_protocol.h"

#define TAG "ClawdinSettings"

namespace clawdin {
namespace device_settings {
namespace {

constexpr const char kNamespace[] = "clawdin";

void ReadNight(int* start, int* end) {
    DirectorConfig defaults;
    Settings settings(kNamespace, false);
    *start = settings.GetInt("night_start", defaults.night_start_hour);
    *end = settings.GetInt("night_end", defaults.night_end_hour);
}

int Clamp(int value, int low, int high) { return value < low ? low : (value > high ? high : value); }

}  // namespace

void RestoreNightHours(ClawdinFaceDisplay* display) {
    int start = 0, end = 0;
    ReadNight(&start, &end);
    display->SetNightHours(start, end);
}

void SetNightHours(ClawdinFaceDisplay* display, int start_hour, int end_hour) {
    const int start = Clamp(start_hour, 0, 23);
    const int end = Clamp(end_hour, 0, 23);
    {
        Settings settings(kNamespace, true);
        settings.SetInt("night_start", start);
        settings.SetInt("night_end", end);
    }
    display->SetNightHours(start, end);
}

bool SetVolume(int volume) {
    AudioCodec* codec = Board::GetInstance().GetAudioCodec();
    if (codec == nullptr) return false;
    codec->SetOutputVolume(Clamp(volume, 0, 100));
    return true;
}

bool SetBrightness(int brightness) {
    Backlight* backlight = Board::GetInstance().GetBacklight();
    if (backlight == nullptr) return false;
    backlight->SetBrightness(static_cast<uint8_t>(Clamp(brightness, 0, 100)), true);
    return true;
}

void SetDramaMode(ClawdinFaceDisplay* display, bool drama) { display->SetDramaMode(drama); }

std::string AddWifi(const std::string& ssid, const std::string& password) {
    if (ssid.empty() || ssid.size() > studio_sync::kMaxSsidBytes) return "the network name must have 1 to 32 bytes";
    if (!password.empty() && (password.size() < 8 || password.size() > studio_sync::kMaxPasswordBytes)) {
        return "the password must have 8 to 64 characters";
    }
    SsidManager::GetInstance().AddSsid(ssid, password);
    ESP_LOGI(TAG, "WiFi network saved");
    return "";
}

std::string RemoveWifi(const std::string& ssid) {
    auto& ssid_manager = SsidManager::GetInstance();
    const auto& list = ssid_manager.GetSsidList();
    for (size_t i = 0; i < list.size(); ++i) {
        if (list[i].ssid == ssid) {
            ssid_manager.RemoveSsid(static_cast<int>(i));
            ESP_LOGI(TAG, "WiFi network removed");
            return "";
        }
    }
    return "that network is not saved";
}

std::string SettingsJson(ClawdinFaceDisplay* display) {
    int start = 0, end = 0;
    ReadNight(&start, &end);
    std::string out = "{\"version\":" + studio_sync::JsonString(esp_app_get_description()->version);
    // The model the OTA files are named after (data/bin/<board>_<version>.bin):
    // with it the server knows which update is for this board.
    out += ",\"board\":" + studio_sync::JsonString(BOARD_NAME);
    out += std::string(",\"drama_mode\":") + (display->drama_mode() ? "true" : "false");
    out += ",\"night\":{\"start_hour\":" + std::to_string(start) + ",\"end_hour\":" + std::to_string(end) + "}";
    out += ",\"wifi_saved\":[";
    bool first = true;
    for (const auto& item : SsidManager::GetInstance().GetSsidList()) {
        if (!first) out.push_back(',');
        first = false;
        out += studio_sync::JsonString(item.ssid);
    }
    out += "]}";
    return out;
}

std::string DeviceStatusJson() { return Board::GetInstance().GetDeviceStatusJson(); }

void RebootSoon() {
    auto& app = Application::GetInstance();
    app.Schedule([&app]() {
        ESP_LOGW(TAG, "Reboot requested from Clawdin Studio");
        vTaskDelay(pdMS_TO_TICKS(1000));
        app.Reboot();
    });
}

}  // namespace device_settings
}  // namespace clawdin
