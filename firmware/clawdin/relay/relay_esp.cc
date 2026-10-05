// ESP-IDF glue of the relay (see relay_esp.h and docs/relay.md).
#include "relay_esp.h"

#include <esp_console.h>
#include <esp_crt_bundle.h>
#include <esp_idf_version.h>
#include <esp_log.h>
#include <esp_netif.h>
#include <esp_random.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <netdb.h>
#include <nvs.h>
#include <psa/crypto.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include "clawdin_face_display.h"
#include "console_line.h"
#include "relay_buddy_adapter.h"
#include "relay_config.h"
#include "relay_core.h"

// esp-mqtt comes into xiaozhi's build through esp-ml307 (xiaozhi's own MQTT
// protocol). If a future xiaozhi drops it, the firmware still builds and the
// relay says so in the log instead of connecting.
#if __has_include(<mqtt_client.h>)
#include <mqtt_client.h>
#define CLAWDIN_RELAY_HAS_MQTT 1
#else
#define CLAWDIN_RELAY_HAS_MQTT 0
#pragma message("Clawdin relay: mqtt_client.h (esp-mqtt) not found, the relay is built without MQTT")
#endif

// The board's console (USB-Serial-JTAG as the primary one) is read by our own
// task with the driver's API, not by ESP-IDF's REPL: see StartConsole().
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG && __has_include(<driver/usb_serial_jtag.h>) && \
    __has_include(<driver/usb_serial_jtag_vfs.h>)
#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#define CLAWDIN_RELAY_OWN_CONSOLE 1
#else
#define CLAWDIN_RELAY_OWN_CONSOLE 0
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#pragma message("Clawdin relay: driver/usb_serial_jtag.h not found, the console runs on ESP-IDF's REPL")
#endif
#endif

#define TAG "ClawdinRelay"

