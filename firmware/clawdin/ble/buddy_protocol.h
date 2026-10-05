// BuddyLink: el protocolo "Hardware Buddy" de Claude Desktop, del lado del
// aparato, sin radio.
//
// C++17 puro, sin ESP-IDF ni memoria dinámica (corre en la PC en los tests).
// La capa BLE (buddy_ble.cc) le pasa los bytes que escribe la PC y le da un
// BuddySink para todo lo demás: mandar líneas, hablar con el display, guardar
// en NVS, poner la hora y llenar el status.
//
// Qué entiende (ver docs/ble.md y REFERENCE.md de claude-desktop-buddy):
//   - foto del estado (total, running, waiting, tokens, prompt{id, tool, hint})
//       -> OnHeartbeat (un BuddyHeartbeat del director) y OnTokens; con
//       "completed": true (como lo lee el firmware de referencia) ->
//       OnTurnCompleted, una vez por flanco
//   - {"evt":"turn", ...}  -> OnCommandFailed si un tool_result vino con
//       is_error; OnTurnCompleted cuando el asistente terminó (sin tool_use),
//       sólo mientras la PC no mande "completed" en las fotos
//   - {"time":[epoch, tz]} -> la hora, sólo si el reloj todavía no está en hora
//   - {"cmd": ...}         -> siempre con ack: status, name, owner, unpair;
//       el folder push (char_begin, file, chunk...) y lo desconocido, ok:false
//   - 30 s sin foto        -> OnLinkLost (el director lo toma como desconexión)
//
// Lo que manda: los acks y la decisión de un permiso. "approved" ->
// {"cmd":"permission","id":...,"decision":"once"}, "denied" -> "deny";
// "needs_pc" y "no_decision" no mandan nada (decide la PC). Defensa en
// profundidad: aunque el director diga "approved", si el permiso pendiente es
// para la compu (PromptNeedsPc: destructivo o no entra en el cartel; se
// recuerda por id aunque la PC cambie el texto), si el id no es el del
// permiso pendiente o ya se contestó, o si el enlace no está cifrado, no se
// manda nada.
#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>

#include "byte_ring.h"
#include "gesture_director.h"
#include "json_lite.h"
#include "line_assembler.h"

namespace clawdin {

// Lo que el aparato cuenta en el status ("stats").
struct BuddyStats {
    uint32_t approved = 0;
    uint32_t denied = 0;
};

// Lo que la capa BLE junta para el status. Lo que no se sabe, se omite.
struct BuddyStatus {
    const char* name = "";
    const char* owner = "";
    bool has_battery = false;
    int battery_percent = 0;
    int battery_mv = -1;  // -1: no se informa
    bool has_usb = false;
    bool usb = false;
    uint32_t uptime_s = 0;
    uint32_t heap_free = 0;      // RAM interna libre (la que escasea)
    uint32_t heap_psram = 0;     // PSRAM libre (0: no se informa)
    uint32_t stack_ble = 0;      // lo mínimo que le sobró a la pila de clawdin_ble (0: no se informa)
    uint32_t stack_host = 0;     // y a la del host de NimBLE
    int level = -1;  // -1: no se informa
};

class BuddySink {
public:
    virtual ~BuddySink() = default;

    // ---- al display (ClawdinFaceDisplay::OnBuddy*)
    virtual void OnHeartbeat(const BuddyHeartbeat& heartbeat) = 0;
    virtual void OnTurnCompleted() = 0;
    virtual void OnTokens(uint64_t output_tokens_total) = 0;
    virtual void OnCommandFailed() = 0;
    virtual void OnLinkLost() = 0;  // corte de BLE o 30 s sin foto

    // ---- a la PC: una línea entera, con el '\n' final
    virtual bool SendLine(const char* line, size_t len) = 0;

