// Pruebas del protocolo "Hardware Buddy" (BuddyLink) sin radio, y del flujo
// completo de un permiso: foto de la PC -> director -> gesto en la pantalla
// -> decisión -> lo que vuelve a la PC.
#include <atomic>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "buddy_protocol.h"
#include "gesture_director.h"
#include "json_lite.h"
#include "mini_test.h"

using namespace clawdin;

namespace {

constexpr float kPi = 3.14159265f;

struct FakeSink : BuddySink {
    std::vector<BuddyHeartbeat> heartbeats;
    int turns = 0;
    std::vector<uint64_t> tokens;
    int failed = 0;
    int lost = 0;
    std::vector<std::string> sent;
    std::vector<std::string> names;
    std::vector<std::string> owners;
    int clear_bonds = 0;
    bool clear_bonds_ok = true;
    bool send_ok = true;
    bool clock_set = false;
    std::vector<int64_t> clocks;
    BuddyStats saved_stats;
    int stats_saves = 0;
    uint32_t heap_psram = 0;  // extras de Clawdin en el status (0: no van)
    uint32_t stack_ble = 0;
    uint32_t stack_host = 0;
    GestureDirector* director = nullptr;  // si está, le pasa las fotos (como el display)
    uint32_t* now = nullptr;

    void OnHeartbeat(const BuddyHeartbeat& hb) override {
        heartbeats.push_back(hb);
        if (director != nullptr) director->OnBuddyHeartbeat(hb, *now);
    }
    void OnTurnCompleted() override { turns++; }
    void OnTokens(uint64_t total) override { tokens.push_back(total); }
    void OnCommandFailed() override { failed++; }
    void OnLinkLost() override {
        lost++;
        if (director != nullptr) director->OnBuddyDisconnected(*now);
    }
    bool SendLine(const char* line, size_t len) override {
        if (!send_ok) return false;
        sent.emplace_back(line, len);
        return true;
    }
    bool SetName(const char* name) override {
        names.emplace_back(name);
        return true;
    }
    bool SetOwner(const char* owner) override {
        owners.emplace_back(owner);
        return true;
    }
    bool ClearBonds() override {
        clear_bonds++;
        return clear_bonds_ok;
    }
    bool ClockIsSet() override { return clock_set; }
    void SetClock(int64_t local) override {
        clocks.push_back(local);
        clock_set = true;
    }
    void FillStatus(BuddyStatus* st) override {
        st->name = names.empty() ? "Clawdin" : names.back().c_str();
        st->owner = owners.empty() ? "" : owners.back().c_str();
        st->has_battery = true;
        st->battery_percent = 87;
        st->has_usb = true;
        st->usb = true;
        st->uptime_s = 8412;
        st->heap_free = 84200;
        st->heap_psram = heap_psram;
        st->stack_ble = stack_ble;
        st->stack_host = stack_host;
        st->level = 5;
    }
    void OnStatsChanged(const BuddyStats& stats) override {
        saved_stats = stats;
        stats_saves++;
    }
};

struct Fixture {
    FakeSink sink;
    std::vector<char> buf;
    BuddyLink link;
    uint32_t now = 5000;

    explicit Fixture(size_t line_cap = 8192, const BuddyLinkConfig& cfg = BuddyLinkConfig())
        : buf(line_cap), link(&sink, buf.data(), buf.size(), cfg) {}

    void Connect(bool secure = true) {
        link.OnConnected(now);
        link.SetSecure(secure);
    }
    void Feed(const std::string& s) { link.Feed(reinterpret_cast<const uint8_t*>(s.data()), s.size(), now); }
    void Line(const std::string& s) { Feed(s + "\n"); }
    std::string LastSent() const { return sink.sent.empty() ? std::string() : sink.sent.back(); }
    const BuddyHeartbeat& LastHb() const { return sink.heartbeats.back(); }

    void Prompt(const std::string& id_json, const std::string& tool, const std::string& hint_json,
                int running = 1, int waiting = 1) {
        Line("{\"total\":2,\"running\":" + std::to_string(running) + ",\"waiting\":" + std::to_string(waiting) +
             ",\"prompt\":{\"id\":" + id_json + ",\"tool\":\"" + tool + "\",\"hint\":" + hint_json + "}}");
    }
};

json::Value ParseLine(const std::string& line, std::string* storage) {
    *storage = line;
    json::Value root;
    if (!json::Parse(storage->data(), storage->size(), &root)) return json::Value();
    return root;
}

std::string Str(const json::Value& v) {
    char buf[512];
    json::CopyString(v, buf, sizeof(buf));
    return buf;
}

bool AckIs(const std::string& line, const char* cmd, bool ok) {
    std::string storage;
    const json::Value root = ParseLine(line, &storage);
    bool got_ok = !ok;
    int64_t n = -1;
    return root.valid() && json::StringEquals(json::Get(root, "ack"), cmd) &&
           json::AsBool(json::Get(root, "ok"), &got_ok) && got_ok == ok &&
           json::AsInt64(json::Get(root, "n"), &n) && n == 0 && line.back() == '\n';
}

}  // namespace

// ---------------------------------------------------------------------------
// Fotos del estado

TEST(buddy_heartbeat_from_the_reference_maps_to_the_display) {
    Fixture f;
    f.Connect();
    f.Line("{\"total\":3,\"running\":1,\"waiting\":1,\"msg\":\"approve: Bash\","
           "\"entries\":[\"10:42 git push\",\"10:41 yarn test\"],\"tokens\":184502,\"tokens_today\":31200,"
           "\"prompt\":{\"id\":\"req_abc123\",\"tool\":\"Bash\",\"hint\":\"rm -rf /tmp/foo\"}}");
    CHECK_EQ(static_cast<int>(f.sink.heartbeats.size()), 1);
    const BuddyHeartbeat& hb = f.LastHb();
    CHECK_EQ(hb.total, 3);
    CHECK_EQ(hb.running, 1);
    CHECK_EQ(hb.waiting, 1);
    CHECK(hb.has_prompt);
    CHECK_STR(hb.prompt.id, "req_abc123");
    CHECK_STR(hb.prompt.tool, "Bash");
    CHECK_STR(hb.prompt.hint, "rm -rf /tmp/foo");
    CHECK(PromptNeedsPc(hb.prompt));
    CHECK(f.link.prompt_pending());
    CHECK_EQ(static_cast<int>(f.sink.tokens.size()), 1);
    CHECK(!f.sink.tokens.empty() && f.sink.tokens[0] == 184502u);
    CHECK(f.sink.sent.empty());  // una foto no lleva respuesta
}