namespace clawdin {
namespace relay {
namespace {

constexpr const char kNvsNamespace[] = "clawdin_relay";
constexpr const char kNvsKey[] = "cfg";
constexpr const char* kNtpServers[] = {"pool.ntp.org", "time.google.com", "time.cloudflare.com"};
constexpr int64_t kNtpResyncUs = 6LL * 3600 * 1000 * 1000;
constexpr uint32_t kTaskStack = 6144;
#if CLAWDIN_RELAY_HAS_MQTT
// esp-mqtt's task: below xiaozhi's audio (audio_output 4, audio_afe 3), like
// the relay task; the 30 s keepalive does not mind the latency. Its default
// (5) would let a TLS handshake (P-256 in software) stall the audio.
constexpr int kMqttTaskPriority = 2;
constexpr int kMqttTaskStack = 6144;
#endif
// Under this much free stack (bytes) the log warns: raise the stack.
constexpr uint32_t kStackWarnBytes = 1024;

// ---------------------------------------------------------------- crypto

bool PsaHmac(const uint8_t* key, size_t key_len, const uint8_t* data, size_t len, uint8_t out[32]) {
    static bool initialized = false;
    if (!initialized) {
        if (psa_crypto_init() != PSA_SUCCESS) return false;
        initialized = true;
    }
    psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_usage_flags(&attributes, PSA_KEY_USAGE_SIGN_MESSAGE);
    psa_set_key_algorithm(&attributes, PSA_ALG_HMAC(PSA_ALG_SHA_256));
    psa_set_key_type(&attributes, PSA_KEY_TYPE_HMAC);
    psa_set_key_bits(&attributes, key_len * 8);
    psa_key_id_t key_id = 0;
    psa_status_t status = psa_import_key(&attributes, key, key_len, &key_id);
    psa_reset_key_attributes(&attributes);
    if (status != PSA_SUCCESS) return false;
    size_t out_len = 0;
    status = psa_mac_compute(key_id, PSA_ALG_HMAC(PSA_ALG_SHA_256), data, len, out, 32, &out_len);
    psa_destroy_key(key_id);
    return status == PSA_SUCCESS && out_len == 32;
}

void EspRandom(uint8_t* out, size_t len) { esp_fill_random(out, len); }

// ---------------------------------------------------------------- UTC

// xiaozhi sets the system clock to LOCAL time from its OTA server (server_time
// plus timezone_offset), and the director relies on that. The relay needs UTC
// for the ±60 s window, so it keeps its own offset against esp_timer from one
// SNTP request, without touching the system clock. The request carries a
// random transmit timestamp that the server must echo as the originate
// timestamp: a forged reply from someone on the same network has to guess it.
bool QueryNtp(const char* host, int64_t* unix_s) {
    addrinfo hints = {};
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    addrinfo* res = nullptr;
    if (getaddrinfo(host, "123", &hints, &res) != 0 || res == nullptr) return false;
    const int sock = socket(res->ai_family, res->ai_socktype, 0);
    if (sock < 0) {
        freeaddrinfo(res);
        return false;
    }
    timeval tv = {};
    tv.tv_sec = 3;
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    uint8_t packet[48] = {};
    packet[0] = 0x23;  // LI 0, version 4, mode 3 (client)
    esp_fill_random(packet + 40, 8);  // transmit timestamp: a nonce, echoed back
    bool ok = false;
    if (sendto(sock, packet, sizeof(packet), 0, res->ai_addr, res->ai_addrlen) == static_cast<ssize_t>(sizeof(packet))) {
        uint8_t reply[48];
        const ssize_t n = recv(sock, reply, sizeof(reply), 0);
        // Server mode, stratum set, and our transmit timestamp as its originate.
        if (n >= 48 && (reply[0] & 0x07) == 4 && reply[1] != 0 && std::memcmp(reply + 24, packet + 40, 8) == 0) {
            const uint32_t secs = (uint32_t(reply[40]) << 24) | (uint32_t(reply[41]) << 16) |
                                  (uint32_t(reply[42]) << 8) | uint32_t(reply[43]);
            const int64_t unix_time = int64_t(secs) - 2208988800LL;  // NTP era 0 -> Unix
            if (unix_time > 1700000000LL) {
                *unix_s = unix_time;
                ok = true;
            }
        }
    }
    close(sock);
    freeaddrinfo(res);
    return ok;
}

bool WifiUp() {
    esp_netif_t* netif = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    if (netif == nullptr) return false;
    esp_netif_ip_info_t info = {};
    return esp_netif_get_ip_info(netif, &info) == ESP_OK && info.ip.addr != 0;
}

// ---------------------------------------------------------------- NVS

bool LoadSettingsJson(std::string* json) {
    nvs_handle_t handle;
    if (nvs_open(kNvsNamespace, NVS_READONLY, &handle) != ESP_OK) return false;
    size_t len = 0;
    bool ok = nvs_get_str(handle, kNvsKey, nullptr, &len) == ESP_OK && len > 1 && len < 1024;
    if (ok) {
        std::string buf(len, '\0');
        ok = nvs_get_str(handle, kNvsKey, &buf[0], &len) == ESP_OK;
        if (ok) json->assign(buf.c_str());
    }
    nvs_close(handle);
    return ok;
}

bool StoreSettingsJson(const std::string* json) {
    nvs_handle_t handle;
    if (nvs_open(kNvsNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    esp_err_t err = json != nullptr ? nvs_set_str(handle, kNvsKey, json->c_str()) : nvs_erase_key(handle, kNvsKey);
    if (json == nullptr && err == ESP_ERR_NVS_NOT_FOUND) err = ESP_OK;
    if (err == ESP_OK) err = nvs_commit(handle);
    nvs_close(handle);
    return err == ESP_OK;
}

// ---------------------------------------------------------------- runtime

class DisplayTarget : public BuddyTarget {
public:
    explicit DisplayTarget(ClawdinFaceDisplay* display) : display_(display) {}
    void Heartbeat(const BuddyHeartbeat& heartbeat) override { display_->OnBuddyHeartbeat(heartbeat); }
    void TurnCompleted() override { display_->OnBuddyTurnCompleted(); }

private:
    ClawdinFaceDisplay* display_;
};

struct Outgoing {
    std::string topic;
    std::string payload;
    bool retain;
};

struct PendingDecision {
    char prompt_id[kPromptIdMax];
    char outcome[16];
};

class Runtime {
public:
    explicit Runtime(ClawdinFaceDisplay* display)
        : target_(display),
          adapter_(&target_, [this](const std::string& topic, const std::string& payload, bool retain) {
              Publish(topic, payload, retain);
          }),
          core_(PsaHmac, EspRandom, &adapter_) {
        decisions_ = xQueueCreate(8, sizeof(PendingDecision));
        // clawdin_buddy_ble_connected() is an atomic load: it can be read
        // under mutex_. The adapter drops what would reach the director while
        // Claude Desktop is connected and the core does not know it yet.
        adapter_.SetBleProbe([] { return clawdin_buddy_ble_connected(); });
    }

    bool LoadSettings() {
        std::string json;
        if (!LoadSettingsJson(&json)) return false;
        std::string error;
        if (!ParseSettingsJson(json, &settings_, &error)) {
            ESP_LOGW(TAG, "La configuración guardada no sirve: %s", error.c_str());
            return false;
        }
        std::lock_guard<std::mutex> lock(mutex_);
        configured_ = core_.Configure(settings_.device_id, settings_.key);
        return configured_;
    }

    bool configured() const { return configured_; }

    void QueueDecision(const char* prompt_id, const char* outcome) {
        PendingDecision d = {};
        std::snprintf(d.prompt_id, sizeof(d.prompt_id), "%s", prompt_id);
        std::snprintf(d.outcome, sizeof(d.outcome), "%s", outcome != nullptr ? outcome : "");
        if (decisions_ == nullptr || xQueueSend(decisions_, &d, 0) != pdTRUE) {
            ESP_LOGW(TAG, "Cola de decisiones llena: %s se pierde (la PC pregunta sola a los 33 s)", prompt_id);
        }
    }

    int64_t UtcNow() const {
        if (!clock_ok_) return 0;
        return utc_at_boot_ + esp_timer_get_time() / 1000000;
    }

    static uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

    void PrintStatus() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!configured_) {
            std::printf("relay: sin configurar (clawdin-relay-config <línea de install_relay.py --device-line>)\n");
            return;
        }
        const RelayStats& s = core_.stats();
        std::printf("relay: %s\n", DescribeSettings(settings_).c_str());
        std::printf("relay: hora UTC %s, MQTT %s, BLE %s, permiso abierto %s\n", clock_ok_ ? "sí" : "no",
                    core_.connected() ? "conectado" : "desconectado", core_.ble() ? "sí" : "no",
                    core_.prompt_open() ? "sí" : "no");
        std::printf("relay: %u mensajes aceptados, %u rechazados (último: %s), %u decisiones\n",
                    static_cast<unsigned>(s.accepted), static_cast<unsigned>(s.rejected), ErrorName(s.last_error),
                    static_cast<unsigned>(s.decisions));
        std::printf("relay: pila libre mínima: tarea del relay %u bytes, tarea de MQTT %u bytes (0: sin medir)\n",
                    static_cast<unsigned>(relay_stack_low_.load()), static_cast<unsigned>(mqtt_stack_low_.load()));
    }

    void Run() {
        while (!WifiUp()) vTaskDelay(pdMS_TO_TICKS(1000));
        while (!SyncClock()) vTaskDelay(pdMS_TO_TICKS(30000));
        if (!StartMqtt()) return;
        int64_t last_sync_us = esp_timer_get_time();
        for (;;) {
            PendingDecision d;
            const bool got = decisions_ != nullptr && xQueueReceive(decisions_, &d, pdMS_TO_TICKS(1000)) == pdTRUE;
            // An atomic load (relay_esp.h): it does not block.
            const bool ble = clawdin_buddy_ble_connected();
            {
                std::lock_guard<std::mutex> lock(mutex_);
                // The decision first: one taken on the device just before
                // Claude Desktop connected still reaches the PC.
                if (got) core_.OnApprovalDecision(d.prompt_id, d.outcome, UtcNow());
                core_.SetBleLink(ble, UtcNow());
                core_.Tick(UtcNow(), NowMs());
            }
            FlushOutbox();
            NoteStack(&relay_stack_low_, "del relay");
            if (esp_timer_get_time() - last_sync_us > kNtpResyncUs) {
                SyncClock();  // a failure keeps the previous offset
                last_sync_us = esp_timer_get_time();
            }
        }
    }

private:
    bool SyncClock() {
        for (const char* server : kNtpServers) {
            int64_t unix_s = 0;
            if (QueryNtp(server, &unix_s)) {
                utc_at_boot_ = unix_s - esp_timer_get_time() / 1000000;
                clock_ok_ = true;
                ESP_LOGI(TAG, "Hora UTC de %s", server);
                return true;
            }
        }
        ESP_LOGW(TAG, "Sin hora UTC (NTP): el relay espera para conectarse");
        return false;
    }

    // Called by the core with mutex_ held: only collects. esp-mqtt runs its
    // event handlers holding its own API lock, and our handler takes mutex_;
    // calling esp-mqtt with mutex_ held from another task could deadlock. So
    // the messages go out in FlushOutbox(), after mutex_ is released.
    void Publish(const std::string& topic, const std::string& payload, bool retain) {
        outbox_.push_back({topic, payload, retain});
    }

    static void NoteStack(std::atomic<uint32_t>* low, const char* task) {
        // ESP-IDF's FreeRTOS counts the stack in bytes; the high-water mark is
        // already the minimum since the task started.
        const uint32_t free_bytes = static_cast<uint32_t>(uxTaskGetStackHighWaterMark(nullptr));
        const uint32_t before = low->exchange(free_bytes);
        if (free_bytes < kStackWarnBytes && (before == 0 || before >= kStackWarnBytes)) {
            ESP_LOGW(TAG, "A la tarea %s le quedan %u bytes de pila: hay que subirla", task,
                     static_cast<unsigned>(free_bytes));
        }
    }

    void FlushOutbox() {
        std::vector<Outgoing> pending;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            pending.swap(outbox_);
        }
#if CLAWDIN_RELAY_HAS_MQTT
        for (const Outgoing& m : pending) {
            if (client_ == nullptr) break;
            // enqueue: esp-mqtt sends it from its task (and keeps QoS 1
            // messages across reconnections). It does not wait for the
            // network, but it does wait for esp-mqtt's lock, which its task
            // holds while connecting (DNS, TCP and TLS): the relay task may
            // stall here a few seconds. Nothing time-critical runs on it.
            if (esp_mqtt_client_enqueue(client_, m.topic.c_str(), m.payload.data(),
                                        static_cast<int>(m.payload.size()), 1, m.retain ? 1 : 0, true) < 0) {
                ESP_LOGW(TAG, "No pude encolar el mensaje para %s", m.topic.c_str());
            }
        }
#endif
    }

#if CLAWDIN_RELAY_HAS_MQTT
    static void OnEvent(void* arg, esp_event_base_t base, int32_t event_id, void* event_data) {
        (void)base;
        static_cast<Runtime*>(arg)->HandleEvent(static_cast<esp_mqtt_event_handle_t>(event_data), event_id);
    }

