// La capa BLE de Clawdin con NimBLE. Lo que se puede probar sin radio está
// en buddy_protocol.cc (BuddyLink); acá queda sólo lo que habla con ESP-IDF:
// el servicio Nordic UART, la seguridad, la publicidad, las tareas y NVS.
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
//
// Tareas:
//   - NimBLE (host): callbacks de GAP y GATT. No toca el display ni NVS: deja
//     los bytes en un ByteRing y los eventos en una cola.
//   - clawdin_ble: arma las líneas, corre el BuddyLink, llama al display,
//     manda las notificaciones y guarda en NVS. Se despierta con cada evento
//     o cada 200 ms (los 30 s sin foto se miden acá).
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

#include "board.h"
#include "buddy_protocol.h"
#include "byte_ring.h"
#include "clawdin_face_display.h"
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

// Un turn llega hasta 4 KB; una foto con un comando largo puede ser más.
// Lo que no entra se descarta entero (LineAssembler).
constexpr size_t kLineCapacity = 8 * 1024 + 1;
constexpr uint32_t kRxRingBytes = 16 * 1024;
constexpr int kEventQueueLength = 16;
constexpr uint32_t kWorkerStack = 6144;
constexpr UBaseType_t kWorkerPriority = 2;  // por encima de la cara (1), por debajo del audio
constexpr uint32_t kWorkerPeriodMs = 200;
constexpr uint32_t kPasskeyTimeoutMs = 90 * 1000;
constexpr int kNotifyRetries = 50;             // de a un tick: medio segundo como mucho
constexpr uint16_t kAdvIntervalMin = 160;      // 100 ms (unidades de 0,625 ms)
constexpr uint16_t kAdvIntervalMax = 240;      // 150 ms
constexpr size_t kMaxNotifyPayload = 244;      // MTU 247 - 3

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
    void Advertise();
    void Post(const Event& event);
    static void WorkerEntry(void* arg);
    void WorkerLoop();
    void HandleEvent(const Event& event, uint32_t now);
    void DrainRx(uint32_t now);
    void HidePasskey();

    ClawdinFaceDisplay* display_ = nullptr;
    BuddyLink* link_ = nullptr;
    ByteRing rx_;
    QueueHandle_t events_ = nullptr;
    bool started_ = false;
    uint8_t own_addr_type_ = 0;

    // Escritos por la tarea del host, leídos por clawdin_ble.
    std::atomic<uint16_t> conn_handle_{BLE_HS_CONN_HANDLE_NONE};
    std::atomic<bool> secure_{false};
    std::atomic<bool> subscribed_{false};
    std::atomic<uint16_t> mtu_{23};

    // Sólo clawdin_ble.
    std::string name_;
    std::string owner_;
    bool passkey_shown_ = false;
    uint32_t passkey_since_ = 0;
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

void BuddyBleService::Start(ClawdinFaceDisplay* display) {
    if (started_ || display == nullptr) return;
    started_ = true;
    display_ = display;
    const size_t internal_before = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);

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

    // nimble_port_init() prende también el controlador. Las claves de los
    // bonds quedan en NVS (CONFIG_BT_NIMBLE_NVS_PERSIST, en el config.json de
    // la placa); NVS ya lo inicializó app_main.
    const esp_err_t err = nimble_port_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nimble_port_init: %s", esp_err_to_name(err));
        return;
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
        return;
    }
    rc = ble_svc_gap_device_name_set(kDeviceName);
    if (rc != 0) ESP_LOGW(TAG, "No pude poner el nombre: %d", rc);
    ble_store_config_init();

    if (xTaskCreate(WorkerEntry, "clawdin_ble", kWorkerStack, this, kWorkerPriority, nullptr) != pdPASS) {
        ESP_LOGE(TAG, "No pude crear la tarea clawdin_ble");
        return;
    }
    nimble_port_freertos_init(HostTask);
    ESP_LOGI(TAG, "BLE '%s' prendido; RAM interna libre: %u -> %u bytes", kDeviceName,
             static_cast<unsigned>(internal_before),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));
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
    self.Advertise();
}

