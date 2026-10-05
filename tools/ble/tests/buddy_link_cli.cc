// El núcleo BLE del firmware (BuddyLink + GestureDirector de verdad) como
// programa de consola, para probarlo desde Python contra buddy_proto.py sin
// radio (tools/ble/tests/test_sim_against_firmware.py).
//
// Entrada (stdin), una cosa por línea:
//   lo que manda la PC, tal cual (se le agrega el '\n')
//   @connect / @secure / @insecure / @disconnect
//   @advance <ms>        avanza el reloj (director y BuddyLink)
//   @ring                giro de 200° por el anillo (aprobar)
//   @swipe               deslizar hacia abajo (rechazar)
//   @decide <id> <outcome>   una decisión "a mano", como si viniera del director
//   @chunk <n>           de acá en adelante, partir lo que manda la PC en pedazos de n bytes
// Salida (stdout): un JSON por línea con lo que pasó ("ev": send, heartbeat,
// turn, tokens, failed, lost, clock, name, owner, unpair, decision, end).
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <vector>

#include "buddy_protocol.h"
#include "gesture_director.h"
#include "json_lite.h"

using namespace clawdin;

namespace {

uint32_t g_now = 1000;
GestureDirector g_director;

void Emit(json::Writer& w) {
    w.Newline();
    std::fwrite(w.data(), 1, w.size(), stdout);
}

struct CliSink : BuddySink {
    bool clock_set = false;
    std::string name = "Clawdin";
    std::string owner;

    void OnHeartbeat(const BuddyHeartbeat& hb) override {
        g_director.OnBuddyHeartbeat(hb, g_now);
        char buf[2048];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("heartbeat").Key("total").Int(hb.total).Key("running").Int(hb.running)
            .Key("waiting").Int(hb.waiting).Key("prompt");
        if (hb.has_prompt) {
            w.BeginObject().Key("id").String(hb.prompt.id).Key("tool").String(hb.prompt.tool)
                .Key("hint").String(hb.prompt.hint).Key("needs_pc").Bool(PromptNeedsPc(hb.prompt)).EndObject();
        } else {
            w.Null();
        }
        w.EndObject();
        Emit(w);
    }
    void Simple(const char* ev) {
        char buf[64];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String(ev).EndObject();
        Emit(w);
    }
    void OnTurnCompleted() override {
        g_director.OnBuddyTurnCompleted(g_now);
        Simple("turn");
    }
    void OnTokens(uint64_t total) override {
        g_director.OnBuddyTokens(total, g_now);
        char buf[64];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("tokens").Key("total").Uint(total).EndObject();
        Emit(w);
    }
    void OnCommandFailed() override {
        g_director.OnCommandFailed(g_now);
        Simple("failed");
    }
    void OnLinkLost() override {
        g_director.OnBuddyDisconnected(g_now);
        Simple("lost");
    }
    bool SendLine(const char* line, size_t len) override {
        char buf[2048];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("send").Key("line").String(line, len > 0 ? len - 1 : 0).EndObject();
        Emit(w);
        return true;
    }
    bool SetName(const char* n) override {
        name = n;
        char buf[256];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("name").Key("name").String(n).EndObject();
        Emit(w);
        return true;
    }
    bool SetOwner(const char* o) override {
        owner = o;
        char buf[256];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("owner").Key("name").String(o).EndObject();
        Emit(w);
        return true;
    }
    bool ClearBonds() override {
        Simple("unpair");
        return true;
    }
    bool ClockIsSet() override { return clock_set; }
    void SetClock(int64_t local) override {
        clock_set = true;
        char buf[64];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("clock").Key("local").Int(local).EndObject();
        Emit(w);
    }
    void FillStatus(BuddyStatus* st) override {
        st->name = name.c_str();
        st->owner = owner.c_str();
        st->has_battery = true;
        st->battery_percent = 80;
        st->has_usb = true;
        st->usb = true;
        st->uptime_s = g_now / 1000;
        st->heap_free = 123456;
        st->level = g_director.level();
    }
};

CliSink g_sink;
std::vector<char> g_line_buf(8 * 1024 + 1);
BuddyLink g_link(&g_sink, g_line_buf.data(), g_line_buf.size());
size_t g_chunk = 0;

void PumpDirector() {
    FaceCommand cmd;
    while (g_director.PollCommand(&cmd)) {
    }
    ApprovalDecision d;
    while (g_director.PollApproval(&d)) {
        const char* outcome = ApprovalOutcomeName(d.outcome);
        const DecisionResult r = g_link.OnApprovalDecision(d.prompt_id, outcome, g_now);
        char buf[256];
        json::Writer w(buf, sizeof(buf));
        w.BeginObject().Key("ev").String("decision").Key("id").String(d.prompt_id).Key("outcome").String(outcome)
            .Key("result").String(DecisionResultName(r)).EndObject();
        Emit(w);
    }
}

void Advance(uint32_t ms) {
    for (uint32_t t = 0; t < ms; t += 33) {
        g_now += 33;
        g_director.Tick(g_now);
        g_link.Tick(g_now);
        PumpDirector();
    }
}

void Ring() {
    const float radius = 10.5f;
    auto pt = [&](float deg, float* x, float* y) {
        *x = 12.0f + radius * std::cos(deg * 3.14159265f / 180.0f);
        *y = 12.0f + radius * std::sin(deg * 3.14159265f / 180.0f);
    };
    float x, y;
    pt(-90.0f, &x, &y);
    g_director.OnTouchDown(x, y, g_now);
    for (int i = 1; i <= 30; i++) {
        g_now += 30;
        pt(-90.0f + 200.0f * i / 30, &x, &y);
        g_director.OnTouchMove(x, y, g_now);
        g_director.Tick(g_now);
        PumpDirector();
    }
    g_now += 10;
    g_director.OnTouchUp(x, y, g_now);
    PumpDirector();
}

void Swipe() {
    g_director.OnTouchDown(12.0f, 6.0f, g_now);
    for (int i = 1; i <= 8; i++) {
        g_now += 40;
        g_director.OnTouchMove(12.0f, 6.0f + 10.0f * i / 8, g_now);
    }
    g_now += 10;
    g_director.OnTouchUp(12.0f, 16.0f, g_now);
    g_director.Tick(g_now);
    PumpDirector();
}

void FeedPc(const std::string& line) {
    const std::string data = line + "\n";
    const auto* p = reinterpret_cast<const uint8_t*>(data.data());
    const size_t step = g_chunk > 0 ? g_chunk : data.size();
    for (size_t off = 0; off < data.size(); off += step) {
        const size_t n = data.size() - off < step ? data.size() - off : step;
        g_link.Feed(p + off, n, g_now);
    }
    g_director.Tick(g_now);
    PumpDirector();
}

}  // namespace