    void HandleEvent(esp_mqtt_event_handle_t event, int32_t event_id) {
        NoteStack(&mqtt_stack_low_, "de MQTT");
        // The BLE link right now, not the one the relay task saw up to a
        // second ago: the presence published on connecting and a message that
        // arrives just after Claude Desktop connected must already see it.
        const bool ble = clawdin_buddy_ble_connected();
        switch (static_cast<esp_mqtt_event_id_t>(event_id)) {
            case MQTT_EVENT_CONNECTED: {
                ESP_LOGI(TAG, "Conectado al broker");
                esp_mqtt_client_subscribe_single(client_, req_topic_.c_str(), 1);
                esp_mqtt_client_subscribe_single(client_, evt_topic_.c_str(), 1);
                {
                    std::lock_guard<std::mutex> lock(mutex_);
                    core_.SetBleLink(ble, UtcNow());
                    core_.OnConnected(UtcNow());
                }
                FlushOutbox();
                break;
            }
            case MQTT_EVENT_DISCONNECTED: {
                ESP_LOGW(TAG, "Desconectado del broker (reintenta solo)");
                std::lock_guard<std::mutex> lock(mutex_);
                core_.OnDisconnected();
                break;
            }
            case MQTT_EVENT_DATA: {
                // Messages are < 1 KB and the buffer is 2 KB: a fragmented one
                // is not ours.
                if (event->current_data_offset != 0 || event->data_len != event->total_data_len ||
                    event->topic == nullptr) {
                    break;
                }
                const std::string topic(event->topic, static_cast<size_t>(event->topic_len));
                {
                    std::lock_guard<std::mutex> lock(mutex_);
                    core_.SetBleLink(ble, UtcNow());
                    core_.OnMessage(topic, event->data, static_cast<size_t>(event->data_len), UtcNow(), NowMs());
                    const RelayStats& s = core_.stats();
                    if (s.last_error != Error::None && s.rejected != logged_rejections_) {
                        logged_rejections_ = s.rejected;
                        ESP_LOGW(TAG, "Mensaje rechazado: %s", ErrorName(s.last_error));
                    }
                }
                FlushOutbox();  // a superseded request's "no_decision"
                break;
            }
            case MQTT_EVENT_ERROR:
                ESP_LOGW(TAG, "Error de MQTT");
                break;
            default:
                break;
        }
    }
#endif

