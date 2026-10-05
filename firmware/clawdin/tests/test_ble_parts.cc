// Pruebas de las piezas portables de la capa BLE: JSON, armado de líneas,
// cola de bytes, notificaciones partidas y el cartel de emparejamiento.
#include <cmath>
#include <cstring>
#include <deque>
#include <string>
#include <vector>

#include "byte_ring.h"
#include "frame_compositor.h"
#include "json_lite.h"
#include "line_assembler.h"
#include "mini_test.h"
#include "notify_chunker.h"
#include "pairing_overlay.h"
#include "pixel_font.h"

using namespace clawdin;

namespace {

// Los Value apuntan al texto: se guarda una copia que vive hasta el final.
bool ParseStr(const std::string& s, json::Value* root, int depth = json::kDefaultMaxDepth) {
    static std::deque<std::string> keep;
    keep.push_back(s);
    return json::Parse(keep.back().data(), keep.back().size(), root, depth);
}

bool Valid(const std::string& s) {
    json::Value root;
    return ParseStr(s, &root);
}

std::string Str(const json::Value& v) {
    char buf[512];
    json::CopyString(v, buf, sizeof(buf));
    return buf;
}

struct Lines {
    std::vector<std::string> got;
    static void Fn(void* user, const char* line, size_t len) {
        static_cast<Lines*>(user)->got.emplace_back(line, len);
    }
};

void FeedStr(LineAssembler* a, const std::string& s, uint32_t now, Lines* out) {
    a->Feed(reinterpret_cast<const uint8_t*>(s.data()), s.size(), now, Lines::Fn, out);
}

}  // namespace

// ---------------------------------------------------------------------------
// JSON

TEST(ble_json_parses_the_reference_examples) {
    const std::string hb =
        "{\n  \"total\": 3,\n  \"running\": 1,\n  \"waiting\": 1,\n  \"msg\": \"approve: Bash\",\n"
        "  \"entries\": [\"10:42 git push\", \"10:41 yarn test\", \"10:39 reading file...\"],\n"
        "  \"tokens\": 184502,\n  \"tokens_today\": 31200,\n"
        "  \"prompt\": {\n    \"id\": \"req_abc123\",\n    \"tool\": \"Bash\",\n    \"hint\": \"rm -rf /tmp/foo\"\n  }\n}";
    json::Value root;
    CHECK(ParseStr(hb, &root));
    CHECK(root.is(json::Type::Object));
    int64_t total = 0;
    CHECK(json::AsInt64(json::Get(root, "total"), &total));
    CHECK_EQ(static_cast<int>(total), 3);
    const json::Value prompt = json::Get(root, "prompt");
    CHECK(prompt.is(json::Type::Object));
    CHECK_EQ(Str(json::Get(prompt, "hint")), std::string("rm -rf /tmp/foo"));
    CHECK_EQ(static_cast<int>(json::ArraySize(json::Get(root, "entries"))), 3);
    CHECK(!json::Get(root, "nope").valid());
    CHECK(!json::Get(json::Get(root, "total"), "x").valid());  // no es un objeto

    CHECK(Valid("{\"evt\":\"turn\",\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"...\"}]}"));
    CHECK(Valid("{\"time\":[1775731234,-25200]}"));
    CHECK(Valid("{\"cmd\":\"permission\",\"id\":\"req_abc123\",\"decision\":\"once\"}"));
    CHECK(Valid("  [1, -0, 0.5, 1e9, -2E-3, true, false, null, \"\", {}, []]  "));
}