    // ---- comandos
    virtual bool SetName(const char* name) = 0;
    virtual bool SetOwner(const char* owner) = 0;
    virtual bool ClearBonds() = 0;
    virtual bool ClockIsSet() = 0;
    // Hora local en segundos (epoch + offset): xiaozhi guarda la hora local
    // como si fuera UTC (ota.cc hace lo mismo con server_time).
    virtual void SetClock(int64_t local_epoch_s) = 0;
    virtual void FillStatus(BuddyStatus* status) = 0;
    virtual void OnStatsChanged(const BuddyStats& stats) { (void)stats; }
};

struct BuddyLinkConfig {
    uint32_t snapshot_timeout_ms = 30000;  // sin foto en este tiempo = desconectado
    uint32_t partial_line_stale_ms = 10000;
    // Sin cifrado no se procesa nada (las características ya lo exigen; esto
    // es por si acaso).
    bool require_encryption = true;
    // Un "deny" desde el aparato produce un tool_result con is_error: no es
    // un comando que falló.
    uint32_t deny_failure_grace_ms = 5000;
};

enum class DecisionResult : uint8_t {
    SentOnce,       // {"decision":"once"}
    SentDeny,       // {"decision":"deny"}
    LeftToPc,       // needs_pc / no_decision: no se manda nada
    Blocked,        // approved de un permiso destructivo: no se manda nada
    Stale,          // no es el permiso pendiente, o ya se contestó
    NotConnected,   // sin enlace cifrado
    Unknown,        // outcome desconocido
    SendFailed,     // no se pudo notificar
};

const char* DecisionResultName(DecisionResult result);

// Contadores para el log y los tests.
struct BuddyCounters {
    uint32_t lines = 0;
    uint32_t invalid_json = 0;
    uint32_t ignored = 0;        // JSON válido que no es nada conocido
    uint32_t snapshots = 0;
    uint32_t turns = 0;
    uint32_t commands = 0;
    uint32_t unknown_commands = 0;
    uint32_t bytes_without_encryption = 0;
    uint32_t link_lost = 0;
    uint32_t rx_gaps = 0;        // pedazos perdidos en la cola: línea descartada
};

class BuddyLink {
public:
    // Ids más largos que esto no se pueden devolver iguales: el permiso se
    // muestra, pero va a la compu.
    static constexpr size_t kRawIdMax = 256;
    static constexpr size_t kOutMax = 1024;
    static constexpr size_t kNameMax = 32;  // bytes de UTF-8 de name y owner

    BuddyLink(BuddySink* sink, char* line_buffer, size_t line_capacity,
              const BuddyLinkConfig& config = BuddyLinkConfig());

    // ---- enlace
    void OnConnected(uint32_t now_ms);
    void OnDisconnected(uint32_t now_ms);
    void SetSecure(bool secure);
    bool connected() const { return connected_; }
    bool secure() const { return secure_; }
    // Claude Desktop está del otro lado de verdad: enlace cifrado y una foto que
    // todavía no venció. El relay lo usa para no duplicar los permisos.
    bool desktop_alive() const { return connected_ && secure_ && has_snapshot_ && !lost_reported_; }

    // ---- datos
    void Feed(const uint8_t* data, size_t n, uint32_t now_ms);
    // Se perdió un pedazo en el camino: la línea a medias se tira entera
    // (y lo que siga hasta el próximo '\n').
    void DropPartialLine();
    // Lo que hace la tarea clawdin_ble con la cola de NimBLE: lee hasta
    // vaciarla, mirando `secure` después de cada lectura (la tarea de NimBLE
    // lo prende antes de escribir los bytes), y si encuentra un hueco descarta
    // la línea cortada antes de seguir.
    void DrainRing(ByteRing* ring, const std::atomic<bool>* secure, uint32_t now_ms);
    void Tick(uint32_t now_ms);

    // La decisión del director (ApprovalOutcomeName: "approved", "denied",
    // "no_decision", "needs_pc") para el id que el director conoce.
    DecisionResult OnApprovalDecision(const char* prompt_id, const char* outcome, uint32_t now_ms);

