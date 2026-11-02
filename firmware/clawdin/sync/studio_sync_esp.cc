// See studio_sync_esp.h.
#include "studio_sync_esp.h"

#include <esp_crt_bundle.h>
#include <esp_heap_caps.h>
#include <esp_http_client.h>
#include <esp_log.h>
#include <esp_netif.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <freertos/task.h>
#include <sdkconfig.h>

#include <cstring>
#include <string>

#include "application.h"
#include "board.h"
#include "device_settings.h"
#include "ota.h"
#include "settings.h"
#include "studio_sync_protocol.h"
#include "system_info.h"

#define TAG "ClawdinSync"

namespace clawdin {
namespace studio_sync {
namespace {

constexpr uint32_t kTaskStack = 6144;     // the TLS handshake runs here
constexpr UBaseType_t kTaskPriority = 1;  // below xiaozhi's audio and the relay
constexpr uint32_t kStackWarnBytes = 1024;
constexpr int64_t kIdleBeforePollUs = 3LL * 1000 * 1000;  // idle this long first
constexpr uint32_t kNotReadyCheckMs = 1000;
constexpr uint32_t kNoUrlRetryMs = 10 * 60 * 1000;
constexpr int kExtraTimeoutS = 10;  // over the server's hold, for the network
constexpr TickType_t kApplyTimeout = pdMS_TO_TICKS(15000);
// After asking for an update: no second TLS connection while it checks and
// downloads (the upgrade state only starts after a 3 s alert).
constexpr uint32_t kAfterUpdateMs = 60 * 1000;

bool WifiUp() {
    esp_netif_t* netif = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    if (netif == nullptr) return false;
    esp_netif_ip_info_t info = {};
    return esp_netif_get_ip_info(netif, &info) == ESP_OK && info.ip.addr != 0;
}

bool Idle() { return Application::GetInstance().GetDeviceState() == kDeviceStateIdle; }

std::string OtaUrl() {
    Settings settings("wifi", false);
    std::string url = settings.GetString("ota_url");
    return url.empty() ? std::string(CONFIG_OTA_URL) : url;
}

class Syncer {
public:
    explicit Syncer(ClawdinFaceDisplay* display) : display_(display) {
        body_ = static_cast<char*>(heap_caps_malloc(kMaxPlanBytes + 1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
        done_ = xSemaphoreCreateBinary();
    }

    void Run() {
        int64_t idle_since = 0;
        while (true) {
            ReportStack();
            if (!WifiUp() || !Idle()) {
                Disconnect();  // nothing open while xiaozhi talks or the network is down
                idle_since = 0;
                vTaskDelay(pdMS_TO_TICKS(kNotReadyCheckMs));
                continue;
            }
            const int64_t now = esp_timer_get_time();
            if (idle_since == 0) idle_since = now;
            if (now - idle_since < kIdleBeforePollUs) {
                vTaskDelay(pdMS_TO_TICKS(kNotReadyCheckMs));
                continue;
            }
            if (sync_url_.empty() && !DeriveSyncUrl(OtaUrl(), &sync_url_)) {
                ESP_LOGW(TAG, "Sin URL de sync (la URL de OTA no es de un server de Clawdin)");
                vTaskDelay(pdMS_TO_TICKS(kNoUrlRetryMs));
                continue;
            }
            if (PollOnce()) {
                backoff_ms_ = 0;
            } else {
                Disconnect();
                backoff_ms_ = NextBackoffMs(backoff_ms_);
                const uint32_t delay = BackoffDelayMs(backoff_ms_, esp_random());
                ESP_LOGI(TAG, "Espero %u s", static_cast<unsigned>(delay / 1000));
                vTaskDelay(pdMS_TO_TICKS(delay));
            }
            idle_since = 0;  // look at the state again before the next poll
        }
    }

private:
    bool Connect() {
        if (client_ != nullptr) return true;
        esp_http_client_config_t config = {};
        config.url = sync_url_.c_str();
        config.timeout_ms = 30000;
        config.keep_alive_enable = true;
        config.disable_auto_redirect = true;
        config.buffer_size = 2048;     // > 1 KB: PSRAM (CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=1024)
        config.buffer_size_tx = 1536;
        config.crt_bundle_attach = esp_crt_bundle_attach;
        config.event_handler = &Syncer::OnEvent;
        config.user_data = this;
        client_ = esp_http_client_init(&config);
        return client_ != nullptr;
    }

    void Disconnect() {
        if (client_ == nullptr) return;
        esp_http_client_cleanup(client_);
        client_ = nullptr;
    }

    void SetHeaders() {
        // The same headers as xiaozhi's websocket (WebsocketProtocol::OpenAudioChannel).
        Settings settings("websocket", false);
        std::string token = settings.GetString("token");
        if (!token.empty()) {
            if (token.find(' ') == std::string::npos) token = "Bearer " + token;
            esp_http_client_set_header(client_, "Authorization", token.c_str());
        }
        esp_http_client_set_header(client_, "Device-Id", SystemInfo::GetMacAddress().c_str());
        esp_http_client_set_header(client_, "Client-Id", Board::GetInstance().GetUuid().c_str());
    }

    // esp_http_client_perform (the documented keep-alive path) and the body,
    // through OnEvent, into the PSRAM buffer. The status, or -1 on a network error.
    int Exchange(esp_http_client_method_t method, const std::string& url, const std::string& body, int timeout_s) {
        body_len_ = 0;
        body_overflow_ = false;
        esp_http_client_set_url(client_, url.c_str());
        esp_http_client_set_method(client_, method);
        esp_http_client_set_timeout_ms(client_, timeout_s * 1000);
        SetHeaders();
        if (method == HTTP_METHOD_POST) {
            esp_http_client_set_header(client_, "Content-Type", "application/json");
            esp_http_client_set_post_field(client_, body.data(), static_cast<int>(body.size()));
        } else {
            esp_http_client_set_post_field(client_, nullptr, 0);
        }
        const esp_err_t err = esp_http_client_perform(client_);
        esp_http_client_set_post_field(client_, nullptr, 0);  // `body` goes away after this
        if (err != ESP_OK) return -1;
        return esp_http_client_get_status_code(client_);
    }

    static esp_err_t OnEvent(esp_http_client_event_t* event) {
        auto* self = static_cast<Syncer*>(event->user_data);
        if (event->event_id != HTTP_EVENT_ON_DATA || self == nullptr || self->body_ == nullptr) return ESP_OK;
        const size_t n = static_cast<size_t>(event->data_len);
        if (self->body_len_ + n > kMaxPlanBytes) {
            self->body_overflow_ = true;
            return ESP_OK;
        }
        std::memcpy(self->body_ + self->body_len_, event->data, n);
        self->body_len_ += n;
        return ESP_OK;
    }

    bool PollOnce() {
        if (!Connect()) return false;
        const int wait_s = PollWaitSeconds(esp_random());
        const int status = Exchange(HTTP_METHOD_GET, PollUrl(sync_url_, last_rev_, wait_s), "", wait_s + kExtraTimeoutS);
        if (status == 204) return true;
        if (status != 200) {
            // 404: a server without the endpoint (older Clawdin); 401: an old token
            // (the next OTA check at boot brings a new one). Either way, back off.
            if (status > 0) {
                ESP_LOGW(TAG, "El server contestó %d", status);
            } else {
                ESP_LOGW(TAG, "Sin respuesta del server");
            }
            return false;
        }
        Plan plan;
        std::string error;
        const bool parsed = !body_overflow_ && ParsePlan(body_, body_len_, &plan, &error);
        if (body_ != nullptr) std::memset(body_, 0, kMaxPlanBytes + 1);  // it may have had a WiFi password
        if (!parsed) {
            ESP_LOGW(TAG, "Plan inválido (%s)", body_overflow_ ? "muy largo" : error.c_str());
            return false;
        }
        if (!Idle()) {
            // Someone woke Clawdin meanwhile: the plan stays pending on the server.
            ESP_LOGI(TAG, "Plan %lld sin aplicar: xiaozhi no está libre", static_cast<long long>(plan.rev));
            return true;
        }
        ESP_LOGI(TAG, "Aplico el plan %lld", static_cast<long long>(plan.rev));
        Results results;
        std::string settings_json, device_json;
        if (!Apply(plan, &results, &settings_json, &device_json)) {
            ESP_LOGW(TAG, "No pude aplicar el plan a tiempo");
            return false;
        }
        for (auto& op : plan.wifi) op.password.assign(op.password.size(), '\0');
        const std::string report = BuildReport(plan, results, settings_json, device_json);
        const int posted = Exchange(HTTP_METHOD_POST, sync_url_, report, 15);
        if (posted < 200 || posted >= 300) {
            // Not acknowledged: the server sends the same plan again (it is
            // idempotent) and the reboot waits for that.
            ESP_LOGW(TAG, "El informe no llegó (%d)", posted);
            return false;
        }
        last_rev_ = plan.rev;
        if (plan.reboot) {
            Disconnect();
            device_settings::RebootSoon();
        } else if (!results.update.empty()) {
            Disconnect();  // the download wants the TLS memory
            CheckForUpdate(plan.update);
            vTaskDelay(pdMS_TO_TICKS(kAfterUpdateMs));
        }
        return true;
    }

    // What xiaozhi does at boot (Application::CheckNewVersion), on its main
    // task (like self.upgrade_firmware): ask the OTA and, if it offers a newer
    // version, download it and reboot. If not, or it fails, nothing changes
    // and the next boot tries again.
    void CheckForUpdate(const std::string& offered) {
        ESP_LOGI(TAG, "El Studio ofrece %s: pregunto al OTA", offered.c_str());
        Application::GetInstance().Schedule([]() {
            auto& app = Application::GetInstance();
            if (app.GetDeviceState() != kDeviceStateIdle) return;
            Ota ota;
            if (!ota.CheckVersion()) {
                ESP_LOGW(TAG, "No pude preguntar al OTA");
                return;
            }
            if (!ota.HasNewVersion()) {
                ESP_LOGI(TAG, "El OTA no tiene nada nuevo para esta placa");
                return;
            }
            app.UpgradeFirmware(ota.GetFirmwareUrl(), ota.GetFirmwareVersion());
        });
    }

    // Runs the plan on xiaozhi's main task (like an MCP tool) and waits for it.
    bool Apply(const Plan& plan, Results* results, std::string* settings_json, std::string* device_json) {
        xSemaphoreTake(done_, 0);
        Application::GetInstance().Schedule([this, &plan, results, settings_json, device_json]() {
            const std::string ok = "ok";
            if (plan.has_volume) {
                results->volume = device_settings::SetVolume(plan.volume) ? ok : "error: no codec";
            }
            if (plan.has_brightness) {
                results->brightness = device_settings::SetBrightness(plan.brightness) ? ok : "error: no backlight";
            }
            if (plan.has_drama) {
                device_settings::SetDramaMode(display_, plan.drama);
                results->drama = ok;
            }
            if (plan.has_night) {
                device_settings::SetNightHours(display_, plan.night_start, plan.night_end);
                results->night = ok;
            }
            for (const auto& op : plan.wifi) {
                const std::string why = op.add ? device_settings::AddWifi(op.ssid, op.password)
                                               : device_settings::RemoveWifi(op.ssid);
                results->wifi.push_back({op.id, why.empty() ? ok : "error: " + why});
            }
            if (plan.reboot) results->reboot = ok;  // it happens after the report
            if (!plan.update.empty() && !plan.reboot) results->update = plan.update;  // also after it
            *settings_json = device_settings::SettingsJson(display_);
            *device_json = device_settings::DeviceStatusJson();
            xSemaphoreGive(done_);
        });
        // The lambda captures locals by reference: wait for it no matter what
        // (the main task always runs its queue; the timeout only logs).
        if (xSemaphoreTake(done_, kApplyTimeout) == pdTRUE) return true;
        ESP_LOGW(TAG, "El task principal tarda en aplicar el plan");
        xSemaphoreTake(done_, portMAX_DELAY);
        return true;
    }

    void ReportStack() {
        const uint32_t low = uxTaskGetStackHighWaterMark(nullptr);
        if (low < kStackWarnBytes && low != stack_warned_) {
            stack_warned_ = low;
            ESP_LOGW(TAG, "Le queda poca pila: %u bytes", static_cast<unsigned>(low));
        }
    }

    ClawdinFaceDisplay* display_;
    esp_http_client_handle_t client_ = nullptr;
    std::string sync_url_;
    char* body_ = nullptr;  // kMaxPlanBytes + 1, in PSRAM
    size_t body_len_ = 0;
    bool body_overflow_ = false;
    SemaphoreHandle_t done_ = nullptr;
    int64_t last_rev_ = 0;
    uint32_t backoff_ms_ = 0;
    uint32_t stack_warned_ = 0;
};

void TaskEntry(void* arg) {
    static_cast<Syncer*>(arg)->Run();
    vTaskDelete(nullptr);
}

}  // namespace

void Start(ClawdinFaceDisplay* display) {
    static Syncer* syncer = nullptr;
    if (syncer != nullptr || display == nullptr) return;
    syncer = new Syncer(display);
    if (xTaskCreate(TaskEntry, "clawdin_sync", kTaskStack, syncer, kTaskPriority, nullptr) != pdPASS) {
        ESP_LOGE(TAG, "No pude crear la tarea del sync del Studio");
    }
}

}  // namespace studio_sync
}  // namespace clawdin
