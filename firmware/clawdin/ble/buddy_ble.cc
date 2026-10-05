// La capa BLE de Clawdin con NimBLE. Lo que se puede probar sin radio está
// en buddy_protocol.cc (BuddyLink), byte_ring.h y notify_chunker.h; acá queda
// sólo lo que habla con ESP-IDF: el servicio Nordic UART, la seguridad, la
// publicidad, las tareas y NVS.
//
// Seguridad (lo que pide REFERENCE.md):
//   - LE Secure Connections con bonding y MITM, sin pareo "legacy"
//     (sm_sc_only), clave de 16 bytes. El aparato es DisplayOnly: inventa la
//     clave de 6 dígitos, la muestra en la pantalla y la persona la escribe
//     en la PC.
//   - RX, TX y el CCCD de TX sólo se pueden usar con el enlace cifrado y
//     autenticado. El primer acceso dispara el pareo; las reconexiones usan la
//     clave guardada (NVS, CONFIG_BT_NIMBLE_NVS_PERSIST) sin preguntar nada.
//   - {"cmd":"unpair"} borra todos los bonds (ble_store_clear).
//   - Volver a emparejar una compu que Clawdin ya conoce (la compu lo olvidó
//     por su cuenta) sólo se acepta en los primeros minutos después de
//     prender el BLE: si no, cualquiera que se haga pasar por la dirección de
//     la compu podría borrar el bond bueno sin saber la clave.
//   - Una conexión que no se cifra en 60 s se corta (hay una sola: no puede
//     quedar tomada por algo que nunca empareja).
//
// Tareas:
//   - NimBLE (host): callbacks de GAP y GATT. No toca el display ni NVS: deja
//     los bytes en un ByteRing y los eventos en una cola. Los bytes avisan
//     con un solo evento Data a la vez, así la cola queda para los eventos de
//     control (conexión, cifrado, clave, decisiones), que no se pueden perder.
//   - clawdin_ble: espera a que xiaozhi tenga el audio y el WiFi andando,
//     prende NimBLE si sobra RAM interna, y después arma las líneas, corre el
//     BuddyLink, llama al display, manda las notificaciones y guarda en NVS.
//     Se despierta con cada evento o cada 200 ms (los 30 s sin foto se miden
//     acá).
//   - La tarea de la cara llama a clawdin_on_approval_decision (fuera del
//     lock del display): sólo encola.
#include "buddy_ble.h"

#include <esp_log.h>

#include "sdkconfig.h"

#define TAG "ClawdinBle"

#if defined(CONFIG_BT_NIMBLE_ENABLED) && CONFIG_BT_NIMBLE_ENABLED && \
    !(defined(CONFIG_USE_ESP_BLUFI_WIFI_PROVISIONING) && CONFIG_USE_ESP_BLUFI_WIFI_PROVISIONING)

#include <esp_heap_caps.h>
#include <esp_random.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <sys/time.h>

#include <atomic>
#include <cstring>
#include <ctime>
#include <new>
#include <string>

#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "application.h"
#include "board.h"
#include "buddy_protocol.h"
#include "byte_ring.h"
#include "clawdin_face_display.h"
#include "notify_chunker.h"
#include "settings.h"

// Está en store/config de NimBLE pero sin header (los ejemplos de ESP-IDF
// también lo declaran así).
extern "C" void ble_store_config_init(void);

