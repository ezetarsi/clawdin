// La regla de los comandos cortados, igual por los dos caminos: desde Clawdin
// se aprueba, como mucho, lo que el cartel muestra entero ("<tool>: <hint>",
// kBannerMaxChars). La función (PromptFitsBanner, prompt_banner.h) y los dos
// caminos de punta a punta con el director de verdad: el relay
// (RelayBuddyAdapter) y BLE (BuddyLink). Lo que no entra: el giro contesta
// needs_pc y no aprueba; rechazar sí.
#include <cmath>
#include <cstring>
#include <functional>
#include <string>
#include <vector>

#include "buddy_protocol.h"
#include "gesture_director.h"
#include "mini_test.h"
#include "prompt_banner.h"
#include "relay_buddy_adapter.h"

using namespace clawdin;

namespace {

constexpr float kPi = 3.14159265f;

// "Bash: " + esto llega justo al largo máximo.
std::string FullHint() { return std::string(kBannerMaxChars - 6, 'x'); }
std::string OneMore() { return FullHint() + "y"; }
std::string Repeat(const char* s, size_t n) {
    std::string out;
    for (size_t i = 0; i < n; i++) out += s;
    return out;
}

// Un director con reloj, el giro por el anillo y el deslizar hacia abajo.
struct Desk {
    GestureDirector d;
    uint32_t now = 1000;
    std::vector<ApprovalDecision> decisions;
    std::function<void(const ApprovalDecision&)> on_decision;

    Desk() { d.Tick(now); }

    void Pump() {
        FaceCommand c;
        while (d.PollCommand(&c)) {
        }
        BoardAction b;
        while (d.PollAction(&b)) {
        }
        ApprovalDecision a;
        while (d.PollApproval(&a)) {
            decisions.push_back(a);
            if (on_decision) on_decision(a);
        }
    }
    void Advance(uint32_t ms) {
        for (uint32_t done = 0; done < ms; done += 33) {
            now += 33;
            d.Tick(now);
        }
        Pump();
    }
    void RingDrag() {
        auto pt = [](float deg, float* x, float* y) {
            *x = 12.0f + 10.5f * std::cos(deg * kPi / 180.0f);
            *y = 12.0f + 10.5f * std::sin(deg * kPi / 180.0f);
        };
        float x, y;
        pt(-90.0f, &x, &y);
        d.OnTouchDown(x, y, now);
        for (int i = 1; i <= 30; i++) {
            now += 30;
            pt(-90.0f + 200.0f * i / 30, &x, &y);
            d.OnTouchMove(x, y, now);
            d.Tick(now);
        }
        now += 10;
        d.OnTouchUp(x, y, now);
        Pump();
    }
    void SwipeDown() {
        d.OnTouchDown(12.0f, 5.0f, now);
        for (int i = 1; i <= 8; i++) {
            now += 30;
            d.OnTouchMove(12.0f, 5.0f + i, now);
        }
        now += 10;
        d.OnTouchUp(12.0f, 13.0f, now);
        Pump();
    }
    ApprovalOutcome Last() const { return decisions.back().outcome; }
};

// ---- relay: el adaptador contra el director ------------------------------

struct RelayDesk : relay::BuddyTarget {
    Desk desk;
    relay::RelayBuddyAdapter adapter{this, nullptr};
    void Heartbeat(const BuddyHeartbeat& hb) override { desk.d.OnBuddyHeartbeat(hb, desk.now); }
    void TurnCompleted() override { desk.d.OnBuddyTurnCompleted(desk.now); }