TEST(buddy_heartbeat_without_prompt_closes_it_and_tokens_only_when_they_change) {
    Fixture f;
    f.Connect();
    f.Prompt("\"p1\"", "Bash", "\"npm test\"");
    CHECK(f.link.prompt_pending());
    f.Line("{\"total\":2,\"running\":2,\"waiting\":0,\"tokens\":10}");
    CHECK(!f.LastHb().has_prompt);
    CHECK(!f.link.prompt_pending());
    f.Line("{\"total\":2,\"running\":2,\"waiting\":0,\"tokens\":10}");
    f.Line("{\"total\":2,\"running\":2,\"waiting\":0,\"tokens\":12,\"prompt\":null}");
    CHECK_EQ(static_cast<int>(f.sink.tokens.size()), 2);
    // Campos que faltan: quedan los de la foto anterior. Números raros, al tope.
    f.Line("{\"msg\":\"hola\"}");
    CHECK_EQ(f.LastHb().running, 2);
    f.Line("{\"total\":-4,\"running\":1e9,\"waiting\":123456789}");
    CHECK_EQ(f.LastHb().total, 0);
    CHECK_EQ(f.LastHb().running, 2);  // 1e9 no es un entero: queda el anterior
    CHECK_EQ(f.LastHb().waiting, 9999);
}

TEST(buddy_prompt_that_cannot_be_identified_goes_to_the_pc) {
    Fixture f;
    f.Connect();
    f.Line("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":42,\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    CHECK(!f.LastHb().has_prompt);
    f.Line("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    CHECK(!f.LastHb().has_prompt);
    f.Line("{\"total\":1,\"waiting\":1,\"prompt\":\"req_1\"}");
    CHECK(!f.LastHb().has_prompt);
    CHECK(!f.link.prompt_pending());
}

TEST(buddy_prompt_text_the_device_cannot_see_is_never_approvable) {
    const char* hints[] = {
        nullptr,                    // sin hint
        "\"\"",                     // vacío
        "17",                       // no es un string
        "\"ls\\u0000; rm -rf /\"",  // un NUL escondería el resto
        "\"ls\\u001b[2K\"",         // control que borra la línea en la terminal
    };
    for (const char* hint : hints) {
        Fixture f;
        f.Connect();
        std::string line = "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"tool\":\"Bash\"";
        if (hint != nullptr) line += std::string(",\"hint\":") + hint;
        f.Line(line + "}}");
        CHECK(f.LastHb().has_prompt);
        CHECK(f.LastHb().prompt.pc_destructive);
        CHECK(f.link.OnApprovalDecision("p", "approved", f.now) == DecisionResult::Blocked);
        CHECK(f.sink.sent.empty());
    }
    // Un comando que no entra entero.
    Fixture f;
    f.Connect();
    f.Prompt("\"p\"", "Bash", "\"echo " + std::string(2000, 'a') + "\"");
    CHECK(PromptNeedsPc(f.LastHb().prompt));
    CHECK(f.link.OnApprovalDecision("p", "approved", f.now) == DecisionResult::Blocked);
    // Una herramienta con nombre larguísimo, también.
    Fixture g;
    g.Connect();
    g.Prompt("\"p\"", std::string(300, 'T'), "\"ls\"");
    CHECK(PromptNeedsPc(g.LastHb().prompt));
}

// ---------------------------------------------------------------------------
// Decisiones

TEST(buddy_approved_sends_once_with_the_exact_id) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_1\"", "Bash", "\"npm test\"");
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::SentOnce);
    CHECK_EQ(f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_1\",\"decision\":\"once\"}\n"));
    CHECK_EQ(static_cast<int>(f.link.stats().approved), 1);
    CHECK_EQ(f.sink.stats_saves, 1);
    // Ya contestado: aunque la PC todavía lo mande, no se contesta otra vez.
    f.Prompt("\"req_1\"", "Bash", "\"npm test\"");
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Stale);
    CHECK(f.link.OnApprovalDecision("req_1", "denied", f.now) == DecisionResult::Stale);
    CHECK_EQ(static_cast<int>(f.sink.sent.size()), 1);
}

TEST(buddy_denied_sends_deny_and_pc_outcomes_send_nothing) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_2\"", "Bash", "\"rm -rf build\"");
    CHECK(f.link.OnApprovalDecision("req_2", "needs_pc", f.now) == DecisionResult::LeftToPc);
    CHECK(f.link.OnApprovalDecision("req_2", "no_decision", f.now) == DecisionResult::LeftToPc);
    CHECK(f.link.OnApprovalDecision("req_2", "maybe", f.now) == DecisionResult::Unknown);
    CHECK(f.link.OnApprovalDecision("req_2", nullptr, f.now) == DecisionResult::Unknown);
    CHECK(f.sink.sent.empty());
    // Rechazar algo destructivo desde el aparato sí vale.
    CHECK(f.link.OnApprovalDecision("req_2", "denied", f.now) == DecisionResult::SentDeny);
    CHECK_EQ(f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_2\",\"decision\":\"deny\"}\n"));
    CHECK_EQ(static_cast<int>(f.link.stats().denied), 1);
}

TEST(buddy_destructive_is_never_approved_even_if_the_director_says_so) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_3\"", "Bash", "\"git push --force origin main\"");
    CHECK(f.link.OnApprovalDecision("req_3", "approved", f.now) == DecisionResult::Blocked);
    CHECK(f.sink.sent.empty());
    // La PC cambia el texto del mismo permiso por uno inocente: sigue en la compu.
    f.Prompt("\"req_3\"", "Bash", "\"ls\"");
    CHECK(f.LastHb().prompt.pc_destructive);
    CHECK(f.link.OnApprovalDecision("req_3", "approved", f.now) == DecisionResult::Blocked);
    CHECK(f.sink.sent.empty());
    CHECK_EQ(static_cast<int>(f.link.stats().approved), 0);
    // Un permiso nuevo (otro id) empieza de cero.
    f.Prompt("\"req_4\"", "Bash", "\"ls\"");
    CHECK(!f.LastHb().prompt.pc_destructive);
    CHECK(f.link.OnApprovalDecision("req_4", "approved", f.now) == DecisionResult::SentOnce);
}

TEST(buddy_decisions_for_other_or_closed_prompts_are_dropped) {
    Fixture f;
    f.Connect();
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Stale);
    f.Prompt("\"req_1\"", "Bash", "\"ls\"");
    CHECK(f.link.OnApprovalDecision("req_9", "approved", f.now) == DecisionResult::Stale);
    CHECK(f.link.OnApprovalDecision(nullptr, "approved", f.now) == DecisionResult::Stale);
    f.Line("{\"total\":1,\"running\":1,\"waiting\":0}");  // la PC lo resolvió
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Stale);
    CHECK(f.sink.sent.empty());
}