namespace clawdin {

namespace {

// El nombre lo eligió el usuario: exactamente éste, sin pedazos de la MAC.
// Claude Desktop lista los aparatos cuyo nombre empieza con "Claude".
constexpr const char* kDeviceName = "Claude Clawdin";
constexpr const char* kNvsNamespace = "clawdin_ble";
constexpr const char* kDefaultPetName = "Clawdin";

// Lo lee el relay (clawdin_buddy_ble_connected) desde su tarea, una vez por
// segundo: sólo lo escribe la tarea clawdin_ble, así que alcanza con un atómico.
std::atomic<bool> g_desktop_alive{false};

// Un turn llega hasta 4 KB; una foto con un comando largo puede ser más.
// Lo que no entra se descarta entero (LineAssembler).
constexpr size_t kLineCapacity = 8 * 1024 + 1;
constexpr uint32_t kRxRingBytes = 16 * 1024;
constexpr int kEventQueueLength = 16;
// Corre el BuddyLink, el director (PromptNeedsPc, IsDestructiveCommand) y
// snprintf: con 6 KB quedaba justo. Va en RAM interna (toca NVS).
constexpr uint32_t kWorkerStack = 8192;
constexpr UBaseType_t kWorkerPriority = 2;  // por encima de la cara (1), igual que opus_codec y activation
constexpr uint32_t kWorkerPeriodMs = 200;
constexpr uint32_t kPasskeyTimeoutMs = 90 * 1000;
constexpr uint32_t kUnencryptedTimeoutMs = 60 * 1000;  // más que los 30 s del SMP y lo que tarda escribir la clave
constexpr uint32_t kRepeatPairingWindowMs = 5 * 60 * 1000;
constexpr uint32_t kStackLogPeriodMs = 10 * 60 * 1000;
constexpr int kNotifyRetries = 50;             // de a un tick: medio segundo como mucho
constexpr TickType_t kDecisionPostWait = pdMS_TO_TICKS(20);
constexpr size_t kMaxNotifyPayload = 244;      // MTU 247 - 3

// Cuándo prender NimBLE: esp_wifi_start() tiene ESP_ERROR_CHECK, y el AFE
// (palabra de activación y proceso de voz) pide su RAM interna recién la
// primera vez que xiaozhi pasa a Idle, desde la tarea main
// (Application::HandleStateChangedEvent -> EnableWakeWordDetection ->
// InitializeAudioEngine). Si el BLE se comiera antes esa RAM, la placa
// entraría en un ciclo de reinicios o se quedaría sin palabra de activación.
// Se espera a que el aparato esté "andando" Y a que el motor de audio exista
// (IsWakeWordRunning o IsAudioProcessorRunning: los bits se prenden después
// de crear el AFE); si la placa no tiene palabra de activación, alcanza con
// kStableRunningMs andando. Tope: 45 s (sin WiFi nunca llega a Idle). Recién
// ahí se mira cuánta RAM interna queda. Los umbrales son una estimación (el
// controlador usa unos 30-40 KB internos): se calibran con la placa
// (docs/ble.md, "Probar con la placa").
constexpr uint32_t kStartLatestMs = 45 * 1000;
constexpr uint32_t kStableRunningMs = 10 * 1000;
constexpr uint32_t kStartRetryMs = 30 * 1000;
constexpr size_t kMinInternalFreeToStart = 72 * 1024;
constexpr size_t kMinInternalBlockToStart = 16 * 1024;

// Publicidad: rápida un rato (para emparejar o reconectar enseguida) y
// después lenta, para dejarle la radio al WiFi y al audio.
constexpr uint16_t kAdvFastMin = 160;          // 100 ms (unidades de 0,625 ms)
constexpr uint16_t kAdvFastMax = 240;          // 150 ms
constexpr int32_t kAdvFastDurationMs = 30 * 1000;
constexpr uint16_t kAdvSlowMin = 800;          // 500 ms
constexpr uint16_t kAdvSlowMax = 1600;         // 1 s
// Con el enlace cifrado: el tráfico son unos pocos KB cada 10 s, así que se
// pide un intervalo de conexión largo (unidades de 1,25 ms).
constexpr uint16_t kConnItvlMin = 40;          // 50 ms
constexpr uint16_t kConnItvlMax = 80;          // 100 ms
constexpr uint16_t kConnSupervisionTimeout = 400;  // 4 s (unidades de 10 ms)

// Nordic UART Service, en el orden de bytes de NimBLE (al revés).
//   servicio 6e400001-b5a3-f393-e0a9-e50e24dcca9e
//   RX       6e400002-...  (la PC escribe)
//   TX       6e400003-...  (el aparato notifica)
const ble_uuid128_t kNusService = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0, 0x93, 0xf3,
                                                   0xa3, 0xb5, 0x01, 0x00, 0x40, 0x6e);
const ble_uuid128_t kNusRx = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0, 0x93, 0xf3, 0xa3,
                                              0xb5, 0x02, 0x00, 0x40, 0x6e);
const ble_uuid128_t kNusTx = BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0, 0x93, 0xf3, 0xa3,
                                              0xb5, 0x03, 0x00, 0x40, 0x6e);

// La tabla de GATT vive para siempre (NimBLE guarda los punteros). Se llena
// en BuildGattTable() campo por campo, sin depender del orden del struct.
ble_gatt_chr_def g_characteristics[3];
ble_gatt_svc_def g_services[2];
uint16_t g_rx_handle = 0;
uint16_t g_tx_handle = 0;

enum class EventType : uint8_t { Connected, Disconnected, Encrypted, PairingFailed, Passkey, Decision, Data };

struct Event {
    EventType type = EventType::Data;
    uint32_t value = 0;
    char id[kPromptIdMax] = {};
    char outcome[16] = {};
};

struct NotifyTarget {
    uint16_t conn;
};

class BuddyBleService final : public BuddySink {
public:
    static BuddyBleService& Instance() {
        static BuddyBleService service;
        return service;
    }

    void Start(ClawdinFaceDisplay* display);
    void PostDecision(const char* prompt_id, const char* outcome);

    // ---- NimBLE (tarea del host)
    static void OnSync();
    static void OnReset(int reason);
    static void HostTask(void* arg);
    static int GapEvent(struct ble_gap_event* event, void* arg);
    static int GattAccess(uint16_t conn_handle, uint16_t attr_handle, struct ble_gatt_access_ctxt* ctxt,
                          void* arg);

    // ---- BuddySink (tarea clawdin_ble)
    void OnHeartbeat(const BuddyHeartbeat& heartbeat) override { display_->OnBuddyHeartbeat(heartbeat); }
    void OnTurnCompleted() override { display_->OnBuddyTurnCompleted(); }
    void OnTokens(uint64_t output_tokens_total) override { display_->OnBuddyTokens(output_tokens_total); }
    void OnCommandFailed() override { display_->OnBuddyCommandFailed(); }
    void OnLinkLost() override { display_->OnBuddyDisconnected(); }
    bool SendLine(const char* line, size_t len) override;
    bool SetName(const char* name) override;
    bool SetOwner(const char* owner) override;
    bool ClearBonds() override;
    bool ClockIsSet() override;
    void SetClock(int64_t local_epoch_s) override;
    void FillStatus(BuddyStatus* status) override;
    void OnStatsChanged(const BuddyStats& stats) override;

private:
    BuddyBleService() = default;