TEST(ble_json_rejects_malformed_documents) {
    const char* bad[] = {
        "",
        "   ",
        "{",
        "}",
        "{\"a\":1,}",
        "[1,]",
        "{'a':1}",
        "{a:1}",
        "{\"a\" 1}",
        "{\"a\":01}",
        "{\"a\":1.}",
        "{\"a\":.5}",
        "{\"a\":-}",
        "{\"a\":1e}",
        "{\"a\":tru}",
        "{\"a\":nul}",
        "{\"a\":\"x\ty\"}",       // control sin escapar
        "{\"a\":\"\\x41\"}",      // escape inválido
        "{\"a\":\"\\u12G4\"}",
        "{\"a\":\"\\u12\"}",
        "{\"a\":\"sin cierre}",
        "{\"a\":1} basura",
        "{\"a\":1}{\"b\":2}",
        "[[[[",
        "{\"a\":[1,2}",
        "{\"a\":{\"b\":1]}",
    };
    for (const char* doc : bad) {
        json::Value root;
        const bool ok = ParseStr(doc, &root);
        if (ok) std::printf("    aceptó de más: %s\n", doc);
        CHECK(!ok);
        CHECK(!root.valid());
    }
    // Un NUL en el medio corta el documento: lo que sigue es basura.
    const std::string with_nul("{\"a\":1}\0x", 9);
    CHECK(!Valid(with_nul));
}

TEST(ble_json_limits_nesting) {
    std::string deep;
    for (int i = 0; i < 10; i++) deep += "[";
    for (int i = 0; i < 10; i++) deep += "]";
    json::Value root;
    CHECK(ParseStr(deep, &root, 10));
    CHECK(!ParseStr(deep, &root, 9));
    std::string huge;
    for (int i = 0; i < 5000; i++) huge += "{\"a\":";
    huge += "1";
    for (int i = 0; i < 5000; i++) huge += "}";
    CHECK(!ParseStr(huge, &root));  // sin recursión: no revienta el stack
}

TEST(ble_json_keys_are_compared_decoded) {
    json::Value root;
    CHECK(ParseStr("{\"\\u0063md\":\"st\\u0061tus\",\"cmd\":\"otro\"}", &root));
    const json::Value cmd = json::Get(root, "cmd");
    CHECK(json::StringEquals(cmd, "status"));  // la primera clave gana
    CHECK(!json::StringEquals(cmd, "statu"));
    CHECK(!json::StringEquals(cmd, "statuss"));
    CHECK(ParseStr("{\"a\\u0000b\":1}", &root));
    CHECK(!json::Get(root, "a").valid());  // una clave con NUL no es "a"
}

TEST(ble_json_integers) {
    json::Value root;
    int64_t i = 0;
    uint64_t u = 0;
    CHECK(ParseStr("[9223372036854775807,9223372036854775808,-9223372036854775808,"
                   "-9223372036854775809,18446744073709551615,18446744073709551616,1.5,1e3,-0,-1]",
                   &root));
    json::ArrayIter it;
    json::Value v[10];
    CHECK(json::BeginArray(root, &it));
    for (auto& x : v) CHECK(json::NextElement(&it, &x));
    CHECK(json::AsInt64(v[0], &i) && i == INT64_MAX);
    CHECK(!json::AsInt64(v[1], &i));
    CHECK(json::AsInt64(v[2], &i) && i == INT64_MIN);
    CHECK(!json::AsInt64(v[3], &i));
    CHECK(json::AsUint64(v[4], &u) && u == UINT64_MAX);
    CHECK(!json::AsUint64(v[5], &u));
    CHECK(!json::AsInt64(v[6], &i));
    CHECK(!json::AsInt64(v[7], &i));
    CHECK(json::AsUint64(v[8], &u) && u == 0);
    CHECK(!json::AsUint64(v[9], &u));
    CHECK(json::AsInt64(v[9], &i) && i == -1);
    bool b = false;
    CHECK(!json::AsBool(v[0], &b));
}