TEST(buddy_ids_are_echoed_exactly) {
    Fixture f;
    f.Connect();
    // Con escapes: vuelve tal cual vino.
    f.Prompt("\"req_\\u00e9\\\"x\\/y\"", "Bash", "\"ls\"");
    CHECK_STR(f.LastHb().prompt.id, "req_\xC3\xA9\"x/y");
    CHECK(f.link.OnApprovalDecision("req_\xC3\xA9\"x/y", "approved", f.now) == DecisionResult::SentOnce);
    CHECK_EQ(f.LastSent(),
             std::string("{\"cmd\":\"permission\",\"id\":\"req_\\u00e9\\\"x\\/y\",\"decision\":\"once\"}\n"));
    // Más largo que lo que guarda el director (47): viaja con alias.
    const std::string long_id = "toolu_" + std::string(80, 'k');
    f.Prompt("\"" + long_id + "\"", "Bash", "\"ls\"");
    const std::string alias = f.LastHb().prompt.id;
    CHECK(alias.size() < kPromptIdMax && alias[0] == '~');
    CHECK_EQ(std::string(f.link.pending_director_id()), alias);
    CHECK(f.link.OnApprovalDecision(alias.c_str(), "denied", f.now) == DecisionResult::SentDeny);
    CHECK(f.LastSent().find("\"id\":\"" + long_id + "\"") != std::string::npos);
    // Más largo de lo que se puede devolver: se ve, pero decide la PC.
    const std::string huge_id(400, 'h');
    f.Prompt("\"" + huge_id + "\"", "Bash", "\"ls\"");
    CHECK(f.LastHb().prompt.pc_destructive);
    const std::string alias2 = f.LastHb().prompt.id;
    CHECK(f.link.OnApprovalDecision(alias2.c_str(), "denied", f.now) == DecisionResult::Stale);
    // Con NUL: alias, y se devuelve el id crudo.
    f.Prompt("\"a\\u0000b\"", "Bash", "\"ls\"");
    const std::string alias3 = f.LastHb().prompt.id;
    CHECK(alias3[0] == '~');
    CHECK(f.link.OnApprovalDecision(alias3.c_str(), "denied", f.now) == DecisionResult::SentDeny);
    CHECK(f.LastSent().find("\"id\":\"a\\u0000b\"") != std::string::npos);
    // "r-..." es del relay (la placa le ofrece primero esas decisiones): uno
    // de Claude Desktop así viaja con alias y su decisión vuelve por acá.
    f.Prompt("\"r-desktop\"", "Bash", "\"ls\"");
    const std::string alias4 = f.LastHb().prompt.id;
    CHECK(alias4[0] == '~');
    CHECK(f.link.OnApprovalDecision(alias4.c_str(), "approved", f.now) == DecisionResult::SentOnce);
    CHECK(f.LastSent().find("\"id\":\"r-desktop\"") != std::string::npos);
}

TEST(buddy_nothing_is_sent_without_an_encrypted_link) {
    Fixture f;
    f.Connect(/*secure=*/false);
    f.Prompt("\"req_1\"", "Bash", "\"ls\"");
    CHECK(f.sink.heartbeats.empty());
    CHECK(f.link.counters().bytes_without_encryption > 0);
    f.Line("{\"cmd\":\"status\"}");
    CHECK(f.sink.sent.empty());
    f.link.SetSecure(true);
    f.Prompt("\"req_1\"", "Bash", "\"ls\"");
    f.link.SetSecure(false);
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::NotConnected);
    CHECK(f.sink.sent.empty());
    // Sin conexión, nada.
    Fixture g;
    g.link.SetSecure(true);
    CHECK(!g.link.secure());
    g.Line("{\"cmd\":\"status\"}");
    CHECK(g.sink.sent.empty());
}

// Lo que lee el relay (clawdin_buddy_ble_connected) para no duplicar permisos.
TEST(buddy_desktop_alive_needs_encryption_and_a_fresh_snapshot) {
    Fixture f;
    const std::string snapshot = "{\"total\":1,\"running\":0,\"waiting\":0}";
    CHECK(!f.link.desktop_alive());
    f.Connect(/*secure=*/false);
    f.Line(snapshot);
    CHECK(!f.link.desktop_alive());  // sin cifrar no cuenta
    f.link.SetSecure(true);
    CHECK(!f.link.desktop_alive());  // cifrado, pero todavía sin foto
    f.Line(snapshot);
    CHECK(f.link.desktop_alive());
    f.now += 30001;
    f.link.Tick(f.now);
    CHECK(!f.link.desktop_alive());  // 30 s sin fotos
    f.Line(snapshot);
    CHECK(f.link.desktop_alive());
    f.link.OnDisconnected(f.now);
    CHECK(!f.link.desktop_alive());
}

TEST(buddy_send_failure_is_reported_and_not_counted) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_1\"", "Bash", "\"ls\"");
    f.sink.send_ok = false;
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::SendFailed);
    CHECK_EQ(static_cast<int>(f.link.stats().approved), 0);
}

// ---------------------------------------------------------------------------
// Turnos

TEST(buddy_turn_completed_only_when_the_assistant_stops) {
    Fixture f;
    f.Connect();
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"Listo\"}]}");
    CHECK_EQ(f.sink.turns, 1);
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"Corro\"},"
           "{\"type\":\"tool_use\",\"id\":\"toolu_1\",\"name\":\"Bash\",\"input\":{\"command\":\"npm test\"}}]}");
    CHECK_EQ(f.sink.turns, 1);  // sigue trabajando
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"tool_use_id\":\"toolu_1\","
           "\"content\":\"ok\"}]}");
    CHECK_EQ(f.sink.turns, 1);
    CHECK_EQ(f.sink.failed, 0);
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\"}");  // sin content
    CHECK_EQ(f.sink.turns, 2);
    f.Line("{\"evt\":\"otra_cosa\"}");
    CHECK_EQ(f.sink.turns, 2);
    CHECK(f.sink.sent.empty());
}