    void Ask(const std::string& tool, const std::string& hint) {
        adapter.ShowPrompt("r-1", tool.c_str(), hint.c_str());
        desk.Pump();
    }
};

// Lo que pasa con el giro y con el deslizar: "approved" / "needs_pc", "denied".
void RelayCase(const std::string& tool, const std::string& hint, bool approvable) {
    {
        RelayDesk r;
        r.Ask(tool, hint);
        CHECK(r.desk.d.prompt_open());
        CHECK_EQ(r.desk.d.prompt_destructive(), !approvable);
        r.desk.Advance(700);  // la guarda de 600 ms
        r.desk.RingDrag();
        CHECK_EQ(r.desk.decisions.size(), static_cast<size_t>(1));
        CHECK(r.desk.Last() == (approvable ? ApprovalOutcome::Approved : ApprovalOutcome::NeedsPc));
    }
    {
        RelayDesk r;
        r.Ask(tool, hint);
        r.desk.Advance(700);
        r.desk.SwipeDown();
        CHECK_EQ(r.desk.decisions.size(), static_cast<size_t>(1));
        CHECK(r.desk.Last() == ApprovalOutcome::Denied);  // rechazar siempre se puede
    }
}

// ---- BLE: BuddyLink (el núcleo de la capa) contra el director --------------

struct BleSink : BuddySink {
    GestureDirector* director = nullptr;
    uint32_t* now = nullptr;
    std::vector<std::string> sent;
    BuddyHeartbeat last;
    void OnHeartbeat(const BuddyHeartbeat& hb) override {
        last = hb;
        director->OnBuddyHeartbeat(hb, *now);
    }
    void OnTurnCompleted() override {}
    void OnTokens(uint64_t) override {}
    void OnCommandFailed() override {}
    void OnLinkLost() override { director->OnBuddyDisconnected(*now); }
    bool SendLine(const char* line, size_t len) override {
        sent.emplace_back(line, len);
        return true;
    }
    bool SetName(const char*) override { return true; }
    bool SetOwner(const char*) override { return true; }
    bool ClearBonds() override { return true; }
    bool ClockIsSet() override { return true; }
    void SetClock(int64_t) override {}
    void FillStatus(BuddyStatus*) override {}
};

struct BleDesk {
    Desk desk;
    BleSink sink;
    std::vector<char> buf = std::vector<char>(8192);
    BuddyLink link{&sink, buf.data(), buf.size()};
    std::vector<DecisionResult> results;

    BleDesk() {
        sink.director = &desk.d;
        sink.now = &desk.now;
        // Lo que hace la placa con cada decisión (clawdin_on_approval_decision).
        desk.on_decision = [this](const ApprovalDecision& a) {
            results.push_back(link.OnApprovalDecision(a.prompt_id, ApprovalOutcomeName(a.outcome), desk.now));
        };
        link.OnConnected(desk.now);
        link.SetSecure(true);
    }
    // tool y hint ya escritos como JSON (con comillas y escapes).
    void Ask(const std::string& tool_json, const std::string& hint_json) {
        const std::string line = "{\"total\":1,\"running\":0,\"waiting\":1,\"prompt\":{\"id\":\"req_1\",\"tool\":" +
                                 tool_json + ",\"hint\":" + hint_json + "}}\n";
        link.Feed(reinterpret_cast<const uint8_t*>(line.data()), line.size(), desk.now);
        desk.Pump();
    }
    bool Sent(const char* decision) const {
        const std::string want = std::string("\"decision\":\"") + decision + "\"";
        for (const auto& s : sink.sent) {
            if (s.find(want) != std::string::npos) return true;
        }
        return false;
    }
};

std::string Json(const std::string& s) { return "\"" + s + "\""; }

void BleCase(const std::string& tool_json, const std::string& hint_json, bool approvable) {
    {
        BleDesk b;
        b.Ask(tool_json, hint_json);
        CHECK(b.desk.d.prompt_open());
        CHECK_EQ(b.desk.d.prompt_destructive(), !approvable);
        CHECK_EQ(b.sink.last.prompt.pc_destructive, !approvable);  // marcado para la compu
        b.desk.Advance(700);
        b.desk.RingDrag();
        CHECK_EQ(b.desk.decisions.size(), static_cast<size_t>(1));
        CHECK(b.desk.Last() == (approvable ? ApprovalOutcome::Approved : ApprovalOutcome::NeedsPc));
        CHECK_EQ(b.Sent("once"), approvable);
        if (!approvable) {
            CHECK(b.sink.sent.empty());
            CHECK(b.results.back() == DecisionResult::LeftToPc);
            // Aunque el director dijera "approved", la capa no lo manda.
            CHECK(b.link.OnApprovalDecision("req_1", "approved", b.desk.now) == DecisionResult::Blocked);
            CHECK(b.sink.sent.empty());
        }
    }
    {
        BleDesk b;
        b.Ask(tool_json, hint_json);
        b.desk.Advance(700);
        b.desk.SwipeDown();
        CHECK(b.desk.Last() == ApprovalOutcome::Denied);
        CHECK(b.Sent("deny"));
    }
}

}  // namespace