TEST(ble_json_strings_decode_to_utf8) {
    json::Value root;
    CHECK(ParseStr("[\"a\\n\\\"b\\\\\\/c\",\"\\u00e1\",\"\\ud83d\\ude00\",\"\\ud83d\",\"x\\u0000y\","
                   "\"\\u001b[31m\",\"\xC3\xA1\xC3\xA1\",\"tab\\tok\"]",
                   &root));
    json::ArrayIter it;
    json::Value v[8];
    CHECK(json::BeginArray(root, &it));
    for (auto& x : v) CHECK(json::NextElement(&it, &x));
    CHECK_EQ(Str(v[0]), std::string("a\n\"b\\/c"));
    CHECK_EQ(Str(v[1]), std::string("\xC3\xA1"));
    CHECK_EQ(Str(v[2]), std::string("\xF0\x9F\x98\x80"));
    CHECK_EQ(Str(v[3]), std::string("\xEF\xBF\xBD"));  // sustituto suelto
    char buf[16];
    json::StringInfo info;
    CHECK(json::CopyString(v[4], buf, sizeof(buf), &info));
    CHECK(info.has_nul);
    CHECK_EQ(std::string(buf), std::string("x?y"));
    CHECK(!json::StringEquals(v[4], "x"));
    CHECK(json::CopyString(v[5], buf, sizeof(buf), &info));
    CHECK(info.has_control);
    CHECK(json::CopyString(v[7], buf, sizeof(buf), &info));
    CHECK(!info.has_control);  // \t está permitido
    // Nunca corta un carácter a la mitad.
    char small[4];
    CHECK(json::CopyString(v[6], small, sizeof(small), &info));
    CHECK(info.truncated);
    CHECK_EQ(static_cast<int>(info.length), 2);
    CHECK_EQ(static_cast<int>(info.full_length), 4);
    CHECK_EQ(std::string(small), std::string("\xC3\xA1"));
    // No es un string.
    CHECK(!json::CopyString(root, buf, sizeof(buf), &info));
    CHECK_EQ(std::string(buf), std::string(""));
    const char* raw = nullptr;
    size_t raw_len = 0;
    CHECK(json::RawString(v[1], &raw, &raw_len));
    CHECK_EQ(std::string(raw, raw_len), std::string("\\u00e1"));
}

TEST(ble_json_del_and_c1_count_as_control_raw_or_escaped) {
    const char* controls[] = {"\"ls \x7f\"", "\"ls \\u007f\"", "\"ls \xC2\x9B" "2K\"", "\"ls \\u009b\"",
                              "\"ls \xC2\x85\""};
    for (const char* text : controls) {
        json::Value root;
        CHECK(ParseStr(text, &root));
        char out[32];
        json::StringInfo info;
        CHECK(json::CopyString(root, out, sizeof(out), &info));
        CHECK(info.has_control);
    }
    // Lo de al lado no: U+00A0 (C2 A0), una 'é' (C3 A9).
    const char* plain[] = {"\"a\xC2\xA0" "b\"", "\"caf\xC3\xA9\"", "\"\\u00a0\""};
    for (const char* text : plain) {
        json::Value root;
        CHECK(ParseStr(text, &root));
        char out[32];
        json::StringInfo info;
        CHECK(json::CopyString(root, out, sizeof(out), &info));
        CHECK(!info.has_control);
    }
}

TEST(ble_json_writer_escapes_and_round_trips) {
    char buf[256];
    json::Writer w(buf, sizeof(buf));
    w.BeginObject()
        .Key("ack").String("st\"a\\t\nus")
        .Key("ok").Bool(true)
        .Key("n").Int(-5)
        .Key("u").Uint(UINT64_MAX)
        .Key("ctl").String("\x01\x7f")
        .Key("arr").BeginArray().Int(1).Null().String("x").EndArray()
        .Key("raw").RawStringContent("a\\u00e9", 7)
        .EndObject()
        .Newline();
    CHECK(w.ok());
    const std::string out(w.data(), w.size());
    CHECK_EQ(out, std::string("{\"ack\":\"st\\\"a\\\\t\\nus\",\"ok\":true,\"n\":-5,\"u\":18446744073709551615,"
                              "\"ctl\":\"\\u0001\\u007f\",\"arr\":[1,null,\"x\"],\"raw\":\"a\\u00e9\"}\n"));
    json::Value root;
    CHECK(json::Parse(w.data(), w.size(), &root));
    CHECK_EQ(Str(json::Get(root, "ack")), std::string("st\"a\\t\nus"));
    CHECK_EQ(Str(json::Get(root, "raw")), std::string("a\xC3\xA9"));

    char tiny[8];
    json::Writer t(tiny, sizeof(tiny));
    t.BeginObject().Key("largo").String("demasiado").EndObject();
    CHECK(t.overflow());
    CHECK(!t.ok());
    CHECK(std::strlen(tiny) < sizeof(tiny));
}