    bool StartMqtt() {
#if CLAWDIN_RELAY_HAS_MQTT
        {
            std::lock_guard<std::mutex> lock(mutex_);
            presence_topic_ = core_.topic(MsgType::Presence);
            req_topic_ = core_.topic(MsgType::Req);
            evt_topic_ = core_.topic(MsgType::Evt);
            will_ = core_.PresencePayload(false, UtcNow());
        }
        client_id_ = "clawdin-dev-" + settings_.device_id;
        esp_mqtt_client_config_t cfg = {};
        cfg.broker.address.hostname = settings_.host.c_str();
        cfg.broker.address.port = static_cast<uint32_t>(settings_.port);
        cfg.broker.address.transport = MQTT_TRANSPORT_OVER_SSL;
        cfg.broker.verification.crt_bundle_attach = esp_crt_bundle_attach;
        cfg.credentials.username = settings_.user.c_str();
        cfg.credentials.client_id = client_id_.c_str();
        cfg.credentials.authentication.password = settings_.pass.c_str();
        cfg.session.keepalive = 30;
        cfg.session.last_will.topic = presence_topic_.c_str();
        cfg.session.last_will.msg = will_.c_str();
        cfg.session.last_will.msg_len = static_cast<int>(will_.size());
        cfg.session.last_will.qos = 1;
        cfg.session.last_will.retain = 1;
        cfg.network.reconnect_timeout_ms = 10000;
        cfg.buffer.size = 2048;
        cfg.task.priority = kMqttTaskPriority;
        cfg.task.stack_size = kMqttTaskStack;
        client_ = esp_mqtt_client_init(&cfg);
        if (client_ == nullptr) {
            ESP_LOGE(TAG, "esp_mqtt_client_init falló");
            return false;
        }
        esp_mqtt_client_register_event(client_, MQTT_EVENT_ANY, &Runtime::OnEvent, this);
        if (esp_mqtt_client_start(client_) != ESP_OK) {
            ESP_LOGE(TAG, "esp_mqtt_client_start falló");
            return false;
        }
        ESP_LOGI(TAG, "Conectando a %s:%d como %s", settings_.host.c_str(), settings_.port, settings_.user.c_str());
        return true;
#else
        ESP_LOGE(TAG, "Este firmware se compiló sin esp-mqtt: el relay no puede conectarse");
        return false;
#endif
    }