    // ---- estado
    const BuddyStats& stats() const { return stats_; }
    void RestoreStats(const BuddyStats& stats) { stats_ = stats; }
    const BuddyCounters& counters() const { return counters_; }
    const LineAssembler& assembler() const { return assembler_; }
    bool has_snapshot() const { return has_snapshot_; }
    bool prompt_pending() const { return pending_.open; }
    // El id con el que el director conoce al permiso pendiente ("" sin permiso).
    const char* pending_director_id() const { return pending_.open ? pending_.director_id : ""; }

private:
    struct Pending {
        bool open = false;
        char raw_id[kRawIdMax] = {};  // tal como vino (escapado), para devolverlo
        size_t raw_len = 0;
        // El id ya decodificado (hash y largo): el mismo id escrito con otros
        // escapes es el mismo permiso, y sigue destructivo si lo fue.
        uint64_t id_key = 0;
        size_t id_key_len = 0;
        bool echoable = false;
        char director_id[kPromptIdMax] = {};
        BuddyPrompt prompt;
        bool needs_pc = false;  // pegajoso: una vez para la compu, siempre
        bool remembered_destructive = false;
        bool remembered_unseen = false;
        bool answered = false;
    };

    // Ids (decodificados: hash y largo) que alguna vez fueron para la compu.
    // Sobreviven a los cortes, así un permiso que vuelve tras reconectar sigue
    // yendo a la compu aunque la PC le cambie el texto.
    struct IdMemory {
        static constexpr int kSize = 8;
        uint64_t keys[kSize] = {};
        size_t lens[kSize] = {};
        int next = 0;
        void Remember(uint64_t key, size_t len);
        bool Has(uint64_t key, size_t len) const;
    };

    static const Pending& EmptyPending();
    bool WasForPc(uint64_t key, size_t len) const;
    static void OnLineThunk(void* user, const char* line, size_t len);
    void HandleLine(const char* line, size_t len, uint32_t now_ms);
    void HandleCommand(const json::Value& root, const json::Value& cmd);
    void HandleSnapshot(const json::Value& root, uint32_t now_ms);
    void HandleTurn(const json::Value& root, uint32_t now_ms);
    void HandleTime(const json::Value& time);
    void SetName(const json::Value& root, const char* raw_cmd, size_t raw_len, bool owner);
    void LinkLost();
    bool Send(const char* line, size_t len);
    void SendAck(const char* raw_cmd, size_t raw_len, bool ok, const char* error);
    void SendStatus(const char* raw_cmd, size_t raw_len);

    BuddySink* sink_;
    BuddyLinkConfig cfg_;
    LineAssembler assembler_;
    uint32_t feed_now_ = 0;

    bool connected_ = false;
    bool secure_ = false;
    bool has_snapshot_ = false;
    bool lost_reported_ = true;  // no hay nada que avisar hasta la primera foto
    uint32_t last_snapshot_ms_ = 0;

    BuddyHeartbeat last_hb_;
    bool has_tokens_ = false;
    uint64_t last_tokens_ = 0;
    Pending pending_;
    bool has_last_deny_ = false;
    uint32_t last_deny_ms_ = 0;
    // "completed" en la foto: si la PC lo manda, manda él (no la regla del
    // evento turn). last_completed_ para avisar sólo en el flanco.
    bool completed_field_seen_ = false;
    bool last_completed_ = false;
    // Dos memorias: los destructivos (o cortados, o marcados por la PC) y los
    // que sólo no entraban en el cartel. Separadas para que los comandos
    // largos de todos los días no desalojen a un destructivo.
    IdMemory destructive_ids_;
    IdMemory unseen_ids_;

    BuddyStats stats_;
    BuddyCounters counters_;
    char out_[kOutMax] = {};
    // Lugar para decodificar el permiso (fuera del stack de la tarea de BLE).
    char id_buf_[kRawIdMax] = {};
    char tool_buf_[kPromptToolMax * 2] = {};
    char hint_buf_[kPromptHintMax * 2] = {};
};

}  // namespace clawdin