// ---------------------------------------------------------------------------
// Armado de líneas

TEST(ble_lines_reassemble_fragments) {
    char buf[64];
    LineAssembler a(buf, sizeof(buf));
    Lines out;
    const std::string line = "{\"total\":1}\n";
    for (char c : line) FeedStr(&a, std::string(1, c), 1000, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 1);
    CHECK_EQ(out.got.empty() ? std::string() : out.got[0], std::string("{\"total\":1}"));
    FeedStr(&a, "{\"a\":1}\r\n\n\r{\"b\":2}\n{\"c\"", 1000, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 3);
    CHECK_EQ(static_cast<int>(a.pending()), 4);
    FeedStr(&a, ":3}\n", 1000, &out);
    CHECK_EQ(out.got.back(), std::string("{\"c\":3}"));
}

TEST(ble_lines_too_long_are_dropped_whole) {
    char buf[16];  // líneas de hasta 15 bytes
    LineAssembler a(buf, sizeof(buf));
    Lines out;
    FeedStr(&a, std::string(15, 'x') + "\n", 0, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 1);
    FeedStr(&a, std::string(16, 'y') + "\n", 0, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 1);
    CHECK_EQ(static_cast<int>(a.lines_dropped_too_long()), 1);
    // Una gigante en pedazos: se tira entera, nunca sale cortada.
    for (int i = 0; i < 1000; i++) FeedStr(&a, std::string(97, 'z'), 0, &out);
    CHECK(a.discarding());
    FeedStr(&a, "zzz\n{\"ok\":1}\n", 0, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 2);
    CHECK_EQ(out.got.back(), std::string("{\"ok\":1}"));
    CHECK_EQ(static_cast<int>(a.lines_dropped_too_long()), 2);
    for (const auto& l : out.got) CHECK(l.find('z') == std::string::npos && l.find('y') == std::string::npos);
}

TEST(ble_lines_stale_partial_is_discarded) {
    char buf[64];
    LineAssembler a(buf, sizeof(buf), 10000);
    Lines out;
    FeedStr(&a, "{\"total\":", 1000, &out);
    FeedStr(&a, "1}\n", 9000, &out);  // a tiempo
    CHECK_EQ(static_cast<int>(out.got.size()), 1);
    FeedStr(&a, "{\"basura\":", 10000, &out);
    FeedStr(&a, "{\"b\":2}\n", 20001, &out);  // 10,001 s después
    CHECK_EQ(static_cast<int>(out.got.size()), 2);
    CHECK_EQ(out.got.back(), std::string("{\"b\":2}"));
    CHECK_EQ(static_cast<int>(a.partial_lines_dropped_stale()), 1);
    // El reloj de 32 bits da la vuelta sin romper nada.
    FeedStr(&a, "{\"c\":", 0xFFFFFF00u, &out);
    FeedStr(&a, "3}\n", 0x00000100u, &out);
    CHECK_EQ(out.got.back(), std::string("{\"c\":3}"));
}

// ---------------------------------------------------------------------------
// Cola de bytes

TEST(ble_byte_ring_is_all_or_nothing_and_wraps) {
    uint8_t storage[100];
    ByteRing r(storage, sizeof(storage));
    CHECK_EQ(static_cast<int>(r.capacity()), 64);  // potencia de 2
    uint8_t data[40];
    for (int i = 0; i < 40; i++) data[i] = static_cast<uint8_t>(i);
    CHECK(r.Write(data, 40));
    CHECK(!r.Write(data, 40));  // no entra: no escribe nada
    CHECK_EQ(static_cast<int>(r.size()), 40);
    CHECK_EQ(static_cast<int>(r.dropped_bytes()), 40);
    CHECK(r.has_gap());
    uint8_t got[64];
    bool at_gap = false;
    CHECK_EQ(static_cast<int>(r.Read(got, 64, &at_gap)), 40);
    CHECK(at_gap);
    CHECK(std::memcmp(got, data, 40) == 0);
    r.ClearGap();
    // Muchas vueltas.
    uint32_t next_w = 0, next_r = 0;
    bool same = true;
    for (int round = 0; round < 2000; round++) {
        uint8_t chunk[23];
        for (auto& b : chunk) b = static_cast<uint8_t>(next_w++);
        CHECK(r.Write(chunk, sizeof(chunk)));
        size_t n = r.Read(got, (round % 3) == 0 ? 7 : 64);
        for (size_t i = 0; i < n; i++) same = same && got[i] == static_cast<uint8_t>(next_r++);
        if (r.size() > 30) {
            n = r.Read(got, 64);
            for (size_t i = 0; i < n; i++) same = same && got[i] == static_cast<uint8_t>(next_r++);
        }
    }
    CHECK(same);
    r.Clear();
    CHECK_EQ(static_cast<int>(r.size()), 0);
    ByteRing empty;
    CHECK(!empty.Write(data, 1));
    CHECK_EQ(static_cast<int>(empty.Read(got, 10)), 0);
}