    DisplayTarget target_;
    RelayBuddyAdapter adapter_;
    RelayCore core_;
    std::mutex mutex_;
    std::vector<Outgoing> outbox_;  // guarded by mutex_
    RelaySettings settings_;
    std::atomic<bool> configured_{false};
    QueueHandle_t decisions_ = nullptr;
    std::atomic<bool> clock_ok_{false};
    std::atomic<int64_t> utc_at_boot_{0};
    std::atomic<uint32_t> relay_stack_low_{0};
    std::atomic<uint32_t> mqtt_stack_low_{0};
#if CLAWDIN_RELAY_HAS_MQTT
    uint32_t logged_rejections_ = 0;
    // esp-mqtt keeps pointers to these strings: they live as long as the client.
    std::string presence_topic_;
    std::string req_topic_;
    std::string evt_topic_;
    std::string will_;
    std::string client_id_;
    esp_mqtt_client_handle_t client_ = nullptr;
#endif
};

Runtime* g_runtime = nullptr;

// ---------------------------------------------------------------- consola

void RestartSoon() {
    std::printf("relay: reiniciando para aplicarla...\n");
    std::fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
}

int CmdConfig(int argc, char** argv) {
    if (argc != 2) {
        std::printf("relay: uso: %s <la línea que da install_relay.py --device-line>\n", kConfigCommand);
        return 1;
    }
    // The Studio ends the line with \r\n; depending on the console's line
    // ending setting a \r may stay in the argument.
    std::string arg(argv[1]);
    while (!arg.empty() && (arg.back() == '\r' || arg.back() == '\n')) arg.pop_back();
    std::string json;
    RelaySettings settings;
    std::string error;
    if (!ParseSettingsArg(arg, &json, &settings, &error)) {
        std::printf("relay: no la guardé: %s\n", error.c_str());
        return 1;
    }
    if (!StoreSettingsJson(&json)) {
        std::printf("relay: no pude guardarla en la memoria (NVS)\n");
        return 1;
    }
    std::printf("relay: configuración guardada (%s)\n", DescribeSettings(settings).c_str());
    RestartSoon();
    return 0;
}

int CmdClear(int argc, char** argv) {
    (void)argc;
    (void)argv;
    if (!StoreSettingsJson(nullptr)) {
        std::printf("relay: no pude borrar la configuración\n");
        return 1;
    }
    std::printf("relay: configuración borrada\n");
    RestartSoon();
    return 0;
}

int CmdStatus(int argc, char** argv) {
    (void)argc;
    (void)argv;
    if (g_runtime == nullptr) {
        std::printf("relay: no arrancó\n");
        return 1;
    }
    g_runtime->PrintStatus();
    return 0;
}

void RegisterCommand(const char* name, const char* help, esp_console_cmd_func_t fn) {
    esp_console_cmd_t cmd = {};
    cmd.command = name;
    cmd.help = help;
    cmd.hint = nullptr;
    cmd.func = fn;
    cmd.argtable = nullptr;
    const esp_err_t err = esp_console_cmd_register(&cmd);
    if (err != ESP_OK) ESP_LOGW(TAG, "No pude registrar el comando %s: %s", name, esp_err_to_name(err));
}

void RegisterCommands() {
    RegisterCommand(kConfigCommand, "Configura el relay de Claude Code (la línea de install_relay.py --device-line)",
                    CmdConfig);
    RegisterCommand("clawdin-relay-estado", "Estado del relay de Claude Code (sin claves)", CmdStatus);
    RegisterCommand("clawdin-relay-borrar", "Borra la configuración del relay de Claude Code", CmdClear);
}

constexpr size_t kConsoleLineMax = 1024;

#if CLAWDIN_RELAY_OWN_CONSOLE
// Why not ESP-IDF's REPL on USB-Serial-JTAG: it installs the driver with a
// 256-byte receive ring whose ISR drops what does not fit (the host gets no
// NAK), and linenoise in "dumb" mode (the Studio does not answer its ESC[5n
// probe) reads one byte at a time with an echo and an fsync per byte. The
// Studio writes the ~300-byte configuration line in one go, so it arrived cut
// ("no es base64 válido"); the echo sent the key back, and the probe held up
// every boot for 500 ms. Here: a 1.5 KB ring (the longest line, 1024, plus
// \r\n fits whole), our own task reading lines without echo, and
// esp_console_run for the commands.
constexpr uint32_t kConsoleRxBuffer = 1536;
constexpr uint32_t kConsoleTxBuffer = 256;  // ESP-IDF's default
// Runs the commands (NVS writes): internal RAM, like ESP-IDF's REPL task.
constexpr uint32_t kConsoleStack = 4096;

void RunConsoleLine(const std::string& line) {
    int ret = 0;
    const esp_err_t err = esp_console_run(line.c_str(), &ret);
    if (err == ESP_ERR_NOT_FOUND) {
        // Only the command's name: the rest may carry secrets.
        const size_t name_len = std::min<size_t>(line.find(' '), 40);
        std::printf("consola: no conozco el comando %.*s\n", static_cast<int>(name_len), line.c_str());
    } else if (err != ESP_OK && err != ESP_ERR_INVALID_ARG) {
        std::printf("consola: no pude correrlo (%s)\n", esp_err_to_name(err));
    }
    std::fflush(stdout);
}

void ConsoleTask(void* arg) {
    (void)arg;
    ConsoleLineReader reader(kConsoleLineMax);
    uint8_t chunk[64];
    for (;;) {
        const int n = usb_serial_jtag_read_bytes(chunk, sizeof(chunk), portMAX_DELAY);
        for (int i = 0; i < n; i++) {
            switch (reader.Feed(static_cast<char>(chunk[i]))) {
                case ConsoleLineReader::Result::Line:
                    RunConsoleLine(reader.line());
                    reader.Wipe();
                    break;
                case ConsoleLineReader::Result::TooLong:
                    std::printf("consola: la línea tiene más de %u caracteres: no la usé\n",
                                static_cast<unsigned>(kConsoleLineMax));
                    std::fflush(stdout);
                    break;
                case ConsoleLineReader::Result::None:
                    break;
            }
        }
        std::memset(chunk, 0, sizeof(chunk));
    }
}

void StartConsole() {
    esp_console_config_t config = ESP_CONSOLE_CONFIG_DEFAULT();
    config.max_cmdline_length = kConsoleLineMax + 1;
    config.max_cmdline_args = 8;
    const esp_err_t err = esp_console_init(&config);
    if (err != ESP_OK) {
        // ESP_ERR_INVALID_STATE: someone else runs a console; it gets our commands.
        ESP_LOGW(TAG, "La consola ya estaba iniciada (%s): sólo agrego los comandos", esp_err_to_name(err));
        RegisterCommands();
        return;
    }
    RegisterCommands();
    if (usb_serial_jtag_is_driver_installed()) {
        ESP_LOGW(TAG, "Otro ya instaló el driver de USB-Serial-JTAG: la consola del relay no lee");
        return;
    }
    // Drain what the console wrote without the driver before switching.
    std::fflush(stdout);
    fsync(fileno(stdout));
    usb_serial_jtag_driver_config_t usj = {};
    usj.tx_buffer_size = kConsoleTxBuffer;
    usj.rx_buffer_size = kConsoleRxBuffer;
    const esp_err_t install = usb_serial_jtag_driver_install(&usj);
    if (install != ESP_OK) {
        ESP_LOGW(TAG, "No pude instalar el driver de USB-Serial-JTAG (%s): la consola no lee",
                 esp_err_to_name(install));
        return;
    }
    // stdout (logs, printf) through the driver too, like ESP-IDF's REPL does:
    // without a PC on the USB-C it drops the bytes after 50 ms, it does not block.
    usb_serial_jtag_vfs_use_driver();
    if (xTaskCreate(ConsoleTask, "clawdin_console", kConsoleStack, nullptr, 2, nullptr) != pdPASS) {
        ESP_LOGW(TAG, "No pude crear la tarea de la consola");
    }
}

#else  // ESP-IDF's REPL: a UART console, or USB-Serial-JTAG without the driver's headers

// A REPL on the PRIMARY console port: the Studio's console writes one line
// and gets the answer. ESP-IDF only reads input on USB-Serial-JTAG when it is
// the primary console (as secondary it is output only). With none, there is
// no REPL. If someone else already started the console, only the commands are
// added to it.
void StartConsole() {
    esp_console_repl_t* repl = nullptr;
    esp_console_repl_config_t repl_config = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    repl_config.max_cmdline_length = kConsoleLineMax;
    repl_config.prompt = "clawdin>";
    repl_config.max_history_len = 0;  // the configuration line has secrets: no history
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG && ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 1, 0)
    // 6.1 keeps esp_console_new_repl_usb_serial_jtag only as a shim to be
    // removed (IDF-14810) that calls this one.
    const esp_err_t err = esp_console_new_repl_stdio(&repl_config, &repl);
#elif CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    esp_console_dev_usb_serial_jtag_config_t hw_config = ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
    const esp_err_t err = esp_console_new_repl_usb_serial_jtag(&hw_config, &repl_config, &repl);
#elif CONFIG_ESP_CONSOLE_UART_DEFAULT || CONFIG_ESP_CONSOLE_UART_CUSTOM
    esp_console_dev_uart_config_t hw_config = ESP_CONSOLE_DEV_UART_CONFIG_DEFAULT();
    const esp_err_t err = esp_console_new_repl_uart(&hw_config, &repl_config, &repl);
#else
    (void)repl_config;
    const esp_err_t err = ESP_ERR_NOT_SUPPORTED;
    ESP_LOGW(TAG, "Sin consola que lea: falta CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y en el config.json de la placa");
#endif
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "Consola ya iniciada o sin puerto (%s): sólo agrego los comandos", esp_err_to_name(err));
        repl = nullptr;
    }
    RegisterCommands();
    if (repl != nullptr && esp_console_start_repl(repl) != ESP_OK) {
        ESP_LOGW(TAG, "No pude arrancar la consola");
    }
}