TEST(buddy_failed_commands_from_the_turn_content) {
    Fixture f;
    f.Connect();
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"tool_use_id\":\"t1\","
           "\"is_error\":true,\"content\":\"Exit code 1\\nnpm ERR! test failed\"}]}");
    CHECK_EQ(f.sink.failed, 1);
    // Con el content como lista de bloques.
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":true,"
           "\"content\":[{\"type\":\"text\",\"text\":\"Exit code 2\"}]},{\"type\":\"tool_result\",\"is_error\":true,"
           "\"content\":\"Exit code 3\"}]}");
    CHECK_EQ(f.sink.failed, 2);  // uno por evento
    // Un "no" de la persona no es un comando que falló.
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":true,"
           "\"content\":\"The user doesn't want to proceed with this tool use. The tool use was rejected.\"}]}");
    CHECK_EQ(f.sink.failed, 2);
    // is_error false, o que no es booleano: nada.
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":false},"
           "{\"type\":\"tool_result\",\"is_error\":\"true\"}]}");
    CHECK_EQ(f.sink.failed, 2);
}

TEST(buddy_failure_right_after_a_device_deny_is_not_a_failure) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_1\"", "Bash", "\"ls\"");
    CHECK(f.link.OnApprovalDecision("req_1", "denied", f.now) == DecisionResult::SentDeny);
    const std::string err =
        "{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":true,"
        "\"content\":\"Error\"}]}";
    f.now += 2000;
    f.Line(err);
    CHECK_EQ(f.sink.failed, 0);
    f.now += 4000;
    f.Line(err);
    CHECK_EQ(f.sink.failed, 1);
}

// ---------------------------------------------------------------------------
// Hora

TEST(buddy_time_sync_only_when_the_clock_is_not_set) {
    Fixture f;
    f.Connect();
    f.Line("{\"time\":[1775731234,-10800]}");
    CHECK_EQ(static_cast<int>(f.sink.clocks.size()), 1);
    CHECK(!f.sink.clocks.empty() && f.sink.clocks[0] == 1775731234 - 10800);
    f.Line("{\"time\":[1775739999,-10800]}");  // ya está en hora (el OTA manda)
    CHECK_EQ(static_cast<int>(f.sink.clocks.size()), 1);
    f.sink.clock_set = false;
    const char* bad[] = {
        "{\"time\":[1775731234]}",
        "{\"time\":[1775731234,-10800,1]}",
        "{\"time\":[\"1775731234\",0]}",
        "{\"time\":[1775731234.5,0]}",
        "{\"time\":[100,0]}",
        "{\"time\":[1775731234,999999]}",
        "{\"time\":\"ayer\"}",
    };
    for (const char* line : bad) f.Line(line);
    CHECK_EQ(static_cast<int>(f.sink.clocks.size()), 1);
    CHECK(f.sink.sent.empty());
    CHECK(f.sink.heartbeats.empty());
}

// ---------------------------------------------------------------------------
// Comandos

TEST(buddy_status_ack_has_the_reference_shape) {
    Fixture f;
    f.Connect();
    f.Line("{\"cmd\":\"owner\",\"name\":\"Ezequiel\"}");
    f.Prompt("\"p\"", "Bash", "\"ls\"");
    f.link.OnApprovalDecision("p", "approved", f.now);
    f.Line("{\"cmd\":\"status\"}");
    const std::string line = f.LastSent();
    CHECK(AckIs(line, "status", true));
    std::string storage;
    const json::Value root = ParseLine(line, &storage);
    const json::Value data = json::Get(root, "data");
    CHECK(data.is(json::Type::Object));
    CHECK_EQ(Str(json::Get(data, "name")), std::string("Clawdin"));
    CHECK_EQ(Str(json::Get(data, "owner")), std::string("Ezequiel"));
    bool sec = false;
    CHECK(json::AsBool(json::Get(data, "sec"), &sec) && sec);
    int64_t v = 0;
    const json::Value bat = json::Get(data, "bat");
    CHECK(json::AsInt64(json::Get(bat, "pct"), &v) && v == 87);
    bool usb = false;
    CHECK(json::AsBool(json::Get(bat, "usb"), &usb) && usb);
    CHECK(!json::Get(bat, "mV").valid());  // no se sabe: se omite
    const json::Value sys = json::Get(data, "sys");
    CHECK(json::AsInt64(json::Get(sys, "up"), &v) && v == 8412);
    CHECK(json::AsInt64(json::Get(sys, "heap"), &v) && v == 84200);
    const json::Value stats = json::Get(data, "stats");
    CHECK(json::AsInt64(json::Get(stats, "appr"), &v) && v == 1);
    CHECK(json::AsInt64(json::Get(stats, "deny"), &v) && v == 0);
    CHECK(json::AsInt64(json::Get(stats, "lvl"), &v) && v == 5);
}

TEST(buddy_name_owner_and_unpair_are_acked) {
    Fixture f;
    f.Connect();
    f.Line("{\"cmd\":\"name\",\"name\":\"Clawd\"}");
    CHECK(AckIs(f.LastSent(), "name", true));
    CHECK(!f.sink.names.empty() && f.sink.names.back() == "Clawd");
    f.Line("{\"cmd\":\"owner\",\"name\":\"Felix\"}");
    CHECK(AckIs(f.LastSent(), "owner", true));
    CHECK(!f.sink.owners.empty() && f.sink.owners.back() == "Felix");
    // Muy largo: se guarda cortado sin partir un carácter (á son 2 bytes).
    std::string accents;
    for (int i = 0; i < 40; i++) accents += "\\u00e1";
    f.Line("{\"cmd\":\"name\",\"name\":\"" + accents + "\"}");
    CHECK(AckIs(f.LastSent(), "name", true));
    CHECK_EQ(static_cast<int>(f.sink.names.back().size()), 32);
    // Sin nombre, vacío o con controles: ok:false con error.
    const char* bad[] = {"{\"cmd\":\"name\"}", "{\"cmd\":\"name\",\"name\":\"\"}", "{\"cmd\":\"name\",\"name\":7}",
                         "{\"cmd\":\"owner\",\"name\":\"a\\u0000b\"}"};
    for (const char* line : bad) {
        const size_t before = f.sink.names.size() + f.sink.owners.size();
        f.Line(line);
        const bool is_owner = std::strstr(line, "owner") != nullptr;
        CHECK(AckIs(f.LastSent(), is_owner ? "owner" : "name", false));
        CHECK(f.LastSent().find("\"error\":") != std::string::npos);
        CHECK_EQ(static_cast<int>(f.sink.names.size() + f.sink.owners.size()), static_cast<int>(before));
    }
    f.Line("{\"cmd\":\"unpair\"}");
    CHECK(AckIs(f.LastSent(), "unpair", true));
    CHECK_EQ(f.sink.clear_bonds, 1);
    f.sink.clear_bonds_ok = false;
    f.Line("{\"cmd\":\"unpair\"}");
    CHECK(AckIs(f.LastSent(), "unpair", false));
}