    static void BuildGattTable();
    static uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }
    static bool LinkEncrypted(uint16_t conn_handle);
    static bool NotifyChunk(void* user, const char* data, size_t n);
    void Advertise(bool fast);
    bool Post(const Event& event, TickType_t wait = 0);
    static void WorkerEntry(void* arg);
    void WorkerLoop();
    void WaitAndStartStack();
    bool StartStack();
    void WaitEvents(uint32_t wait_ms);
    void HandleEvent(const Event& event, uint32_t now);
    void HidePasskey();
    void LogResources(const char* when);

    ClawdinFaceDisplay* display_ = nullptr;
    BuddyLink* link_ = nullptr;
    ByteRing rx_;
    QueueHandle_t events_ = nullptr;
    bool started_ = false;
    uint8_t own_addr_type_ = 0;
    uint32_t stack_started_ms_ = 0;  // se escribe antes de crear la tarea del host
    TaskHandle_t host_task_ = nullptr;

    // Escritos por la tarea del host, leídos por clawdin_ble.
    std::atomic<uint16_t> conn_handle_{BLE_HS_CONN_HANDLE_NONE};
    std::atomic<bool> secure_{false};
    std::atomic<bool> subscribed_{false};
    std::atomic<uint16_t> mtu_{23};
    std::atomic<bool> data_pending_{false};  // hay un evento Data en la cola

    // Sólo clawdin_ble.
    std::string name_;
    std::string owner_;
    bool passkey_shown_ = false;
    uint32_t passkey_since_ = 0;
    uint32_t connected_since_ = 0;
    bool unencrypted_cut_ = false;
    uint32_t last_stack_log_ = 0;
    NotifyChunker chunker_;
};

// ---------------------------------------------------------------------------
// Arranque

void BuddyBleService::BuildGattTable() {
    std::memset(g_characteristics, 0, sizeof(g_characteristics));
    std::memset(g_services, 0, sizeof(g_services));

    // RX: la PC escribe (con o sin respuesta). Sólo cifrado y autenticado.
    g_characteristics[0].uuid = &kNusRx.u;
    g_characteristics[0].access_cb = GattAccess;
    g_characteristics[0].flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP | BLE_GATT_CHR_F_WRITE_ENC |
                                 BLE_GATT_CHR_F_WRITE_AUTHEN;
    g_characteristics[0].min_key_size = 16;
    g_characteristics[0].val_handle = &g_rx_handle;

    // TX: el aparato notifica. El CCCD (suscribirse) también pide cifrado y
    // autenticación: sin eso la PC no puede ni escuchar.
    g_characteristics[1].uuid = &kNusTx.u;
    g_characteristics[1].access_cb = GattAccess;
    g_characteristics[1].flags =
        BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC | BLE_GATT_CHR_F_NOTIFY_INDICATE_AUTHEN;
    g_characteristics[1].min_key_size = 16;
    g_characteristics[1].val_handle = &g_tx_handle;
    // g_characteristics[2] en cero: fin de la lista.

    g_services[0].type = BLE_GATT_SVC_TYPE_PRIMARY;
    g_services[0].uuid = &kNusService.u;
    g_services[0].characteristics = g_characteristics;
    // g_services[1] en cero: fin de la lista.
}

// Desde el constructor de la placa: sólo memoria (PSRAM), NVS y la tarea. El
// Bluetooth se prende después, desde clawdin_ble (WaitAndStartStack).
void BuddyBleService::Start(ClawdinFaceDisplay* display) {
    if (started_ || display == nullptr) return;
    started_ = true;
    display_ = display;

    // Lo grande va a la PSRAM (la RAM interna es del audio y del DMA de la cara).
    auto alloc = [](size_t bytes) -> void* {
        void* p = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        return p != nullptr ? p : heap_caps_malloc(bytes, MALLOC_CAP_8BIT);
    };
    auto* line_buf = static_cast<char*>(alloc(kLineCapacity));
    auto* ring_buf = static_cast<uint8_t*>(alloc(kRxRingBytes));
    void* link_mem = alloc(sizeof(BuddyLink));
    events_ = xQueueCreate(kEventQueueLength, sizeof(Event));
    if (line_buf == nullptr || ring_buf == nullptr || link_mem == nullptr || events_ == nullptr) {
        ESP_LOGE(TAG, "Sin memoria para la capa BLE: Clawdin sigue sin Claude Desktop");
        return;
    }
    rx_.Init(ring_buf, kRxRingBytes);
    link_ = new (link_mem) BuddyLink(this, line_buf, kLineCapacity);

    {
        Settings settings(kNvsNamespace, false);
        name_ = settings.GetString("name", kDefaultPetName);
        owner_ = settings.GetString("owner", "");
        BuddyStats stats;
        stats.approved = static_cast<uint32_t>(settings.GetInt("appr", 0));
        stats.denied = static_cast<uint32_t>(settings.GetInt("deny", 0));
        link_->RestoreStats(stats);
    }

    if (xTaskCreate(WorkerEntry, "clawdin_ble", kWorkerStack, this, kWorkerPriority, nullptr) != pdPASS) {
        ESP_LOGE(TAG, "No pude crear la tarea clawdin_ble");
    }
}

