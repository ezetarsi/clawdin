#include "buddy_protocol.h"

#include <cstdio>
#include <cstring>

#include "prompt_banner.h"

namespace clawdin {

namespace {

constexpr int64_t kMinEpoch = 1704067200;   // 2024-01-01: antes, el dato está mal
constexpr int64_t kMaxEpoch = 4102444800;   // 2100-01-01
constexpr int64_t kMaxTzOffsetS = 14 * 3600;
constexpr size_t kRawCmdMax = 64;           // un cmd más largo no se contesta
constexpr int kMaxCount = 9999;

const char* const kSnapshotKeys[] = {"total", "running", "waiting", "prompt", "tokens",
                                     "tokens_today", "msg", "entries", "completed"};

const char* const kFolderPushCommands[] = {"char_begin", "file", "chunk", "file_end", "char_end"};

int ClampCount(const json::Value& v, int fallback) {
    int64_t x = 0;
    if (!json::AsInt64(v, &x)) return fallback;
    if (x < 0) return 0;
    if (x > kMaxCount) return kMaxCount;
    return static_cast<int>(x);
}

uint64_t Fnv1a64(const char* data, size_t n) {
    uint64_t h = 0xcbf29ce484222325ull;
    for (size_t i = 0; i < n; i++) {
        h ^= static_cast<uint8_t>(data[i]);
        h *= 0x100000001b3ull;
    }
    return h;
}

char Lower(char c) { return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c; }

bool ContainsNoCase(const char* hay, const char* needle) {
    const size_t n = std::strlen(needle);
    for (const char* p = hay; *p != '\0'; ++p) {
        size_t i = 0;
        while (i < n && p[i] != '\0' && Lower(p[i]) == Lower(needle[i])) i++;
        if (i == n) return true;
    }
    return false;
}

// Claude Code devuelve un tool_result con is_error cuando la persona dice que
// no al permiso: eso no es un comando que falló.
bool LooksLikeRejection(const json::Value& content) {
    char text[200];
    text[0] = '\0';
    if (content.is(json::Type::String)) {
        json::CopyString(content, text, sizeof(text));
    } else if (content.is(json::Type::Array)) {
        json::ArrayIter it;
        json::Value block;
        if (json::BeginArray(content, &it)) {
            while (json::NextElement(&it, &block)) {
                if (json::CopyString(json::Get(block, "text"), text, sizeof(text))) break;
            }
        }
    }
    return ContainsNoCase(text, "doesn't want to proceed") ||
           ContainsNoCase(text, "doesn\xE2\x80\x99t want to proceed") ||
           ContainsNoCase(text, "tool use was rejected") || ContainsNoCase(text, "user denied");
}

bool Eq(const char* a, const char* b) { return a != nullptr && b != nullptr && std::strcmp(a, b) == 0; }

}  // namespace

const char* DecisionResultName(DecisionResult result) {
    switch (result) {
        case DecisionResult::SentOnce: return "sent_once";
        case DecisionResult::SentDeny: return "sent_deny";
        case DecisionResult::LeftToPc: return "left_to_pc";
        case DecisionResult::Blocked: return "blocked";
        case DecisionResult::Stale: return "stale";
        case DecisionResult::NotConnected: return "not_connected";
        case DecisionResult::Unknown: return "unknown";
        case DecisionResult::SendFailed: return "send_failed";
    }
    return "?";
}

// Para limpiar sin armar un Pending (casi 1 KB) en la pila de clawdin_ble.
const BuddyLink::Pending& BuddyLink::EmptyPending() {
    static const Pending empty;
    return empty;
}

void BuddyLink::IdMemory::Remember(uint64_t key, size_t len) {
    if (Has(key, len)) return;
    keys[next] = key;
    lens[next] = len;
    next = (next + 1) % kSize;
}

bool BuddyLink::IdMemory::Has(uint64_t key, size_t len) const {
    for (int i = 0; i < kSize; i++) {
        if (lens[i] != 0 && keys[i] == key && lens[i] == len) return true;
    }
    return false;
}

bool BuddyLink::WasForPc(uint64_t key, size_t len) const {
    return destructive_ids_.Has(key, len) || unseen_ids_.Has(key, len);
}

namespace {
const BuddyHeartbeat& EmptyHeartbeat() {
    static const BuddyHeartbeat empty;
    return empty;
}
}  // namespace

BuddyLink::BuddyLink(BuddySink* sink, char* line_buffer, size_t line_capacity,
                     const BuddyLinkConfig& config)
    : sink_(sink), cfg_(config), assembler_(line_buffer, line_capacity, config.partial_line_stale_ms) {}

// ---------------------------------------------------------------------------
// Enlace

void BuddyLink::OnConnected(uint32_t now_ms) {
    (void)now_ms;
    connected_ = true;
    secure_ = false;
    assembler_.Reset();
    has_snapshot_ = false;
    lost_reported_ = true;
    pending_ = EmptyPending();
    completed_field_seen_ = false;
    last_completed_ = false;
}

void BuddyLink::OnDisconnected(uint32_t now_ms) {
    (void)now_ms;
    const bool was = connected_;
    connected_ = false;
    secure_ = false;
    assembler_.Reset();
    if (was && !lost_reported_) {
        LinkLost();
    }
    has_snapshot_ = false;
    pending_ = EmptyPending();
}

void BuddyLink::SetSecure(bool secure) { secure_ = connected_ && secure; }

void BuddyLink::LinkLost() {
    lost_reported_ = true;
    has_snapshot_ = false;
    pending_ = EmptyPending();
    last_hb_ = EmptyHeartbeat();
    has_tokens_ = false;
    counters_.link_lost++;
    if (sink_ != nullptr) sink_->OnLinkLost();
}

// ---------------------------------------------------------------------------
// Datos

void BuddyLink::Feed(const uint8_t* data, size_t n, uint32_t now_ms) {
    if (data == nullptr || n == 0 || !connected_) return;
    if (cfg_.require_encryption && !secure_) {
        counters_.bytes_without_encryption += static_cast<uint32_t>(n);
        return;
    }
    feed_now_ = now_ms;
    assembler_.Feed(data, n, now_ms, OnLineThunk, this);
}

void BuddyLink::DropPartialLine() {
    counters_.rx_gaps++;
    assembler_.DiscardCurrentLine();
}

void BuddyLink::DrainRing(ByteRing* ring, const std::atomic<bool>* secure, uint32_t now_ms) {
    if (ring == nullptr) return;
    uint8_t chunk[128];
    for (;;) {
        bool at_gap = false;
        const size_t n = ring->Read(chunk, sizeof(chunk), &at_gap);
        if (n > 0) {
            // Después de leer: la tarea de NimBLE guarda `secure` antes de
            // escribir los bytes, así nunca se ven sin cifrar bytes cifrados.
            if (secure != nullptr) SetSecure(secure->load(std::memory_order_acquire));
            Feed(chunk, n, now_ms);
        }
        if (at_gap) {
            // Lo que venía antes del hueco ya entró: se tira la línea cortada
            // y recién ahí la cola vuelve a aceptar bytes.
            DropPartialLine();
            ring->ClearGap();
            continue;
        }
        if (n == 0) break;
    }
}

void BuddyLink::Tick(uint32_t now_ms) {
    if (connected_ && has_snapshot_ && !lost_reported_ &&
        static_cast<uint32_t>(now_ms - last_snapshot_ms_) >= cfg_.snapshot_timeout_ms) {
        LinkLost();
    }
}

void BuddyLink::OnLineThunk(void* user, const char* line, size_t len) {
    auto* self = static_cast<BuddyLink*>(user);
    self->HandleLine(line, len, self->feed_now_);
}

void BuddyLink::HandleLine(const char* line, size_t len, uint32_t now_ms) {
    counters_.lines++;
    json::Value root;
    if (!json::Parse(line, len, &root) || !root.is(json::Type::Object)) {
        counters_.invalid_json++;
        return;
    }
    const json::Value cmd = json::Get(root, "cmd");
    if (cmd.valid()) {
        HandleCommand(root, cmd);
        return;
    }
    const json::Value evt = json::Get(root, "evt");
    if (evt.valid()) {
        if (json::StringEquals(evt, "turn")) {
            HandleTurn(root, now_ms);
        } else {
            counters_.ignored++;
        }
        return;
    }
    const json::Value time = json::Get(root, "time");
    if (time.valid()) {
        HandleTime(time);
        return;
    }
    for (const char* key : kSnapshotKeys) {
        if (json::Get(root, key).valid()) {
            HandleSnapshot(root, now_ms);
            return;
        }
    }
    counters_.ignored++;
}

void BuddyLink::HandleSnapshot(const json::Value& root, uint32_t now_ms) {
    counters_.snapshots++;
    BuddyHeartbeat hb;
    // Un campo que falta deja el valor de la foto anterior (como el firmware
    // de referencia); Claude Desktop manda la foto entera.
    hb.total = ClampCount(json::Get(root, "total"), last_hb_.total);
    hb.running = ClampCount(json::Get(root, "running"), last_hb_.running);
    hb.waiting = ClampCount(json::Get(root, "waiting"), last_hb_.waiting);

    const json::Value prompt = json::Get(root, "prompt");
    bool has_prompt = false;
    if (prompt.is(json::Type::Object)) {
        const json::Value id = json::Get(prompt, "id");
        const char* raw = nullptr;
        size_t raw_len = 0;
        json::StringInfo id_info;
        if (json::RawString(id, &raw, &raw_len) && raw_len > 0 &&
            json::CopyString(id, id_buf_, sizeof(id_buf_), &id_info) && id_info.full_length > 0) {
            has_prompt = true;
            // El mismo permiso es el mismo id DECODIFICADO ("req_1" y
            // "req_\u0031" son iguales para la PC). Si no entra entero en
            // id_buf_, se reconoce por los bytes crudos (y ése no se puede
            // devolver: decide la PC).
            const uint64_t key = id_info.truncated ? Fnv1a64(raw, raw_len) ^ 1u
                                                   : Fnv1a64(id_buf_, id_info.length);
            const size_t key_len = id_info.truncated ? raw_len : id_info.length;
            const bool same = pending_.open && pending_.id_key == key && pending_.id_key_len == key_len;
            if (!same) {
                pending_ = EmptyPending();
                pending_.open = true;
                pending_.raw_len = raw_len;
                pending_.id_key = key;
                pending_.id_key_len = key_len;
                pending_.echoable = raw_len < sizeof(pending_.raw_id);
                if (pending_.echoable) {
                    std::memcpy(pending_.raw_id, raw, raw_len);
                    pending_.raw_id[raw_len] = '\0';
                }
                // "r-..." es el espacio de ids del relay (relay/relay_esp.h): la
                // placa le ofrece primero a él cada decisión con ese prefijo.
                // Uno de Claude Desktop así viaja con alias, para que su
                // decisión vuelva por acá.
                const bool relay_like = id_info.length >= 2 && id_buf_[0] == 'r' && id_buf_[1] == '-';
                const bool plain = !id_info.truncated && !id_info.has_nul && !id_info.has_control &&
                                   id_info.length < kPromptIdMax && !relay_like;
                if (plain) {
                    std::memcpy(pending_.director_id, id_buf_, id_info.length + 1);
                } else {
                    // El director guarda ids de hasta 47 bytes: uno más largo
                    // (o raro) viaja con un alias y se traduce a la vuelta.
                    std::snprintf(pending_.director_id, sizeof(pending_.director_id), "~%016llx",
                                  static_cast<unsigned long long>(key));
                }
            }

            json::StringInfo tool_info;
            json::StringInfo hint_info;
            const json::Value tool = json::Get(prompt, "tool");
            const json::Value hint = json::Get(prompt, "hint");
            const bool tool_ok = json::CopyString(tool, tool_buf_, sizeof(tool_buf_), &tool_info);
            const bool hint_ok = json::CopyString(hint, hint_buf_, sizeof(hint_buf_), &hint_info);
            if (!tool_ok) tool_buf_[0] = '\0';
            // Lo que el aparato no ve completo no lo aprueba: textos cortados,
            // un NUL o caracteres de control que esconden parte del comando,
            // una herramienta o un comando que no vino (o no es un string),
            // o un id que no se puede devolver igual.
            const bool fail_closed = tool_info.truncated || hint_info.truncated || tool_info.has_nul ||
                                     hint_info.has_nul || tool_info.has_control || hint_info.has_control ||
                                     !tool_ok || tool_info.full_length == 0 || !hint_ok ||
                                     hint_info.full_length == 0 || !pending_.echoable;
            hb.SetPrompt(pending_.director_id, tool_buf_, hint_buf_, fail_closed);
            // Una vez para la compu, siempre: si la PC cambia el texto del
            // mismo permiso, el director tampoco lo deja aprobar. Se recuerda
            // también entre reconexiones (el director reabre el permiso si
            // vuelve después de un corte), en dos memorias: un destructivo no
            // se pierde porque pasen muchos comandos que sólo no entraban.
            if (PromptIsDestructive(hb.prompt)) {
                if (!pending_.remembered_destructive) destructive_ids_.Remember(pending_.id_key, pending_.id_key_len);
                pending_.remembered_destructive = true;
                pending_.needs_pc = true;
            } else if (!PromptFitsBanner(hb.prompt.tool, hb.prompt.hint)) {
                if (!pending_.remembered_unseen) unseen_ids_.Remember(pending_.id_key, pending_.id_key_len);
                pending_.remembered_unseen = true;
                pending_.needs_pc = true;
            } else if (!pending_.needs_pc && WasForPc(pending_.id_key, pending_.id_key_len)) {
                pending_.needs_pc = true;
            }
            if (pending_.needs_pc) hb.prompt.pc_destructive = true;
            pending_.prompt = hb.prompt;
        }
    }
    if (!has_prompt) {
        // Sin permiso (o uno que no se puede identificar: decide la PC).
        pending_ = EmptyPending();
    }

    last_hb_ = hb;
    has_snapshot_ = true;
    lost_reported_ = false;
    last_snapshot_ms_ = now_ms;
    if (sink_ != nullptr) sink_->OnHeartbeat(hb);

    // "completed": lo que usa el firmware de referencia para festejar el fin
    // de un turno. Si la PC lo manda, avisa en el flanco (false -> true).
    bool completed = false;
    if (json::AsBool(json::Get(root, "completed"), &completed)) {
        completed_field_seen_ = true;
        if (completed && !last_completed_ && sink_ != nullptr) sink_->OnTurnCompleted();
        last_completed_ = completed;
    }

    uint64_t tokens = 0;
    if (json::AsUint64(json::Get(root, "tokens"), &tokens)) {
        if (!has_tokens_ || tokens != last_tokens_) {
            has_tokens_ = true;
            last_tokens_ = tokens;
            if (sink_ != nullptr) sink_->OnTokens(tokens);
        }
    }
}

void BuddyLink::HandleTurn(const json::Value& root, uint32_t now_ms) {
    counters_.turns++;
    bool has_tool_use = false;
    bool failed = false;
    json::ArrayIter it;
    json::Value block;
    if (json::BeginArray(json::Get(root, "content"), &it)) {
        while (json::NextElement(&it, &block)) {
            if (!block.is(json::Type::Object)) continue;
            const json::Value type = json::Get(block, "type");
            if (json::StringEquals(type, "tool_use") || json::StringEquals(type, "server_tool_use")) {
                has_tool_use = true;
            } else if (json::StringEquals(type, "tool_result")) {
                bool is_error = false;
                if (json::AsBool(json::Get(block, "is_error"), &is_error) && is_error &&
                    !LooksLikeRejection(json::Get(block, "content"))) {
                    failed = true;
                }
            }
        }
    }
    const bool after_deny = has_last_deny_ &&
                            static_cast<uint32_t>(now_ms - last_deny_ms_) < cfg_.deny_failure_grace_ms;
    if (failed && !after_deny && sink_ != nullptr) sink_->OnCommandFailed();
    // Un mensaje del asistente con tool_use todavía no terminó el turno:
    // Claude sigue trabajando. Si las fotos traen "completed", manda eso (es
    // lo que usa el firmware de referencia) y esta regla queda de respaldo.
    if (!completed_field_seen_ && json::StringEquals(json::Get(root, "role"), "assistant") && !has_tool_use &&
        sink_ != nullptr) {
        sink_->OnTurnCompleted();
    }
}

void BuddyLink::HandleTime(const json::Value& time) {
    json::ArrayIter it;
    json::Value epoch_v;
    json::Value tz_v;
    json::Value extra;
    int64_t epoch = 0;
    int64_t tz = 0;
    if (!json::BeginArray(time, &it) || !json::NextElement(&it, &epoch_v) || !json::NextElement(&it, &tz_v) ||
        json::NextElement(&it, &extra) || !json::AsInt64(epoch_v, &epoch) || !json::AsInt64(tz_v, &tz) ||
        epoch < kMinEpoch || epoch > kMaxEpoch || tz < -kMaxTzOffsetS || tz > kMaxTzOffsetS) {
        counters_.ignored++;
        return;
    }
    // La hora buena la da el OTA (server_time): ésta sólo sirve si el
    // aparato arrancó sin WiFi.
    if (sink_ != nullptr && !sink_->ClockIsSet()) sink_->SetClock(epoch + tz);
}

// ---------------------------------------------------------------------------
// Comandos

void BuddyLink::HandleCommand(const json::Value& root, const json::Value& cmd) {
    counters_.commands++;
    const char* raw = nullptr;
    size_t raw_len = 0;
    if (!json::RawString(cmd, &raw, &raw_len) || raw_len == 0 || raw_len > kRawCmdMax) {
        counters_.ignored++;  // no se puede contestar con el mismo cmd
        return;
    }
    if (json::StringEquals(cmd, "status")) {
        SendStatus(raw, raw_len);
        return;
    }
    if (json::StringEquals(cmd, "name")) {
        SetName(root, raw, raw_len, /*owner=*/false);
        return;
    }
    if (json::StringEquals(cmd, "owner")) {
        SetName(root, raw, raw_len, /*owner=*/true);
        return;
    }
    if (json::StringEquals(cmd, "unpair")) {
        const bool ok = sink_ != nullptr && sink_->ClearBonds();
        SendAck(raw, raw_len, ok, ok ? nullptr : "no pude borrar los emparejamientos");
        return;
    }
    for (const char* folder_cmd : kFolderPushCommands) {
        if (json::StringEquals(cmd, folder_cmd)) {
            // Clawdin no guarda archivos: se contesta enseguida para que la
            // PC no espere el timeout.
            SendAck(raw, raw_len, false, "Clawdin no recibe archivos");
            return;
        }
    }
    counters_.unknown_commands++;
    SendAck(raw, raw_len, false, "comando desconocido");
}

void BuddyLink::SetName(const json::Value& root, const char* raw_cmd, size_t raw_len, bool owner) {
    char name[kNameMax + 1];
    json::StringInfo info;
    if (!json::CopyString(json::Get(root, "name"), name, sizeof(name), &info)) {
        SendAck(raw_cmd, raw_len, false, "falta name");
        return;
    }
    if (info.length == 0 || info.has_nul || info.has_control) {
        SendAck(raw_cmd, raw_len, false, "nombre inválido");
        return;
    }
    // Uno muy largo se guarda cortado (sin partir un carácter).
    const bool ok = sink_ != nullptr && (owner ? sink_->SetOwner(name) : sink_->SetName(name));
    SendAck(raw_cmd, raw_len, ok, ok ? nullptr : "no pude guardarlo");
}

bool BuddyLink::Send(const char* line, size_t len) {
    if (!connected_ || sink_ == nullptr) return false;
    return sink_->SendLine(line, len);
}

void BuddyLink::SendAck(const char* raw_cmd, size_t raw_len, bool ok, const char* error) {
    json::Writer w(out_, sizeof(out_));
    w.BeginObject().Key("ack").RawStringContent(raw_cmd, raw_len).Key("ok").Bool(ok).Key("n").Int(0);
    if (error != nullptr) w.Key("error").String(error);
    w.EndObject().Newline();
    if (w.ok()) Send(w.data(), w.size());
}

void BuddyLink::SendStatus(const char* raw_cmd, size_t raw_len) {
    BuddyStatus st;
    if (sink_ != nullptr) sink_->FillStatus(&st);
    json::Writer w(out_, sizeof(out_));
    w.BeginObject().Key("ack").RawStringContent(raw_cmd, raw_len).Key("ok").Bool(true).Key("n").Int(0);
    w.Key("data").BeginObject();
    w.Key("name").String(st.name != nullptr ? st.name : "");
    if (st.owner != nullptr && st.owner[0] != '\0') w.Key("owner").String(st.owner);
    w.Key("sec").Bool(secure_);
    if (st.has_battery) {
        int pct = st.battery_percent;
        pct = pct < 0 ? 0 : (pct > 100 ? 100 : pct);
        w.Key("bat").BeginObject().Key("pct").Int(pct);
        if (st.battery_mv >= 0) w.Key("mV").Int(st.battery_mv);
        if (st.has_usb) w.Key("usb").Bool(st.usb);
        w.EndObject();
    }
    w.Key("sys").BeginObject().Key("up").Uint(st.uptime_s).Key("heap").Uint(st.heap_free);
    // Extras de Clawdin (la PC ignora lo que no conoce): para mirar en la
    // placa que no se achiquen con las horas.
    if (st.heap_psram > 0) w.Key("heap_psram").Uint(st.heap_psram);
    if (st.stack_ble > 0) w.Key("stk_ble").Uint(st.stack_ble);
    if (st.stack_host > 0) w.Key("stk_host").Uint(st.stack_host);
    w.EndObject();
    w.Key("stats").BeginObject().Key("appr").Uint(stats_.approved).Key("deny").Uint(stats_.denied);
    if (st.level >= 0) w.Key("lvl").Int(st.level);
    w.EndObject();
    w.EndObject().EndObject().Newline();
    if (w.ok()) Send(w.data(), w.size());
}

// ---------------------------------------------------------------------------
// Decisiones del aparato

DecisionResult BuddyLink::OnApprovalDecision(const char* prompt_id, const char* outcome, uint32_t now_ms) {
    const bool approve = Eq(outcome, ApprovalOutcomeName(ApprovalOutcome::Approved));
    const bool deny = Eq(outcome, ApprovalOutcomeName(ApprovalOutcome::Denied));
    if (!approve && !deny) {
        const bool to_pc = Eq(outcome, ApprovalOutcomeName(ApprovalOutcome::NeedsPc)) ||
                           Eq(outcome, ApprovalOutcomeName(ApprovalOutcome::NoDecision));
        return to_pc ? DecisionResult::LeftToPc : DecisionResult::Unknown;
    }
    if (!connected_ || !secure_) return DecisionResult::NotConnected;
    if (!pending_.open || pending_.answered || !pending_.echoable || !Eq(prompt_id, pending_.director_id)) {
        return DecisionResult::Stale;
    }
    // Nunca se aprueba un comando destructivo desde el aparato, diga lo que
    // diga el director.
    if (approve && (pending_.needs_pc || PromptNeedsPc(pending_.prompt))) {
        return DecisionResult::Blocked;
    }
    json::Writer w(out_, sizeof(out_));
    w.BeginObject()
        .Key("cmd").String("permission")
        .Key("id").RawStringContent(pending_.raw_id, pending_.raw_len)
        .Key("decision").String(approve ? "once" : "deny")
        .EndObject()
        .Newline();
    if (!w.ok() || !Send(w.data(), w.size())) return DecisionResult::SendFailed;
    pending_.answered = true;
    if (approve) {
        stats_.approved++;
    } else {
        stats_.denied++;
        has_last_deny_ = true;
        last_deny_ms_ = now_ms;
    }
    if (sink_ != nullptr) sink_->OnStatsChanged(stats_);
    return approve ? DecisionResult::SentOnce : DecisionResult::SentDeny;
}

}  // namespace clawdin