// ---------------------------------------------------------------------------
// La función

TEST(prompt_banner_exact_length_and_one_more) {
    CHECK(PromptFitsBanner("Bash", "npm test"));
    CHECK(PromptFitsBanner("Bash", FullHint().c_str()));   // "Bash: " + 29 = 35
    CHECK(!PromptFitsBanner("Bash", OneMore().c_str()));   // 36
    // Sin texto, el cartel muestra sólo la herramienta.
    CHECK(PromptFitsBanner(std::string(kBannerMaxChars, 'T').c_str(), ""));
    CHECK(PromptFitsBanner(std::string(kBannerMaxChars, 'T').c_str(), nullptr));
    CHECK(!PromptFitsBanner(std::string(kBannerMaxChars + 1, 'T').c_str(), ""));
}

TEST(prompt_banner_counts_utf8_characters_not_bytes) {
    // ñ (2 bytes), € (3 bytes), un emoji (4 bytes): uno cada uno en el cartel.
    CHECK(PromptFitsBanner("Bash", Repeat("\xC3\xB1", kBannerMaxChars - 6).c_str()));
    CHECK(!PromptFitsBanner("Bash", Repeat("\xC3\xB1", kBannerMaxChars - 5).c_str()));
    CHECK(PromptFitsBanner("Bash", Repeat("\xE2\x82\xAC", kBannerMaxChars - 6).c_str()));
    CHECK(!PromptFitsBanner("Bash", Repeat("\xE2\x82\xAC", kBannerMaxChars - 5).c_str()));
    CHECK(PromptFitsBanner("Bash", Repeat("\xF0\x9F\xA6\x80", kBannerMaxChars - 6).c_str()));
    CHECK(!PromptFitsBanner("Bash", Repeat("\xF0\x9F\xA6\x80", kBannerMaxChars - 5).c_str()));
    // Y en la herramienta también.
    CHECK(PromptFitsBanner(Repeat("\xC3\xB1", 4).c_str(), FullHint().c_str()));
}

TEST(prompt_banner_rejects_control_characters) {
    CHECK(!PromptFitsBanner("Bash", "npm test\n"));
    CHECK(!PromptFitsBanner("Bash", "ls\nrm x"));  // otra línea, otro comando
    CHECK(!PromptFitsBanner("Bash", "ls\tx"));
    CHECK(!PromptFitsBanner("Bash", "ls\rx"));
    CHECK(!PromptFitsBanner("Bash", "ls\x1b[2Kx"));  // ESC
    CHECK(!PromptFitsBanner("Bash", "ls\x7f"));      // DEL
    CHECK(!PromptFitsBanner("Bash", "ls\xC2\x85x"));  // NEL (C1)
    CHECK(!PromptFitsBanner("Ba\nsh", "ls"));
}