// Espera a que xiaozhi termine de arrancar (red y motor de audio) y a que
// sobre RAM interna, y recién ahí prende el controlador y NimBLE. Mientras
// tanto atiende la cola (las decisiones dan "not_connected").
void BuddyBleService::WaitAndStartStack() {
    const uint32_t since = NowMs();
    uint32_t running_since = 0;
    bool was_running = false;
    const char* why = "se cumplió el tope de espera";
    for (;;) {
        Application& app = Application::GetInstance();
        const DeviceState state = app.GetDeviceState();
        const bool running = state == kDeviceStateIdle || state == kDeviceStateConnecting ||
                             state == kDeviceStateListening || state == kDeviceStateSpeaking ||
                             state == kDeviceStateNotifying;
        if (running) {
            if (!was_running) running_since = NowMs();
            AudioService& audio = app.GetAudioService();
            if (audio.IsWakeWordRunning() || audio.IsAudioProcessorRunning()) {
                why = "el motor de audio ya está armado";
                break;
            }
            if (NowMs() - running_since >= kStableRunningMs) {
                why = "anda hace 10 s (sin palabra de activación)";
                break;
            }
        }
        was_running = running;
        if (NowMs() - since >= kStartLatestMs) break;
        WaitEvents(500);
    }
    bool warned = false;
    for (;;) {
        const size_t free_internal = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
        const size_t largest = heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
        if (!warned) {
            ESP_LOGI(TAG, "Prender el BLE (%s): RAM interna %u libres (bloque mayor %u), DMA %u (bloque mayor %u)",
                     why, static_cast<unsigned>(free_internal), static_cast<unsigned>(largest),
                     static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_DMA)),
                     static_cast<unsigned>(heap_caps_get_largest_free_block(MALLOC_CAP_DMA)));
        }
        if (free_internal >= kMinInternalFreeToStart && largest >= kMinInternalBlockToStart) {
            if (StartStack()) return;
            ESP_LOGE(TAG, "No pude prender NimBLE: Clawdin sigue sin Claude Desktop");
            for (;;) WaitEvents(60 * 1000);
        }
        if (!warned) {
            warned = true;
            ESP_LOGW(TAG,
                     "No alcanza la RAM interna para el BLE (%u libres, bloque mayor %u; hacen falta %u y %u): "
                     "Clawdin sigue sin Claude Desktop y reintenta cada %u s",
                     static_cast<unsigned>(free_internal), static_cast<unsigned>(largest),
                     static_cast<unsigned>(kMinInternalFreeToStart), static_cast<unsigned>(kMinInternalBlockToStart),
                     static_cast<unsigned>(kStartRetryMs / 1000));
        }
        WaitEvents(kStartRetryMs);
    }
}

bool BuddyBleService::StartStack() {
    const size_t internal_before = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);

    // nimble_port_init() prende también el controlador. Las claves de los
    // bonds quedan en NVS (CONFIG_BT_NIMBLE_NVS_PERSIST, en el config.json de
    // la placa); NVS ya lo inicializó app_main.
    const esp_err_t err = nimble_port_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nimble_port_init: %s", esp_err_to_name(err));
        return false;
    }

    ble_hs_cfg.reset_cb = OnReset;
    ble_hs_cfg.sync_cb = OnSync;
    ble_hs_cfg.store_status_cb = ble_store_util_status_rr;  // bonds llenos: se va el más viejo
    ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_DISP_ONLY;
    ble_hs_cfg.sm_bonding = 1;
    ble_hs_cfg.sm_mitm = 1;
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_sc_only = 1;  // nada de pareo "legacy": se rechaza sin SC
    ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;

    BuildGattTable();
    ble_svc_gap_init();
    ble_svc_gatt_init();
    int rc = ble_gatts_count_cfg(g_services);
    if (rc == 0) rc = ble_gatts_add_svcs(g_services);
    if (rc != 0) {
        ESP_LOGE(TAG, "No pude registrar el servicio Nordic UART: %d", rc);
        return false;
    }
    rc = ble_svc_gap_device_name_set(kDeviceName);
    if (rc != 0) ESP_LOGW(TAG, "No pude poner el nombre: %d", rc);
    ble_store_config_init();

    stack_started_ms_ = NowMs();
    nimble_port_freertos_init(HostTask);
    host_task_ = xTaskGetHandle("nimble_host");
    ESP_LOGI(TAG, "BLE '%s' prendido; RAM interna libre: %u -> %u bytes", kDeviceName,
             static_cast<unsigned>(internal_before),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));
    return true;
}

void BuddyBleService::HostTask(void* arg) {
    (void)arg;
    nimble_port_run();  // vuelve sólo con nimble_port_stop()
    nimble_port_freertos_deinit();
}

void BuddyBleService::OnReset(int reason) { ESP_LOGW(TAG, "El host de NimBLE se reinició (%d)", reason); }