// Publicidad: los flags y el UUID del servicio en el paquete, el nombre en la
// respuesta al escaneo (como el firmware de referencia: Claude Desktop escanea
// activo). Juntos no entran en 31 bytes.
void BuddyBleService::Advertise() {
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
    params.itvl_min = kAdvIntervalMin;
    params.itvl_max = kAdvIntervalMax;
    rc = ble_gap_adv_start(own_addr_type_, nullptr, BLE_HS_FOREVER, &params, GapEvent, this);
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
                self->Advertise();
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
            self->Advertise();
            return 0;

        case BLE_GAP_EVENT_ADV_COMPLETE:
            self->Advertise();
            return 0;

        case BLE_GAP_EVENT_ENC_CHANGE:
            if (event->enc_change.status == 0 && LinkEncrypted(event->enc_change.conn_handle)) {
                self->secure_.store(true, std::memory_order_release);
                ev.type = EventType::Encrypted;
                self->Post(ev);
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
            // La PC se olvidó del bond (Forget) y el aparato todavía lo tiene:
            // se borra el viejo y se empareja de nuevo, con clave nueva en la
            // pantalla.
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

    uint8_t buf[512];
    uint16_t len = 0;
    if (ble_hs_mbuf_to_flat(ctxt->om, buf, sizeof(buf), &len) != 0) return BLE_ATT_ERR_UNLIKELY;
    if (!self.rx_.Write(buf, len)) {
        ESP_LOGW(TAG, "Cola de BLE llena: se perdieron %u bytes", static_cast<unsigned>(len));
    }
    Event ev;
    ev.type = EventType::Data;
    self.Post(ev);
    return 0;
}

// ---------------------------------------------------------------------------
// Tarea clawdin_ble

void BuddyBleService::Post(const Event& event) {
    if (events_ == nullptr) return;
    // Nunca bloquea: la tarea de NimBLE y la de la cara no esperan a nadie.
    // Si la cola está llena, un Data se puede perder sin problema (la
    // tarea igual vacía la cola de bytes cada 200 ms).
    if (xQueueSend(events_, &event, 0) != pdTRUE && event.type != EventType::Data) {
        ESP_LOGW(TAG, "Cola de eventos llena: se perdió el evento %d", static_cast<int>(event.type));
    }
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
    Post(ev);
}

void BuddyBleService::WorkerEntry(void* arg) {
    static_cast<BuddyBleService*>(arg)->WorkerLoop();
    vTaskDelete(nullptr);
}

void BuddyBleService::WorkerLoop() {
    for (;;) {
        Event ev;
        if (xQueueReceive(events_, &ev, pdMS_TO_TICKS(kWorkerPeriodMs)) == pdTRUE) {
            do {
                HandleEvent(ev, NowMs());
            } while (xQueueReceive(events_, &ev, 0) == pdTRUE);
        }
        const uint32_t now = NowMs();
        DrainRx(now);
        link_->Tick(now);
        if (passkey_shown_ && now - passkey_since_ > kPasskeyTimeoutMs) {
            HidePasskey();  // la persona no la escribió: no queda tapando la cara
        }
    }
}

void BuddyBleService::HandleEvent(const Event& event, uint32_t now) {
    switch (event.type) {
        case EventType::Connected:
            ESP_LOGI(TAG, "Conectado");
            link_->OnConnected(now);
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
            ESP_LOGI(TAG, "Permiso %s: %s -> %s", event.id, event.outcome, DecisionResultName(result));
            break;
        }
        case EventType::Data:
            break;  // DrainRx, a continuación
    }
}

void BuddyBleService::DrainRx(uint32_t now) {
    uint8_t chunk[256];
    for (;;) {
        const size_t n = rx_.Read(chunk, sizeof(chunk));
        if (n == 0) break;
        // Después de leer: GattAccess guardó secure_ antes de escribir estos
        // bytes (ver el comentario allá).
        link_->SetSecure(secure_.load(std::memory_order_acquire));
        link_->Feed(chunk, n, now);
    }
}

void BuddyBleService::HidePasskey() {
    if (!passkey_shown_) return;
    passkey_shown_ = false;
    display_->HidePairingPasskey();
}

// ---------------------------------------------------------------------------
// BuddySink

bool BuddyBleService::SendLine(const char* line, size_t len) {
    const uint16_t conn = conn_handle_.load();
    if (conn == BLE_HS_CONN_HANDLE_NONE || !subscribed_.load()) return false;
    // Cada notificación lleva como mucho MTU - 3 bytes; la PC arma la línea.
    size_t chunk = mtu_.load() > 3 ? mtu_.load() - 3u : 20u;
    if (chunk < 20) chunk = 20;
    if (chunk > kMaxNotifyPayload) chunk = kMaxNotifyPayload;
    size_t offset = 0;
    while (offset < len) {
        const size_t n = len - offset < chunk ? len - offset : chunk;
        int tries = 0;
        for (;;) {
            struct os_mbuf* om = ble_hs_mbuf_from_flat(line + offset, static_cast<uint16_t>(n));
            // notify_custom se queda con el mbuf, salga bien o mal.
            const int rc = om != nullptr ? ble_gatts_notify_custom(conn, g_tx_handle, om) : BLE_HS_ENOMEM;
            if (rc == 0) break;
            if (rc == BLE_HS_ENOMEM && ++tries < kNotifyRetries) {
                vTaskDelay(1);  // sin buffers: esperar a que el controlador mande los anteriores
                continue;
            }
            ESP_LOGW(TAG, "No pude notificar (%d)", rc);
            return false;
        }
        offset += n;
    }
    return true;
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
    status->heap_free = static_cast<uint32_t>(esp_get_free_heap_size());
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

#else  // sin NimBLE

namespace clawdin {

void StartBuddyBle(ClawdinFaceDisplay* display) {
    (void)display;
    ESP_LOGW(TAG, "Firmware sin NimBLE (o con BluFi): Clawdin no habla con Claude Desktop");
}

}  // namespace clawdin

#endif