TEST(ble_byte_ring_marks_a_gap_and_drops_until_the_consumer_sees_it) {
    uint8_t storage[64];
    ByteRing r(storage, sizeof(storage));
    const uint8_t a[30] = {'a'};
    const uint8_t b[30] = {'b'};
    CHECK(r.Write(a, 30));
    CHECK(r.Write(b, 30));
    CHECK(!r.Write(a, 30));  // no entra: hueco en 60
    CHECK_EQ(static_cast<int>(r.gaps()), 1);
    uint8_t got[64];
    bool at_gap = true;
    CHECK_EQ(static_cast<int>(r.Read(got, 10, &at_gap)), 10);
    CHECK(!at_gap);  // todavía hay bytes antes del hueco
    // Ya hay lugar, pero mientras el consumidor no vea el hueco no entra nada:
    // si entrara, quedaría pegado a lo de antes.
    CHECK(!r.Write(b, 5));
    CHECK_EQ(static_cast<int>(r.dropped_bytes()), 35);
    CHECK_EQ(static_cast<int>(r.Read(got, 64, &at_gap)), 50);
    CHECK(at_gap);
    CHECK_EQ(static_cast<int>(r.Read(got, 64, &at_gap)), 0);
    CHECK(at_gap);  // sigue avisando hasta ClearGap
    r.ClearGap();
    CHECK(r.Write(b, 5));
    CHECK_EQ(static_cast<int>(r.Read(got, 64, &at_gap)), 5);
    CHECK(!at_gap);
    // MarkLost (no se pudo copiar el mbuf) deja el mismo hueco, una sola vez.
    r.MarkLost(7);
    r.MarkLost(3);
    CHECK_EQ(static_cast<int>(r.gaps()), 2);
    CHECK(!r.Write(a, 1));
    CHECK_EQ(static_cast<int>(r.Read(got, 64, &at_gap)), 0);
    CHECK(at_gap);
    r.Clear();  // desconexión: también se va el hueco
    CHECK(!r.has_gap());
    CHECK(r.Write(a, 1));
}

TEST(ble_lines_discard_current_line_after_a_gap) {
    char buf[64];
    LineAssembler a(buf, sizeof(buf));
    Lines out;
    FeedStr(&a, "{\"hint\":\"git status && ", 1000, &out);
    a.DiscardCurrentLine();
    // Lo que sigue después del hueco cierra un JSON válido si se pegara.
    FeedStr(&a, "echo listo\"}\n{\"ok\":1}\n", 1000, &out);
    CHECK_EQ(static_cast<int>(out.got.size()), 1);
    CHECK_EQ(out.got.empty() ? std::string() : out.got[0], std::string("{\"ok\":1}"));
    CHECK_EQ(static_cast<int>(a.lines_dropped_gap()), 1);
    // Un hueco justo entre líneas también tira la siguiente (no se sabe si
    // empezó en el pedazo perdido).
    a.DiscardCurrentLine();
    FeedStr(&a, "\"b\":2}\n{\"c\":3}\n", 1000, &out);
    CHECK_EQ(out.got.back(), std::string("{\"c\":3}"));
    CHECK_EQ(static_cast<int>(out.got.size()), 2);
}