TEST(buddy_folder_push_and_unknown_commands_get_ok_false) {
    Fixture f;
    f.Connect();
    const char* folder[] = {"{\"cmd\":\"char_begin\",\"name\":\"bufo\",\"total\":184320}",
                            "{\"cmd\":\"file\",\"path\":\"../../etc/passwd\",\"size\":4}",
                            "{\"cmd\":\"chunk\",\"d\":\"AAAA\"}", "{\"cmd\":\"file_end\"}", "{\"cmd\":\"char_end\"}"};
    const char* names[] = {"char_begin", "file", "chunk", "file_end", "char_end"};
    for (int i = 0; i < 5; i++) {
        f.Line(folder[i]);
        CHECK(AckIs(f.LastSent(), names[i], false));
        CHECK(f.LastSent().find("Clawdin no recibe archivos") != std::string::npos);
    }
    f.Line("{\"cmd\":\"species\",\"idx\":3}");
    CHECK(AckIs(f.LastSent(), "species", false));
    CHECK(f.LastSent().find("comando desconocido") != std::string::npos);
    // "permission" es lo que manda el aparato, no la PC.
    f.Line("{\"cmd\":\"permission\",\"id\":\"x\",\"decision\":\"once\"}");
    CHECK(AckIs(f.LastSent(), "permission", false));
    // El cmd vuelve tal cual, con sus escapes.
    f.Line("{\"cmd\":\"ra\\\"ro\"}");
    CHECK(AckIs(f.LastSent(), "ra\"ro", false));
    const size_t sent = f.sink.sent.size();
    // Un cmd que no es string, o larguísimo: no se puede contestar igual.
    f.Line("{\"cmd\":5}");
    f.Line("{\"cmd\":\"" + std::string(100, 'c') + "\"}");
    CHECK_EQ(static_cast<int>(f.sink.sent.size()), static_cast<int>(sent));
    CHECK_EQ(static_cast<int>(f.link.counters().unknown_commands), 3);
}

// ---------------------------------------------------------------------------
// Líneas malformadas y gigantes

TEST(buddy_malformed_and_giant_lines_do_not_break_anything) {
    Fixture f(4097 + 512);  // un turn de 4 KB entra
    f.Connect();
    f.Feed("esto no es json\n{\"total\":\n[1,2,3]\n\"hola\"\n{\"total\":1,}\n\x01\x02\xff\n");
    CHECK_EQ(static_cast<int>(f.link.counters().invalid_json), 6);
    CHECK(f.sink.heartbeats.empty());
    // Un turn de 4 KB pasa.
    std::string big = "{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"";
    big += std::string(4096 - big.size() - 4, 'a');
    big += "\"}]}";
    CHECK_EQ(static_cast<int>(big.size()), 4096);
    for (size_t i = 0; i < big.size(); i += 182) f.Feed(big.substr(i, 182));
    f.Feed("\n");
    CHECK_EQ(f.sink.turns, 1);
    // Uno de 50 KB se tira entero y lo que sigue funciona.
    std::string giant = "{\"total\":9,\"msg\":\"" + std::string(50000, 'g') + "\"}\n";
    for (size_t i = 0; i < giant.size(); i += 244) f.Feed(giant.substr(i, 244));
    CHECK(f.sink.heartbeats.empty());
    CHECK_EQ(static_cast<int>(f.link.assembler().lines_dropped_too_long()), 1);
    f.Line("{\"total\":1,\"running\":1,\"waiting\":0}");
    CHECK_EQ(static_cast<int>(f.sink.heartbeats.size()), 1);
    f.Line("{\"cmd\":\"status\"}");
    CHECK(AckIs(f.LastSent(), "status", true));
    // JSON válido que no es nada conocido.
    f.Line("{\"hola\":1}");
    CHECK_EQ(static_cast<int>(f.link.counters().ignored), 1);
}

TEST(buddy_random_bytes_never_crash_and_replies_are_valid_json) {
    Fixture f(2048);
    f.Connect();
    uint32_t seed = 12345;
    auto rnd = [&seed]() {
        seed = seed * 1664525u + 1013904223u;
        return seed >> 8;
    };
    const std::string seeds[] = {
        "{\"total\":3,\"running\":1,\"waiting\":1,\"tokens\":5,\"prompt\":{\"id\":\"req_1\",\"tool\":\"Bash\",\"hint\":\"ls\"}}\n",
        "{\"cmd\":\"status\"}\n",
        "{\"cmd\":\"name\",\"name\":\"Clawd\"}\n",
        "{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":true,\"content\":\"x\"}]}\n",
        "{\"time\":[1775731234,-10800]}\n",
    };
    for (int round = 0; round < 3000; round++) {
        std::string s = seeds[rnd() % 5];
        const int flips = static_cast<int>(rnd() % 4);
        for (int k = 0; k < flips; k++) s[rnd() % s.size()] = static_cast<char>(rnd() & 0xFF);
        if (rnd() % 7 == 0) s = std::string(rnd() % 300, static_cast<char>(rnd() & 0xFF));
        size_t pos = 0;
        while (pos < s.size()) {
            const size_t n = 1 + rnd() % 64;
            f.Feed(s.substr(pos, n));
            pos += n;
        }
        if (rnd() % 50 == 0) {
            f.now += 31000;
            f.link.Tick(f.now);
        }
        f.now += 10;
    }
    f.Line("");
    int invalid = 0;
    for (const auto& line : f.sink.sent) {
        std::string storage;
        if (!ParseLine(line, &storage).valid() || line.back() != '\n') invalid++;
    }
    CHECK_EQ(invalid, 0);
    CHECK(!f.sink.sent.empty());
    CHECK(f.link.counters().lines > 1000);
}

// ---------------------------------------------------------------------------
// Silencio y desconexión