void BuddyBleService::OnSync() {
    BuddyBleService& self = Instance();
    int rc = ble_hs_util_ensure_addr(0);
    if (rc == 0) rc = ble_hs_id_infer_auto(0, &self.own_addr_type_);
    if (rc != 0) {
        ESP_LOGE(TAG, "Sin dirección de BLE: %d", rc);
        return;
    }
    self.Advertise(/*fast=*/true);
}

// Publicidad: los flags y el UUID del servicio en el paquete, el nombre en la
// respuesta al escaneo (como el firmware de referencia: Claude Desktop escanea
// activo). Juntos no entran en 31 bytes. Rápida 30 s, después lenta.
void BuddyBleService::Advertise(bool fast) {
    if (conn_handle_.load() != BLE_HS_CONN_HANDLE_NONE) return;

    struct ble_hs_adv_fields fields;
    std::memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.uuids128 = &kNusService;
    fields.num_uuids128 = 1;
    fields.uuids128_is_complete = 1;
    int rc = ble_gap_adv_set_fields(&fields);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gap_adv_set_fields: %d", rc);
        return;
    }

    struct ble_hs_adv_fields rsp;
    std::memset(&rsp, 0, sizeof(rsp));
    rsp.name = reinterpret_cast<const uint8_t*>(kDeviceName);
    rsp.name_len = static_cast<uint8_t>(std::strlen(kDeviceName));
    rsp.name_is_complete = 1;
    rsp.tx_pwr_lvl_is_present = 1;
    rsp.tx_pwr_lvl = BLE_HS_ADV_TX_PWR_LVL_AUTO;
    rc = ble_gap_adv_rsp_set_fields(&rsp);
    if (rc != 0) {
        ESP_LOGE(TAG, "ble_gap_adv_rsp_set_fields: %d", rc);
        return;
    }

    struct ble_gap_adv_params params;
    std::memset(&params, 0, sizeof(params));
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    params.itvl_min = fast ? kAdvFastMin : kAdvSlowMin;
    params.itvl_max = fast ? kAdvFastMax : kAdvSlowMax;
    rc = ble_gap_adv_start(own_addr_type_, nullptr, fast ? kAdvFastDurationMs : BLE_HS_FOREVER, &params, GapEvent,
                           this);
    if (rc != 0 && rc != BLE_HS_EALREADY) {
        ESP_LOGE(TAG, "ble_gap_adv_start: %d", rc);
    }
}

// ---------------------------------------------------------------------------
// NimBLE: GAP y GATT (tarea del host)

bool BuddyBleService::LinkEncrypted(uint16_t conn_handle) {
    struct ble_gap_conn_desc desc;
    if (ble_gap_conn_find(conn_handle, &desc) != 0) return false;
    return desc.sec_state.encrypted && desc.sec_state.authenticated && desc.sec_state.key_size >= 16;
}

int BuddyBleService::GapEvent(struct ble_gap_event* event, void* arg) {
    auto* self = static_cast<BuddyBleService*>(arg);
    Event ev;
    switch (event->type) {
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status != 0) {
                self->Advertise(/*fast=*/true);
                return 0;
            }
            self->conn_handle_.store(event->connect.conn_handle);
            self->secure_.store(false);
            self->subscribed_.store(false);
            self->mtu_.store(23);
            ev.type = EventType::Connected;
            self->Post(ev);
            // Con un bond guardado, la PC cifra enseguida con esa clave (sin
            // preguntar); sin bond, el pareo arranca acá o en el primer acceso.
            ble_gap_security_initiate(event->connect.conn_handle);
            return 0;

        case BLE_GAP_EVENT_DISCONNECT:
            self->conn_handle_.store(BLE_HS_CONN_HANDLE_NONE);
            self->secure_.store(false);
            self->subscribed_.store(false);
            ev.type = EventType::Disconnected;
            ev.value = static_cast<uint32_t>(event->disconnect.reason);
            self->Post(ev);
            self->Advertise(/*fast=*/true);
            return 0;

        case BLE_GAP_EVENT_ADV_COMPLETE:
            // Se terminaron los 30 s de publicidad rápida (o la cortó el
            // host): sigue la lenta.
            self->Advertise(/*fast=*/false);
            return 0;

        case BLE_GAP_EVENT_ENC_CHANGE:
            if (event->enc_change.status == 0 && LinkEncrypted(event->enc_change.conn_handle)) {
                self->secure_.store(true, std::memory_order_release);
                ev.type = EventType::Encrypted;
                self->Post(ev);
                // Poco tráfico: intervalo largo, le deja la radio al WiFi.
                // Si la PC no acepta, sigue con el que eligió (no es un error).
                struct ble_gap_upd_params upd;
                std::memset(&upd, 0, sizeof(upd));
                upd.itvl_min = kConnItvlMin;
                upd.itvl_max = kConnItvlMax;
                upd.latency = 0;
                upd.supervision_timeout = kConnSupervisionTimeout;
                const int rc = ble_gap_update_params(event->enc_change.conn_handle, &upd);
                if (rc != 0) ESP_LOGW(TAG, "ble_gap_update_params: %d", rc);
            } else {
                // Clave mal escrita, pareo sin MITM o sin SC: afuera.
                ev.type = EventType::PairingFailed;
                ev.value = static_cast<uint32_t>(event->enc_change.status);
                self->Post(ev);
                ble_gap_terminate(event->enc_change.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            }
            return 0;

        case BLE_GAP_EVENT_PASSKEY_ACTION:
            if (event->passkey.params.action == BLE_SM_IOACT_DISP) {
                struct ble_sm_io io;
                std::memset(&io, 0, sizeof(io));
                io.action = BLE_SM_IOACT_DISP;
                io.passkey = esp_random() % 1000000u;
                const int rc = ble_sm_inject_io(event->passkey.conn_handle, &io);
                if (rc == 0) {
                    ev.type = EventType::Passkey;
                    ev.value = io.passkey;  // no va al log: sólo a la pantalla
                    self->Post(ev);
                } else {
                    ESP_LOGE(TAG, "ble_sm_inject_io: %d", rc);
                }
            } else {
                ESP_LOGW(TAG, "Pareo con una acción que no es mostrar la clave (%d)",
                         event->passkey.params.action);
            }
            return 0;

        case BLE_GAP_EVENT_SUBSCRIBE:
            if (event->subscribe.attr_handle == g_tx_handle) {
                self->subscribed_.store(event->subscribe.cur_notify != 0);
            }
            return 0;

        case BLE_GAP_EVENT_MTU:
            self->mtu_.store(event->mtu.value);
            return 0;

        case BLE_GAP_EVENT_REPEAT_PAIRING: {
            // La PC se olvidó del bond y el aparato todavía lo tiene. Borrar
            // el viejo antes de saber si el pareo nuevo sale bien deja que
            // cualquiera que copie la dirección de la compu lo borre sin
            // saber la clave. Por eso sólo se acepta en los primeros minutos
            // después de prender (docs/ble.md: "reiniciá Clawdin y emparejá").
            if (NowMs() - self->stack_started_ms_ > kRepeatPairingWindowMs) {
                ESP_LOGW(TAG, "Una compu conocida quiere emparejar de nuevo: reiniciá Clawdin y emparejá en "
                              "los primeros 5 minutos");
                return BLE_GAP_REPEAT_PAIRING_IGNORE;
            }
            struct ble_gap_conn_desc desc;
            if (ble_gap_conn_find(event->repeat_pairing.conn_handle, &desc) == 0) {
                ble_store_util_delete_peer(&desc.peer_id_addr);
            }
            return BLE_GAP_REPEAT_PAIRING_RETRY;
        }

        default:
            return 0;
    }
}