// ---------------------------------------------------------------------------
// Notificaciones partidas

namespace {

// La PC: junta bytes hasta el '\n' y se queda con las líneas que son JSON.
struct PcReader {
    std::string partial;
    std::vector<std::string> valid;
    int invalid = 0;
    int fail_at = -1;  // número de pedazo que falla (-1: ninguno)
    int calls = 0;
    std::vector<size_t> sizes;

    static bool Chunk(void* user, const char* data, size_t n) {
        auto* self = static_cast<PcReader*>(user);
        const int call = self->calls++;
        if (call == self->fail_at) return false;
        self->sizes.push_back(n);
        for (size_t i = 0; i < n; i++) {
            if (data[i] == '\n') {
                if (!self->partial.empty()) {
                    if (Valid(self->partial)) {
                        self->valid.push_back(self->partial);
                    } else {
                        self->invalid++;
                    }
                }
                self->partial.clear();
            } else {
                self->partial.push_back(data[i]);
            }
        }
        return true;
    }
};

}  // namespace

TEST(ble_notify_chunker_splits_at_the_mtu) {
    NotifyChunker c;
    PcReader pc;
    const std::string line = "{\"ack\":\"status\",\"ok\":true,\"n\":0,\"data\":{\"name\":\"" + std::string(100, 'x') +
                             "\"}}\n";
    CHECK(c.Send(line.data(), line.size(), 20, PcReader::Chunk, &pc));
    for (size_t n : pc.sizes) CHECK(n <= 20);
    CHECK_EQ(static_cast<int>(pc.valid.size()), 1);
    CHECK(!c.broken());
    CHECK(!c.Send(line.data(), line.size(), 0, PcReader::Chunk, &pc));
}

TEST(ble_notify_chunker_resyncs_after_a_cut_line) {
    NotifyChunker c;
    PcReader pc;
    const std::string status = "{\"ack\":\"status\",\"ok\":true,\"n\":0,\"data\":{\"name\":\"Clawdin\"}}\n";
    const std::string decision = "{\"cmd\":\"permission\",\"id\":\"req_1\",\"decision\":\"once\"}\n";
    pc.fail_at = 2;  // salen 40 bytes del status y después NimBLE no puede más
    CHECK(!c.Send(status.data(), status.size(), 20, PcReader::Chunk, &pc));
    CHECK(c.broken());
    // La decisión no se pega a la media línea: primero sale un "\n" suelto.
    CHECK(c.Send(decision.data(), decision.size(), 20, PcReader::Chunk, &pc));
    CHECK(!c.broken());
    CHECK_EQ(static_cast<int>(c.resyncs()), 1);
    CHECK_EQ(pc.invalid, 1);  // la media línea, descartada
    CHECK_EQ(static_cast<int>(pc.valid.size()), 1);
    CHECK_EQ(pc.valid.empty() ? std::string() : pc.valid[0] + "\n", decision);
    // Si falla el primer pedazo no quedó nada a medias: no hace falta el "\n".
    PcReader pc2;
    pc2.fail_at = 0;
    NotifyChunker c2;
    CHECK(!c2.Send(decision.data(), decision.size(), 20, PcReader::Chunk, &pc2));
    CHECK(!c2.broken());
    // Si ni el "\n" sale, la línea nueva tampoco (y sigue rota).
    NotifyChunker c3;
    PcReader pc3;
    pc3.fail_at = 1;
    CHECK(!c3.Send(status.data(), status.size(), 20, PcReader::Chunk, &pc3));
    pc3.fail_at = 2;  // el "\n" de la próxima
    CHECK(!c3.Send(decision.data(), decision.size(), 20, PcReader::Chunk, &pc3));
    CHECK(c3.broken());
    CHECK(pc3.valid.empty());
    // Una conexión nueva empieza limpia.
    c3.Reset();
    CHECK(!c3.broken());
}

// ---------------------------------------------------------------------------
// Cartel de emparejamiento