TEST(buddy_thirty_seconds_without_snapshot_is_a_disconnection) {
    Fixture f;
    f.Connect();
    f.link.Tick(f.now + 60000);
    CHECK_EQ(f.sink.lost, 0);  // sin ninguna foto no hay nada que avisar
    f.Line("{\"total\":1,\"running\":1,\"waiting\":0}");
    f.link.Tick(f.now + 29999);
    CHECK_EQ(f.sink.lost, 0);
    // Los turnos y comandos no cuentan como foto.
    f.now += 20000;
    f.Line("{\"cmd\":\"status\"}");
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\"}");
    f.link.Tick(f.now + 10000);
    CHECK_EQ(f.sink.lost, 1);
    f.link.Tick(f.now + 50000);
    CHECK_EQ(f.sink.lost, 1);  // una vez
    // Vuelve una foto: otra vez en marcha.
    f.now += 60000;
    f.Prompt("\"p\"", "Bash", "\"ls\"");
    CHECK(f.link.prompt_pending());
    f.link.Tick(f.now + 30000);
    CHECK_EQ(f.sink.lost, 2);
    CHECK(!f.link.prompt_pending());
    CHECK(f.link.OnApprovalDecision("p", "approved", f.now) == DecisionResult::Stale);
    // El reloj de 32 bits da la vuelta.
    f.now = 0xFFFFF000u;
    f.Line("{\"total\":1}");
    f.link.Tick(0x00001000u);
    CHECK_EQ(f.sink.lost, 2);
    f.link.Tick(0x00001000u + 30000);
    CHECK_EQ(f.sink.lost, 3);
}

TEST(buddy_disconnect_reports_once_and_resets) {
    Fixture f;
    f.Connect();
    f.Prompt("\"p\"", "Bash", "\"ls\"");
    f.Feed("{\"total\":");  // media línea
    f.link.OnDisconnected(f.now);
    CHECK_EQ(f.sink.lost, 1);
    CHECK(!f.link.connected() && !f.link.secure());
    CHECK(f.link.OnApprovalDecision("p", "approved", f.now) == DecisionResult::NotConnected);
    f.link.OnDisconnected(f.now);
    CHECK_EQ(f.sink.lost, 1);
    // Reconecta: lo de antes no se pega con lo nuevo.
    f.Connect();
    f.Line("1,\"running\":0}");
    CHECK_EQ(static_cast<int>(f.sink.heartbeats.size()), 1);  // sólo la del principio
    f.Line("{\"total\":1,\"running\":0}");
    CHECK_EQ(static_cast<int>(f.sink.heartbeats.size()), 2);
    // Desconexión después del timeout: no se avisa dos veces.
    f.link.Tick(f.now + 30000);
    CHECK_EQ(f.sink.lost, 2);
    f.link.OnDisconnected(f.now + 31000);
    CHECK_EQ(f.sink.lost, 2);
}

// ---------------------------------------------------------------------------
// Flujo completo con el director de verdad

namespace {

struct Flow {
    uint32_t now = 1000;
    GestureDirector director;
    Fixture f;
    std::vector<ApprovalDecision> decisions;
    std::vector<DecisionResult> results;

    Flow() {
        f.sink.director = &director;
        f.sink.now = &now;
        director.Tick(now);
        f.now = now;
        f.Connect();
    }

    // Lo que hace la tarea de la cara con cada decisión: llama a
    // clawdin_on_approval_decision, que la capa BLE pasa al BuddyLink.
    void Pump() {
        FaceCommand cmd;
        while (director.PollCommand(&cmd)) {
        }
        ApprovalDecision d;
        while (director.PollApproval(&d)) {
            decisions.push_back(d);
            results.push_back(f.link.OnApprovalDecision(d.prompt_id, ApprovalOutcomeName(d.outcome), now));
        }
    }

    void Advance(uint32_t ms) {
        for (uint32_t t = 0; t < ms; t += 33) {
            now += 33;
            director.Tick(now);
            Pump();
        }
        f.now = now;
    }

    void Heartbeat(const std::string& line) {
        f.now = now;
        f.Line(line);
        Pump();
    }

    void RingDrag() {
        const float radius = 10.5f;
        auto pt = [&](float deg, float* x, float* y) {
            *x = 12.0f + radius * std::cos(deg * kPi / 180.0f);
            *y = 12.0f + radius * std::sin(deg * kPi / 180.0f);
        };
        float x, y;
        pt(-90.0f, &x, &y);
        director.OnTouchDown(x, y, now);
        for (int i = 1; i <= 30; i++) {
            now += 30;
            pt(-90.0f + 200.0f * i / 30, &x, &y);
            director.OnTouchMove(x, y, now);
            director.Tick(now);
            Pump();
        }
        now += 10;
        director.OnTouchUp(x, y, now);
        Pump();
        f.now = now;
    }

    void HoldBoot() {
        director.OnBootDown(now);
        Advance(1100);
        director.OnBootUp(now);
        Pump();
    }
};

}  // namespace

TEST(buddy_flow_ring_approves_a_safe_command) {
    Flow w;
    w.Heartbeat("{\"total\":1,\"running\":0,\"waiting\":1,\"prompt\":{\"id\":\"req_ok\",\"tool\":\"Bash\",\"hint\":\"npm test\"}}");
    CHECK(w.director.prompt_open());
    w.Advance(700);  // la guarda de 600 ms
    w.RingDrag();
    CHECK_EQ(static_cast<int>(w.decisions.size()), 1);
    CHECK(!w.results.empty() && w.results[0] == DecisionResult::SentOnce);
    CHECK_EQ(w.f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_ok\",\"decision\":\"once\"}\n"));
    // La PC todavía no se enteró y repite la foto: no se reabre ni se contesta de nuevo.
    w.Heartbeat("{\"total\":1,\"running\":0,\"waiting\":1,\"prompt\":{\"id\":\"req_ok\",\"tool\":\"Bash\",\"hint\":\"npm test\"}}");
    w.Advance(700);
    w.RingDrag();
    CHECK_EQ(static_cast<int>(w.f.sink.sent.size()), 1);
}

TEST(buddy_flow_destructive_never_approved_from_the_device) {
    const char* hints[] = {"rm -rf build", "git push --force origin main", "git reset --hard HEAD~3",
                           "Remove-Item -Recurse C:\\\\proyecto", "dd if=/dev/zero of=/dev/sda"};
    for (const char* hint : hints) {
        Flow w;
        w.Heartbeat(std::string("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_x\",\"tool\":\"Bash\",\"hint\":\"") +
                    hint + "\"}}");
        CHECK(w.director.prompt_destructive());
        w.Advance(700);
        w.RingDrag();
        w.Advance(3000);
        w.RingDrag();
        // El director dijo "needs_pc" (en_la_compu) y no se mandó nada.
        bool any_once = false;
        for (const auto& line : w.f.sink.sent) any_once = any_once || line.find("\"once\"") != std::string::npos;
        CHECK(!any_once);
        CHECK(w.f.sink.sent.empty());
        CHECK(!w.decisions.empty() && w.decisions[0].outcome == ApprovalOutcome::NeedsPc);
        for (auto r : w.results) CHECK(r == DecisionResult::LeftToPc);
        // Rechazar desde el aparato sí: BOOT 1 s.
        w.HoldBoot();
        CHECK(!w.f.sink.sent.empty());
        CHECK_EQ(w.f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_x\",\"decision\":\"deny\"}\n"));
    }
}