int main() {
    g_director.Tick(g_now);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.rfind("@", 0) != 0) {
            FeedPc(line);
            continue;
        }
        char word[32] = {};
        char a[512] = {};
        char b[64] = {};
        std::sscanf(line.c_str(), "@%31s %511s %63s", word, a, b);
        const std::string cmd = word;
        if (cmd == "connect") {
            g_link.OnConnected(g_now);
        } else if (cmd == "secure") {
            g_link.SetSecure(true);
        } else if (cmd == "insecure") {
            g_link.SetSecure(false);
        } else if (cmd == "disconnect") {
            g_link.OnDisconnected(g_now);
        } else if (cmd == "advance") {
            Advance(static_cast<uint32_t>(std::strtoul(a, nullptr, 10)));
        } else if (cmd == "ring") {
            Ring();
        } else if (cmd == "swipe") {
            Swipe();
        } else if (cmd == "chunk") {
            g_chunk = static_cast<size_t>(std::strtoul(a, nullptr, 10));
        } else if (cmd == "decide") {
            const DecisionResult r = g_link.OnApprovalDecision(a, b, g_now);
            char buf[1024];
            json::Writer w(buf, sizeof(buf));
            w.BeginObject().Key("ev").String("decision").Key("id").String(a).Key("outcome").String(b)
                .Key("result").String(DecisionResultName(r)).EndObject();
            Emit(w);
        }
    }
    const BuddyCounters& c = g_link.counters();
    char buf[512];
    json::Writer w(buf, sizeof(buf));
    w.BeginObject().Key("ev").String("end").Key("lines").Uint(c.lines).Key("invalid").Uint(c.invalid_json)
        .Key("ignored").Uint(c.ignored).Key("dropped_long").Uint(g_link.assembler().lines_dropped_too_long())
        .Key("unencrypted_bytes").Uint(c.bytes_without_encryption).EndObject();
    Emit(w);
    return 0;
}