int BuddyBleService::GattAccess(uint16_t conn_handle, uint16_t attr_handle, struct ble_gatt_access_ctxt* ctxt,
                                void* arg) {
    (void)arg;
    BuddyBleService& self = Instance();
    if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR || attr_handle != g_rx_handle) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    // Las flags ya lo exigen; por las dudas, nada sin cifrado autenticado.
    if (!LinkEncrypted(conn_handle)) return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    // Antes de encolar los bytes: clawdin_ble lee la cola y después este
    // flag, así nunca ve bytes "sin cifrar" que llegaron cifrados.
    self.secure_.store(true, std::memory_order_release);

    // De a pedazos chicos (la pila del host es de 4 KB). Si algo no entra, la
    // cola marca un hueco y clawdin_ble tira la línea cortada: nunca se
    // pegan dos pedazos que no iban juntos.
    const uint16_t total = OS_MBUF_PKTLEN(ctxt->om);
    uint8_t buf[64];
    bool lost = false;
    for (uint16_t off = 0; off < total;) {
        const size_t left = static_cast<size_t>(total - off);
        const uint16_t n = static_cast<uint16_t>(left < sizeof(buf) ? left : sizeof(buf));
        if (os_mbuf_copydata(ctxt->om, off, n, buf) != 0) {
            self.rx_.MarkLost(left);
            lost = true;
            break;
        }
        if (!self.rx_.Write(buf, n)) {
            if (left > n) self.rx_.MarkLost(left - n);
            lost = true;
            break;
        }
        off = static_cast<uint16_t>(off + n);
    }
    if (lost) {
        ESP_LOGW(TAG, "Cola de BLE llena: se descarta la línea en curso");
    }
    // Un solo aviso pendiente a la vez: la cola de eventos queda para los de
    // control. clawdin_ble baja el flag antes de vaciar la cola de bytes.
    if (!self.data_pending_.exchange(true)) {
        Event ev;
        ev.type = EventType::Data;
        if (!self.Post(ev)) self.data_pending_.store(false);  // igual se vacía cada 200 ms
    }
    // Con respuesta, la PC se entera de que esto no llegó.
    return lost ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

// ---------------------------------------------------------------------------
// Tarea clawdin_ble

bool BuddyBleService::Post(const Event& event, TickType_t wait) {
    if (events_ == nullptr) return false;
    // La tarea de NimBLE nunca espera (wait = 0). Los Data van de a uno (ver
    // GattAccess), así que la cola casi nunca se llena; si pasa, un Data se
    // puede perder sin problema (la tarea vacía la cola de bytes cada 200 ms).
    if (xQueueSend(events_, &event, wait) == pdTRUE) return true;
    if (event.type != EventType::Data) {
        ESP_LOGW(TAG, "Cola de eventos llena: se perdió el evento %d", static_cast<int>(event.type));
    }
    return false;
}