TEST(buddy_flow_pc_turns_a_safe_prompt_destructive) {
    Flow w;
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_y\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    w.Advance(700);
    // Antes de girar, la PC cambia el comando del mismo permiso.
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_y\",\"tool\":\"Bash\",\"hint\":\"rm -rf /\"}}");
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_y\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    w.Advance(700);
    w.RingDrag();
    CHECK(w.f.sink.sent.empty());
    CHECK(w.director.prompt_destructive());
}

TEST(buddy_flow_timeout_leaves_it_to_the_pc_and_silence_closes_the_prompt) {
    Flow w;
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_t\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    // La PC manda la foto cada 10 s; el director da "no_decision" a los 30 s.
    for (int i = 0; i < 4; i++) {
        w.Advance(10000);
        w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_t\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    }
    bool no_decision = false;
    for (const auto& d : w.decisions) no_decision = no_decision || d.outcome == ApprovalOutcome::NoDecision;
    CHECK(no_decision);
    CHECK(w.f.sink.sent.empty());
    // La PC se calla 30 s: desconectado, el permiso se cierra en el director.
    w.Advance(30100);
    w.f.link.Tick(w.now);
    CHECK_EQ(w.f.sink.lost, 1);
    CHECK(!w.director.prompt_open());
}

// ---------------------------------------------------------------------------
// Pedazos perdidos, ids con otros escapes, reconexiones, "completed",
// herramientas raras y el status.

namespace {

// Lo que hacen la tarea de NimBLE (escribe cada pedazo en la cola, o marca
// que se perdió) y clawdin_ble (DrainRing) en el aparato.
void FeedViaRing(Fixture* f, ByteRing* ring, const std::string& line, size_t piece, int drop_index,
                 bool drain_each = true) {
    std::atomic<bool> secure{true};
    int index = 0;
    for (size_t off = 0; off < line.size(); off += piece, index++) {
        const size_t n = line.size() - off < piece ? line.size() - off : piece;
        if (index == drop_index) {
            ring->MarkLost(n);  // como GattAccess cuando no entra o no se pudo copiar
        } else {
            ring->Write(reinterpret_cast<const uint8_t*>(line.data()) + off, n);
        }
        if (drain_each) f->link.DrainRing(ring, &secure, f->now);
    }
    f->link.DrainRing(ring, &secure, f->now);
}

const char* const kSpliceLine =
    "{\"total\":1,\"running\":0,\"waiting\":1,\"prompt\":{\"id\":\"req_1\",\"tool\":\"Bash\","
    "\"hint\":\"git status && rm -rf ~/proyecto && echo listo\"}}\n";

}  // namespace

TEST(buddy_lost_piece_never_splices_a_shorter_command) {
    // Sin perder nada, llega entero (y es destructivo).
    {
        Fixture f;
        f.Connect();
        std::vector<uint8_t> storage(1024);
        ByteRing ring(storage.data(), static_cast<uint32_t>(storage.size()));
        FeedViaRing(&f, &ring, kSpliceLine, 20, -1);
        CHECK(!f.sink.heartbeats.empty() && f.LastHb().has_prompt);
        CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Blocked);
    }
    // Se pierde un pedazo (MTU 23: de a 20 bytes). Con el de "git status &&
    // rm -rf", pegar lo de antes con lo de después daría hint=" ~/proyecto &&
    // echo listo": JSON válido, sin rm, aprobable. No tiene que llegar nada.
    const int pieces = static_cast<int>((std::strlen(kSpliceLine) + 19) / 20);
    CHECK_EQ(pieces, 7);
    for (int drop = 0; drop < pieces; drop++) {
        Fixture f;
        f.Connect();
        std::vector<uint8_t> storage(1024);
        ByteRing ring(storage.data(), static_cast<uint32_t>(storage.size()));
        FeedViaRing(&f, &ring, kSpliceLine, 20, drop);
        CHECK(f.sink.heartbeats.empty());
        CHECK(!f.link.prompt_pending());
        CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Stale);
        CHECK(f.sink.sent.empty());
        CHECK_EQ(static_cast<int>(f.link.counters().rx_gaps), 1);
        // Las fotos siguientes (cada 10 s) llegan enteras: destructivo, a la
        // compu. Si el pedazo perdido traía el '\n', la siguiente también se
        // descarta (no se sabe dónde empezaba): por eso dos.
        FeedViaRing(&f, &ring, kSpliceLine, 20, -1);
        FeedViaRing(&f, &ring, kSpliceLine, 20, -1);
        CHECK(!f.sink.heartbeats.empty() && f.LastHb().prompt.pc_destructive);
        CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Blocked);
        CHECK(f.sink.sent.empty());
    }
    // La cola se llena de verdad (clawdin_ble trabada): lo que no entró se
    // pierde y la línea cortada no llega, aunque lo demás entre después.
    {
        Fixture f;
        f.Connect();
        uint8_t storage[64];
        ByteRing ring(storage, sizeof(storage));
        FeedViaRing(&f, &ring, kSpliceLine, 20, -1, /*drain_each=*/false);
        CHECK(ring.dropped_bytes() > 0);
        CHECK(f.sink.heartbeats.empty());
        // Ya con lugar, todo sigue normal. El '\n' de la línea cortada se
        // perdió: lo que llega hasta el próximo '\n' también se tira.
        f.Line("{\"total\":1,\"running\":1,\"waiting\":0}");
        CHECK(f.sink.heartbeats.empty());
        f.Line("{\"total\":1,\"running\":1,\"waiting\":0}");
        CHECK_EQ(static_cast<int>(f.sink.heartbeats.size()), 1);
    }
}

TEST(buddy_same_id_with_other_escapes_is_the_same_prompt) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_1\"", "Bash", "\"rm -rf /\"");
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Blocked);
    // El mismo id escrito de otra forma, con un comando inocente: sigue
    // siendo el mismo permiso destructivo.
    f.Prompt("\"req_\\u0031\"", "Bash", "\"ls\"");
    CHECK_STR(f.LastHb().prompt.id, "req_1");
    CHECK(f.LastHb().prompt.pc_destructive);
    CHECK(f.link.OnApprovalDecision("req_1", "approved", f.now) == DecisionResult::Blocked);
    CHECK(f.sink.sent.empty());
    // Rechazarlo devuelve el id como vino la primera vez.
    CHECK(f.link.OnApprovalDecision("req_1", "denied", f.now) == DecisionResult::SentDeny);
    CHECK_EQ(f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_1\",\"decision\":\"deny\"}\n"));
}