TEST(prompt_banner_rejects_malformed_utf8) {
    CHECK(!PromptFitsBanner("Bash", "ls \x80"));            // continuación suelta
    CHECK(!PromptFitsBanner("Bash", "ls \xC3"));            // secuencia cortada
    CHECK(!PromptFitsBanner("Bash", "ls \xC3x"));
    CHECK(!PromptFitsBanner("Bash", "ls \xC0\xAF"));        // forma larga de '/'
    CHECK(!PromptFitsBanner("Bash", "ls \xED\xA0\x80"));    // surrogate
    CHECK(!PromptFitsBanner("Bash", "ls \xF4\x90\x80\x80"));  // más allá de U+10FFFF
    CHECK(!PromptFitsBanner("Bash", "ls \xFF"));
}

TEST(prompt_banner_needs_a_tool) {
    CHECK(!PromptFitsBanner("", "npm test"));
    CHECK(!PromptFitsBanner(nullptr, "npm test"));
    CHECK(!PromptFitsBanner("", ""));
}

TEST(prompt_banner_is_part_of_prompt_needs_pc) {
    BuddyHeartbeat hb;
    hb.SetPrompt("p", "Bash", FullHint().c_str());
    CHECK(!PromptNeedsPc(hb.prompt));
    hb.SetPrompt("p", "Bash", OneMore().c_str());
    CHECK(PromptNeedsPc(hb.prompt));
    hb.SetPrompt("p", "", "npm test");
    CHECK(PromptNeedsPc(hb.prompt));
    hb.SetPrompt("p", "Bash", "npm\ttest");
    CHECK(PromptNeedsPc(hb.prompt));
}

// ---------------------------------------------------------------------------
// Por el relay

TEST(prompt_rule_relay_exact_length_is_approvable) { RelayCase("Bash", FullHint(), true); }

TEST(prompt_rule_relay_one_more_goes_to_the_pc) {
    RelayCase("Bash", OneMore(), false);
    RelayDesk r;
    r.Ask("Bash", OneMore());
    CHECK(std::strncmp(r.desk.d.BannerText(), "En la compu", 11) == 0);
}

TEST(prompt_rule_relay_multibyte) {
    RelayCase("Bash", Repeat("\xC3\xB1", kBannerMaxChars - 6), true);
    RelayCase("Bash", Repeat("\xC3\xB1", kBannerMaxChars - 5), false);
}

TEST(prompt_rule_relay_control_characters) {
    RelayCase("Bash", "npm test\nnpm run x", false);
    RelayCase("Bash", "npm\ttest", false);
}

TEST(prompt_rule_relay_empty_tool) { RelayCase("", "npm test", false); }

// ---------------------------------------------------------------------------
// Por BLE (antes, un comando seguro que no entraba se veía cortado con ".." y
// el giro lo aprobaba igual; ahora va a la compu como un destructivo)

TEST(prompt_rule_ble_exact_length_is_approvable) { BleCase(Json("Bash"), Json(FullHint()), true); }

TEST(prompt_rule_ble_one_more_goes_to_the_pc) {
    BleCase(Json("Bash"), Json(OneMore()), false);
    BleCase(Json("Bash"), Json("npm run build -- --watch=false --coverage"), false);
}

TEST(prompt_rule_ble_multibyte) {
    // Crudo en UTF-8 y escapado en JSON: los dos son la misma ñ.
    BleCase(Json("Bash"), Json(Repeat("\xC3\xB1", kBannerMaxChars - 6)), true);
    BleCase(Json("Bash"), Json(Repeat("\\u00f1", kBannerMaxChars - 6)), true);
    BleCase(Json("Bash"), Json(Repeat("\xC3\xB1", kBannerMaxChars - 5)), false);
    // Un emoji escapado como par de surrogates de JSON: un carácter.
    BleCase(Json("Bash"), Json(Repeat("\\ud83e\\udd80", kBannerMaxChars - 6)), true);
}

TEST(prompt_rule_ble_control_characters) {
    BleCase(Json("Bash"), Json("npm test\\nnpm run x"), false);
    BleCase(Json("Bash"), Json("npm\\ttest"), false);
    BleCase(Json("Bash"), Json("ls\\u007f"), false);
}

TEST(prompt_rule_ble_empty_tool) { BleCase(Json(""), Json("npm test"), false); }