void BuddyBleService::PostDecision(const char* prompt_id, const char* outcome) {
    if (link_ == nullptr) {
        ESP_LOGI(TAG, "Decisión sin BLE prendido: %s -> %s", prompt_id, outcome);
        return;
    }
    Event ev;
    ev.type = EventType::Decision;
    std::strncpy(ev.id, prompt_id != nullptr ? prompt_id : "", sizeof(ev.id) - 1);
    std::strncpy(ev.outcome, outcome != nullptr ? outcome : "", sizeof(ev.outcome) - 1);
    // Desde la tarea de la cara: puede esperar un poquito antes de perderla.
    Post(ev, kDecisionPostWait);
}

void BuddyBleService::WorkerEntry(void* arg) {
    static_cast<BuddyBleService*>(arg)->WorkerLoop();
    vTaskDelete(nullptr);
}

void BuddyBleService::WaitEvents(uint32_t wait_ms) {
    Event ev;
    if (xQueueReceive(events_, &ev, pdMS_TO_TICKS(wait_ms)) == pdTRUE) {
        do {
            HandleEvent(ev, NowMs());
        } while (xQueueReceive(events_, &ev, 0) == pdTRUE);
    }
}

void BuddyBleService::WorkerLoop() {
    WaitAndStartStack();
    for (;;) {
        WaitEvents(kWorkerPeriodMs);
        const uint32_t now = NowMs();
        link_->DrainRing(&rx_, &secure_, now);
        link_->Tick(now);
        g_desktop_alive.store(link_->desktop_alive());
        if (passkey_shown_ && now - passkey_since_ > kPasskeyTimeoutMs) {
            HidePasskey();  // la persona no la escribió: no queda tapando la cara
        }
        // Una sola conexión: algo que se conecta y nunca cifra no puede dejar
        // afuera a Claude Desktop.
        const uint16_t conn = conn_handle_.load();
        if (link_->connected() && !secure_.load() && !unencrypted_cut_ && conn != BLE_HS_CONN_HANDLE_NONE &&
            now - connected_since_ > kUnencryptedTimeoutMs) {
            unencrypted_cut_ = true;
            ESP_LOGW(TAG, "Conexión sin cifrar hace %u s: la corto", static_cast<unsigned>(kUnencryptedTimeoutMs / 1000));
            ble_gap_terminate(conn, BLE_ERR_REM_USER_CONN_TERM);
        }
        if (now - last_stack_log_ >= kStackLogPeriodMs) {
            last_stack_log_ = now;
            LogResources("cada 10 min");
        }
    }
}

void BuddyBleService::HandleEvent(const Event& event, uint32_t now) {
    switch (event.type) {
        case EventType::Connected:
            ESP_LOGI(TAG, "Conectado");
            link_->OnConnected(now);
            chunker_.Reset();
            connected_since_ = now;
            unencrypted_cut_ = false;
            break;
        case EventType::Disconnected:
            ESP_LOGI(TAG, "Desconectado (%u)", static_cast<unsigned>(event.value));
            link_->OnDisconnected(now);
            rx_.Clear();  // lo que quedó de esa conexión ya no tiene a quién contestar
            HidePasskey();
            break;
        case EventType::Encrypted:
            ESP_LOGI(TAG, "Enlace cifrado");
            HidePasskey();
            break;
        case EventType::PairingFailed:
            ESP_LOGW(TAG, "Falló el pareo (%u)", static_cast<unsigned>(event.value));
            HidePasskey();
            break;
        case EventType::Passkey:
            display_->ShowPairingPasskey(event.value);
            passkey_shown_ = true;
            passkey_since_ = now;
            break;
        case EventType::Decision: {
            const DecisionResult result = link_->OnApprovalDecision(event.id, event.outcome, now);
            if (result == DecisionResult::SendFailed || result == DecisionResult::NotConnected) {
                // El director ya mostró aprobado/denegado: queda en el log que
                // a la PC no le llegó (decide ella, como con no_decision).
                ESP_LOGW(TAG, "Permiso %s: %s -> %s (decide la compu)", event.id, event.outcome,
                         DecisionResultName(result));
            } else {
                ESP_LOGI(TAG, "Permiso %s: %s -> %s", event.id, event.outcome, DecisionResultName(result));
            }
            break;
        }
        case EventType::Data:
            data_pending_.store(false);  // antes de vaciar la cola de bytes
            break;
    }
}

void BuddyBleService::HidePasskey() {
    if (!passkey_shown_) return;
    passkey_shown_ = false;
    display_->HidePairingPasskey();
}

void BuddyBleService::LogResources(const char* when) {
    ESP_LOGI(TAG, "Recursos (%s): RAM interna libre %u, PSRAM libre %u, pila libre clawdin_ble %u, nimble_host %u",
             when, static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_SPIRAM)),
             static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
             static_cast<unsigned>(host_task_ != nullptr ? uxTaskGetStackHighWaterMark(host_task_) : 0));
}

// ---------------------------------------------------------------------------
// BuddySink