TEST(buddy_destructive_is_remembered_across_reconnections) {
    Fixture f;
    f.Connect();
    f.Prompt("\"req_d\"", "Bash", "\"git reset --hard HEAD~3\"");
    f.link.OnDisconnected(f.now);
    f.Connect();
    f.Prompt("\"req_d\"", "Bash", "\"ls\"");
    CHECK(f.LastHb().prompt.pc_destructive);
    CHECK(f.link.OnApprovalDecision("req_d", "approved", f.now) == DecisionResult::Blocked);
    CHECK(f.sink.sent.empty());
    // Otro id, de cero.
    f.Prompt("\"req_e\"", "Bash", "\"ls\"");
    CHECK(!f.LastHb().prompt.pc_destructive);
}

TEST(buddy_missing_or_odd_tool_and_raw_controls_are_never_approvable) {
    const char* lines[] = {
        "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"hint\":\"ls\"}}",              // sin tool
        "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"tool\":42,\"hint\":\"ls\"}}",  // no es string
        "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"tool\":\"\",\"hint\":\"ls\"}}",  // vacía
        "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"tool\":\"Bash\",\"hint\":\"ls \x7f\"}}",  // DEL crudo
        "{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"p\",\"tool\":\"Bash\",\"hint\":\"ls \xC2\x9B"
        "2K\"}}",  // C1 crudo
    };
    for (const char* line : lines) {
        Fixture f;
        f.Connect();
        f.Line(line);
        CHECK(!f.sink.heartbeats.empty() && f.LastHb().has_prompt);
        CHECK(!f.sink.heartbeats.empty() && f.LastHb().prompt.pc_destructive);
        CHECK(f.link.OnApprovalDecision("p", "approved", f.now) == DecisionResult::Blocked);
        CHECK(f.sink.sent.empty());
    }
}

TEST(buddy_completed_in_the_snapshot_is_the_end_of_turn) {
    Fixture f;
    f.Connect();
    f.Line("{\"total\":1,\"running\":1,\"waiting\":0,\"completed\":false}");
    CHECK_EQ(f.sink.turns, 0);
    f.Line("{\"total\":1,\"running\":0,\"waiting\":0,\"completed\":true}");
    CHECK_EQ(f.sink.turns, 1);
    f.Line("{\"total\":1,\"running\":0,\"waiting\":0,\"completed\":true}");  // la misma foto, 10 s después
    CHECK_EQ(f.sink.turns, 1);
    // Con "completed" en las fotos, el evento turn ya no festeja (un texto
    // antes de un tool_use no es el fin del turno), pero sí avisa las fallas.
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"Ahora corro\"}]}");
    CHECK_EQ(f.sink.turns, 1);
    f.Line("{\"evt\":\"turn\",\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"is_error\":true,"
           "\"content\":\"exit code 1\"}]}");
    CHECK_EQ(f.sink.failed, 1);
    f.Line("{\"total\":1,\"running\":1,\"waiting\":0,\"completed\":false}");
    f.Line("{\"total\":1,\"running\":0,\"waiting\":0,\"completed\":true}");
    CHECK_EQ(f.sink.turns, 2);
    // Una conexión nueva vuelve a la regla del evento turn hasta ver "completed".
    f.link.OnDisconnected(f.now);
    f.Connect();
    f.Line("{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"Listo\"}]}");
    CHECK_EQ(f.sink.turns, 3);
}

TEST(buddy_status_extras_only_when_known) {
    Fixture f;
    f.Connect();
    f.Line("{\"cmd\":\"status\"}");
    {
        std::string storage;
        const json::Value sys = json::Get(json::Get(ParseLine(f.LastSent(), &storage), "data"), "sys");
        CHECK(sys.valid());
        CHECK(!json::Get(sys, "heap_psram").valid());
        CHECK(!json::Get(sys, "stk_ble").valid());
    }
    f.sink.heap_psram = 7000000;
    f.sink.stack_ble = 2100;
    f.Line("{\"cmd\":\"status\"}");
    std::string storage;
    const json::Value sys = json::Get(json::Get(ParseLine(f.LastSent(), &storage), "data"), "sys");
    int64_t v = 0;
    CHECK(json::AsInt64(json::Get(sys, "heap"), &v) && v == 84200);
    CHECK(json::AsInt64(json::Get(sys, "heap_psram"), &v) && v == 7000000);
    CHECK(json::AsInt64(json::Get(sys, "stk_ble"), &v) && v == 2100);
    CHECK(!json::Get(sys, "stk_host").valid());
}

TEST(buddy_flow_reconnect_reopens_the_same_prompt) {
    Flow w;
    const std::string hb =
        "{\"total\":1,\"running\":0,\"waiting\":1,\"prompt\":{\"id\":\"req_r\",\"tool\":\"Bash\",\"hint\":\"npm test\"}}";
    w.Heartbeat(hb);
    CHECK(w.director.prompt_open());
    w.Advance(2000);
    // Un corte de BLE (la coexistencia con el WiFi, por ejemplo).
    w.f.link.OnDisconnected(w.now);
    CHECK(!w.director.prompt_open());
    w.Advance(2000);
    w.f.Connect();
    w.Heartbeat(hb);  // Claude Desktop vuelve y manda el mismo permiso
    CHECK(w.director.prompt_open());
    w.Advance(700);
    w.RingDrag();
    CHECK(!w.results.empty() && w.results.back() == DecisionResult::SentOnce);
    CHECK_EQ(w.f.LastSent(), std::string("{\"cmd\":\"permission\",\"id\":\"req_r\",\"decision\":\"once\"}\n"));
    // Uno ya contestado no se reabre (el director lo recuerda).
    w.Heartbeat(hb);
    CHECK(!w.director.prompt_open());
}

TEST(buddy_flow_reconnect_keeps_a_destructive_prompt_on_the_pc) {
    Flow w;
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_z\",\"tool\":\"Bash\",\"hint\":\"rm -rf build\"}}");
    w.f.link.OnDisconnected(w.now);
    w.f.Connect();
    // Vuelve el mismo permiso con otro texto: sigue en la compu.
    w.Heartbeat("{\"total\":1,\"waiting\":1,\"prompt\":{\"id\":\"req_z\",\"tool\":\"Bash\",\"hint\":\"ls\"}}");
    CHECK(w.director.prompt_open());
    CHECK(w.director.prompt_destructive());
    w.Advance(700);
    w.RingDrag();
    CHECK(w.f.sink.sent.empty());
}