#endif  // CLAWDIN_RELAY_OWN_CONSOLE

void TaskEntry(void* arg) {
    static_cast<Runtime*>(arg)->Run();
    vTaskDelete(nullptr);
}

}  // namespace

void Start(ClawdinFaceDisplay* display) {
    if (g_runtime != nullptr || display == nullptr) return;
    g_runtime = new Runtime(display);
    StartConsole();
    if (!g_runtime->LoadSettings()) {
        ESP_LOGI(TAG, "Relay sin configurar: escribí %s <línea> en la consola", kConfigCommand);
        return;
    }
    if (xTaskCreate(TaskEntry, "clawdin_relay", kTaskStack, g_runtime, 2, nullptr) != pdPASS) {
        ESP_LOGE(TAG, "No pude crear la tarea del relay");
    }
}

}  // namespace relay
}  // namespace clawdin

// The "r-" prompt ids belong to the relay only while it runs configured;
// otherwise the decision goes on to the BLE layer like any other.
extern "C" bool clawdin_relay_on_approval_decision(const char* prompt_id, const char* outcome) {
    using clawdin::relay::kPromptPrefix;
    if (prompt_id == nullptr || std::strncmp(prompt_id, kPromptPrefix, sizeof(kPromptPrefix) - 1) != 0) {
        return false;
    }
    clawdin::relay::Runtime* runtime = clawdin::relay::g_runtime;
    if (runtime == nullptr || !runtime->configured()) return false;
    runtime->QueueDecision(prompt_id, outcome);
    return true;
}

extern "C" __attribute__((weak)) bool clawdin_buddy_ble_connected(void) { return false; }