// Un pedazo de la línea en una notificación. Sin buffers, espera a que el
// controlador mande los anteriores (de a un tick, medio segundo como mucho).
bool BuddyBleService::NotifyChunk(void* user, const char* data, size_t n) {
    const auto* target = static_cast<const NotifyTarget*>(user);
    for (int tries = 0;; tries++) {
        struct os_mbuf* om = ble_hs_mbuf_from_flat(data, static_cast<uint16_t>(n));
        // notify_custom se queda con el mbuf, salga bien o mal.
        const int rc = om != nullptr ? ble_gatts_notify_custom(target->conn, g_tx_handle, om) : BLE_HS_ENOMEM;
        if (rc == 0) return true;
        if (rc == BLE_HS_ENOMEM && tries + 1 < kNotifyRetries) {
            vTaskDelay(1);
            continue;
        }
        ESP_LOGW(TAG, "No pude notificar (%d)", rc);
        return false;
    }
}

bool BuddyBleService::SendLine(const char* line, size_t len) {
    NotifyTarget target{conn_handle_.load()};
    if (target.conn == BLE_HS_CONN_HANDLE_NONE || !subscribed_.load()) return false;
    // Cada notificación lleva como mucho MTU - 3 bytes; la PC arma la línea.
    // Si una línea anterior quedó cortada, NotifyChunker manda antes un "\n"
    // para que la PC la tire y ésta no se le pegue.
    size_t chunk = mtu_.load() > 3 ? mtu_.load() - 3u : 20u;
    if (chunk < 20) chunk = 20;
    if (chunk > kMaxNotifyPayload) chunk = kMaxNotifyPayload;
    return chunker_.Send(line, len, chunk, NotifyChunk, &target);
}

bool BuddyBleService::SetName(const char* name) {
    name_ = name;
    Settings settings(kNvsNamespace, true);
    settings.SetString("name", name_);
    return true;
}

bool BuddyBleService::SetOwner(const char* owner) {
    owner_ = owner;
    Settings settings(kNvsNamespace, true);
    settings.SetString("owner", owner_);
    return true;
}

bool BuddyBleService::ClearBonds() {
    const int rc = ble_store_clear();
    ESP_LOGI(TAG, "Bonds borrados (%d)", rc);
    return rc == 0;
}

bool BuddyBleService::ClockIsSet() {
    const time_t t = time(nullptr);
    struct tm local = {};
    localtime_r(&t, &local);
    return local.tm_year >= 2025 - 1900;  // el mismo criterio que el display
}

void BuddyBleService::SetClock(int64_t local_epoch_s) {
    struct timeval tv = {};
    tv.tv_sec = static_cast<time_t>(local_epoch_s);
    settimeofday(&tv, nullptr);
    ESP_LOGI(TAG, "Hora puesta por Claude Desktop (el OTA todavía no la dio)");
}

void BuddyBleService::FillStatus(BuddyStatus* status) {
    status->name = name_.c_str();
    status->owner = owner_.c_str();
    int level = 0;
    bool charging = false;
    bool discharging = false;
    if (Board::GetInstance().GetBatteryLevel(level, charging, discharging)) {
        status->has_battery = true;
        status->battery_percent = level;
        status->has_usb = true;
        status->usb = charging || !discharging;  // AXP2101: sin descargar = con VBUS
    }
    status->uptime_s = static_cast<uint32_t>(esp_timer_get_time() / 1000000);
    // "heap" es la RAM interna (la que escasea; la referencia no tiene
    // PSRAM). La PSRAM y lo que les sobró a las pilas van aparte.
    status->heap_free = static_cast<uint32_t>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
    status->heap_psram = static_cast<uint32_t>(heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
    status->stack_ble = static_cast<uint32_t>(uxTaskGetStackHighWaterMark(nullptr));  // FillStatus corre en clawdin_ble
    status->stack_host = host_task_ != nullptr ? static_cast<uint32_t>(uxTaskGetStackHighWaterMark(host_task_)) : 0;
    status->level = display_->BuddyLevel();
}

void BuddyBleService::OnStatsChanged(const BuddyStats& stats) {
    Settings settings(kNvsNamespace, true);
    settings.SetInt("appr", static_cast<int32_t>(stats.approved));
    settings.SetInt("deny", static_cast<int32_t>(stats.denied));
}

}  // namespace

void StartBuddyBle(ClawdinFaceDisplay* display) { BuddyBleService::Instance().Start(display); }

}  // namespace clawdin

// La decisión del director (tarea de la cara): reemplaza la versión débil de
// la placa, que sólo la escribía en el log.
extern "C" void clawdin_on_approval_decision(const char* prompt_id, const char* outcome) {
    clawdin::BuddyBleService::Instance().PostDecision(prompt_id, outcome);
}

// Para el relay (relay_esp.h, enganche 3): reemplaza su versión débil, que
// siempre decía que no. Con Claude Desktop conectado, los permisos van por acá
// y el relay publica presencia {ble: true} para que el hook de la PC no los mande.
extern "C" bool clawdin_buddy_ble_connected(void) { return clawdin::g_desktop_alive.load(); }

#else  // sin NimBLE

namespace clawdin {

void StartBuddyBle(ClawdinFaceDisplay* display) {
    (void)display;
    ESP_LOGW(TAG, "Firmware sin NimBLE (o con BluFi): Clawdin no habla con Claude Desktop");
}

}  // namespace clawdin

#endif