TEST(ble_pairing_passkey_format) {
    char buf[8];
    FormatPasskey(0, buf, sizeof(buf));
    CHECK_EQ(std::string(buf), std::string("000 000"));
    FormatPasskey(123456, buf, sizeof(buf));
    CHECK_EQ(std::string(buf), std::string("123 456"));
    FormatPasskey(7, buf, sizeof(buf));
    CHECK_EQ(std::string(buf), std::string("000 007"));
    FormatPasskey(999999, buf, sizeof(buf));
    CHECK_EQ(std::string(buf), std::string("999 999"));
    FormatPasskey(1000000, buf, sizeof(buf));
    CHECK_EQ(std::string(buf), std::string("??? ???"));
}

TEST(ble_pairing_overlay_fits_the_round_screen_and_is_big) {
    const PairingLayout l = ComputePairingLayout(466, 466);
    CHECK(l.digits_scale >= 8);  // 56 px o más de alto
    CHECK(font::kGlyphH * l.digits_scale >= 56);
    CHECK(l.title_y < l.digits_y && l.digits_y < l.footer_y);
    // Las cuatro esquinas del panel, con el corrimiento máximo (2 px), dentro
    // del círculo con margen.
    const float r = 233.0f - 6.0f;
    const int xs[2] = {l.panel_x - 2, l.panel_x + l.panel_w + 2};
    const int ys[2] = {l.panel_y - 2, l.panel_y + l.panel_h + 2};
    for (int x : xs) {
        for (int y : ys) {
            const float d = std::sqrt((x - 233.0f) * (x - 233.0f) + (y - 233.0f) * (y - 233.0f));
            CHECK(d < r);
        }
    }
    // Los textos dentro del panel.
    const int adv = (font::kGlyphW + 1) * l.digits_scale;
    CHECK(l.digits_x >= l.panel_x && l.digits_x + 7 * adv - l.digits_scale <= l.panel_x + l.panel_w);
    CHECK(l.footer_x >= l.panel_x && l.title_x >= l.panel_x);
    CHECK(l.footer_y + font::kGlyphH * l.footer_scale <= l.panel_y + l.panel_h);
}

TEST(ble_pairing_overlay_draws_every_digit) {
    FrameCompositor comp(466, 466, 16);
    comp.BeginFrame();
    comp.AddRect(0, 0, 466, 466, 0, 0, 0, 255);  // fondo
    comp.AddRect(100, 150, 266, 160, 217, 119, 87, 255);  // algo de la cara detrás
    AddPairingOverlay(&comp, 482907, 0, 0);
    comp.EndFrame();
    std::vector<uint16_t> px(466 * 466);
    comp.RasterizeFull(px.data(), false);
    const PairingLayout l = ComputePairingLayout(466, 466);
    const uint16_t ivory = FrameCompositor::Pack565(0xF0, 0xEE, 0xE6);
    const char* text = "482 907";
    const int s = l.digits_scale;
    const int adv = (font::kGlyphW + 1) * s;
    int mismatches = 0;
    for (int k = 0; k < 7; k++) {
        const uint8_t* glyph = font::Glyph(text[k]);
        for (int gr = 0; gr < font::kGlyphH; gr++) {
            for (int gc = 0; gc < font::kGlyphW; gc++) {
                const bool on = (glyph[gr] >> (font::kGlyphW - 1 - gc)) & 1;
                const int x = l.digits_x + k * adv + gc * s + s / 2;
                const int y = l.digits_y + gr * s + s / 2;
                const bool lit = px[static_cast<size_t>(y) * 466 + x] == ivory;
                if (on != lit) mismatches++;
            }
        }
    }
    CHECK_EQ(mismatches, 0);
    // Nada prendido fuera del círculo.
    int outside = 0;
    for (int y = 0; y < 466; y++) {
        for (int x = 0; x < 466; x++) {
            const float d = std::sqrt((x + 0.5f - 233.0f) * (x + 0.5f - 233.0f) + (y + 0.5f - 233.0f) * (y + 0.5f - 233.0f));
            if (d > 233.0f && px[static_cast<size_t>(y) * 466 + x] != 0) outside++;
        }
    }
    CHECK_EQ(outside, 0);
    CHECK(comp.text_count() == 3);
    CHECK(!comp.overflowed());
}
