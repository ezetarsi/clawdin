#include "relay_protocol.h"

#include <algorithm>
#include <cstring>
#include <vector>

namespace clawdin {
namespace relay {
namespace {

bool IsToken(const std::string& s) {
    if (s.size() < 16 || s.size() > kTokenMax) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

bool IsSig(const std::string& s) {
    if (s.size() != 64) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

bool ParseType(const std::string& name, MsgType* out) {
    if (name == "req") *out = MsgType::Req;
    else if (name == "dec") *out = MsgType::Dec;
    else if (name == "evt") *out = MsgType::Evt;
    else if (name == "presence") *out = MsgType::Presence;
    else return false;
    return true;
}

struct Spec {
    const char* name;
    ValueType type;
    bool required;
};

// Common fields plus the ones of each type (tools/relay/relay_protocol.py, _FIELDS).
std::vector<Spec> SpecsFor(MsgType type) {
    std::vector<Spec> specs = {
        {"v", ValueType::Int, true},       {"type", ValueType::String, true},
        {"id", ValueType::String, true},   {"ts", ValueType::Int, true},
        {"nonce", ValueType::String, true}, {"sig", ValueType::String, true},
    };
    switch (type) {
        case MsgType::Req:
            specs.push_back({"tool", ValueType::String, true});
            specs.push_back({"hint", ValueType::String, true});
            break;
        case MsgType::Dec:
            specs.push_back({"ref", ValueType::String, true});
            specs.push_back({"outcome", ValueType::String, true});
            break;
        case MsgType::Evt:
            specs.push_back({"kind", ValueType::String, true});
            specs.push_back({"ref", ValueType::String, false});
            break;
        case MsgType::Presence:
            specs.push_back({"online", ValueType::Bool, true});
            specs.push_back({"ble", ValueType::Bool, true});
            break;
    }
    return specs;
}

bool CheckSchema(const FlatObject& fields, Message* msg) {
    const JsonField* type_field = FindField(fields, "type");
    if (type_field == nullptr || type_field->type != ValueType::String ||
        !ParseType(type_field->str, &msg->type)) {
        return false;
    }
    const std::vector<Spec> specs = SpecsFor(msg->type);
    for (const Spec& spec : specs) {
        if (spec.required && FindField(fields, spec.name) == nullptr) return false;
    }
    for (const JsonField& f : fields) {
        const Spec* spec = nullptr;
        for (const Spec& s : specs) {
            if (f.name == s.name) spec = &s;
        }
        if (spec == nullptr || f.type != spec->type) return false;  // extra field or wrong type
        if (f.type == ValueType::Int && (f.int_overflow || f.num < 0 || f.num > kMaxInt)) return false;
    }
    msg->id = FindField(fields, "id")->str;
    msg->nonce = FindField(fields, "nonce")->str;
    msg->ts = FindField(fields, "ts")->num;
    if (!IsToken(msg->id) || !IsToken(msg->nonce) || !IsSig(FindField(fields, "sig")->str)) return false;
    switch (msg->type) {
        case MsgType::Req:
            msg->tool = FindField(fields, "tool")->str;
            msg->hint = FindField(fields, "hint")->str;
            return !msg->tool.empty() && msg->tool.size() <= kToolMax && msg->hint.size() <= kHintMax;
        case MsgType::Dec:
            msg->ref = FindField(fields, "ref")->str;
            msg->outcome = FindField(fields, "outcome")->str;
            return IsToken(msg->ref) && IsValidOutcome(msg->outcome);
        case MsgType::Evt: {
            msg->kind = FindField(fields, "kind")->str;
            if (msg->kind != "needs" && msg->kind != "done" && msg->kind != "cancel") return false;
            const JsonField* ref = FindField(fields, "ref");
            if ((ref != nullptr) != (msg->kind == "cancel")) return false;  // only (and always) in cancel
            if (ref != nullptr) {
                msg->ref = ref->str;
                if (!IsToken(msg->ref)) return false;
            }
            return true;
        }
        case MsgType::Presence:
            msg->online = FindField(fields, "online")->boolean;
            msg->ble = FindField(fields, "ble")->boolean;
            return true;
    }
    return false;
}

void AppendCanonicalValue(std::string* out, const JsonField& f) {
    switch (f.type) {
        case ValueType::String:
            out->push_back('s');
            *out += std::to_string(f.str.size());
            out->push_back(':');
            *out += f.str;
            break;
        case ValueType::Int:
            out->push_back('i');
            *out += std::to_string(f.num);
            break;
        case ValueType::Bool:
            *out += f.boolean ? "b1" : "b0";
            break;
        case ValueType::Null:
            *out += "n";  // never signed: the schema rejects null
            break;
    }
}

bool Sign(HmacFn hmac, const uint8_t* key, const std::string& topic, const FlatObject& fields,
          uint8_t out[32]) {
    if (hmac == nullptr) return false;
    const std::string canonical = Canonical(topic, fields);
    return hmac(key, kKeyBytes, reinterpret_cast<const uint8_t*>(canonical.data()), canonical.size(), out);
}

}  // namespace

const char* ErrorName(Error error) {
    switch (error) {
        case Error::None: return "ok";
        case Error::TooBig: return "too_big";
        case Error::Json: return "json";
        case Error::Version: return "version";
        case Error::Field: return "field";
        case Error::Topic: return "topic";
        case Error::Sig: return "sig";
        case Error::Clock: return "clock";
        case Error::Old: return "old";
        case Error::Replay: return "replay";
    }
    return "?";
}

const char* MsgTypeName(MsgType type) {
    switch (type) {
        case MsgType::Req: return "req";
        case MsgType::Dec: return "dec";
        case MsgType::Evt: return "evt";
        case MsgType::Presence: return "presence";
    }
    return "?";
}

bool IsValidDeviceId(const char* id) {
    if (id == nullptr || id[0] == '\0') return false;
    const size_t n = std::strlen(id);
    if (n > kDeviceIdMax) return false;
    for (size_t i = 0; i < n; i++) {
        const char c = id[i];
        const bool alnum = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
        if (!alnum && !(c == '-' && i > 0)) return false;
    }
    return true;
}

std::string Topic(const std::string& device_id, MsgType type) {
    return "clawdin/" + device_id + "/" + MsgTypeName(type);
}

bool IsValidOutcome(const std::string& outcome) {
    return outcome == "approved" || outcome == "denied" || outcome == "no_decision" || outcome == "needs_pc";
}

std::string Canonical(const std::string& topic, const FlatObject& fields) {
    std::vector<const JsonField*> sorted;
    for (const JsonField& f : fields) {
        if (f.name != "sig") sorted.push_back(&f);
    }
    std::sort(sorted.begin(), sorted.end(),
              [](const JsonField* a, const JsonField* b) { return a->name < b->name; });
    std::string out = "clawdin-relay/1\n";
    out += topic;
    out.push_back('\n');
    for (const JsonField* f : sorted) {
        out += f->name;
        out.push_back('=');
        AppendCanonicalValue(&out, *f);
        out.push_back('\n');
    }
    return out;
}

Error Decode(const char* data, size_t len, FlatObject* fields, Message* msg) {
    if (len > kMaxMessageBytes) return Error::TooBig;
    if (!ParseFlatJson(data, len, fields)) return Error::Json;
    const JsonField* v = FindField(*fields, "v");
    if (v == nullptr || v->type != ValueType::Int || v->int_overflow || v->num != kVersion) {
        return Error::Version;
    }
    *msg = Message();
    if (!CheckSchema(*fields, msg)) return Error::Field;
    return Error::None;
}

bool ConstantTimeEquals(const uint8_t* a, const uint8_t* b, size_t len) {
    uint8_t diff = 0;
    for (size_t i = 0; i < len; i++) diff |= static_cast<uint8_t>(a[i] ^ b[i]);
    return diff == 0;
}

void Verifier::Configure(const std::string& device_id, const uint8_t key[kKeyBytes]) {
    device_id_ = device_id;
    std::memcpy(key_, key, kKeyBytes);
    configured_ = true;
    ForgetNonces();
}

void Verifier::ForgetNonces() {
    for (Seen& s : seen_) {
        s.nonce[0] = '\0';
        s.expires = 0;
    }
}

bool Verifier::Remember(const std::string& nonce, int64_t now_utc) {
    Seen* free_slot = nullptr;
    for (Seen& s : seen_) {
        if (s.nonce[0] != '\0' && s.expires < now_utc) s.nonce[0] = '\0';  // expired: the whole window passed
        if (s.nonce[0] == '\0') {
            if (free_slot == nullptr) free_slot = &s;
            continue;
        }
        if (nonce == s.nonce) return false;
    }
    if (free_slot == nullptr) return false;  // full of live nonces: fail closed
    std::memcpy(free_slot->nonce, nonce.c_str(), nonce.size() + 1);
    free_slot->expires = now_utc + 2 * kWindowS;
    return true;
}

Error Verifier::Verify(const std::string& topic, const char* data, size_t len, int64_t now_utc, Message* out) {
    FlatObject fields;
    Message msg;
    const Error decoded = Decode(data, len, &fields, &msg);
    if (decoded != Error::None) return decoded;
    if (!configured_ || topic != Topic(device_id_, msg.type)) return Error::Topic;
    uint8_t expected[32];
    uint8_t got[32];
    const std::string& sig = FindField(fields, "sig")->str;
    if (!Sign(hmac_, key_, topic, fields, expected) || !HexDecode(sig.data(), sig.size(), got, sizeof(got)) ||
        !ConstantTimeEquals(expected, got, sizeof(got))) {
        return Error::Sig;
    }
    if (msg.type != MsgType::Presence) {
        if (now_utc <= 0) return Error::Clock;
        const int64_t skew = now_utc > msg.ts ? now_utc - msg.ts : msg.ts - now_utc;
        if (skew > kWindowS) return Error::Old;
        if (!Remember(msg.nonce, now_utc)) return Error::Replay;
    }
    if (out != nullptr) *out = std::move(msg);
    return Error::None;
}

std::string BuildMessage(HmacFn hmac, RandomFn random, const uint8_t key[kKeyBytes], const std::string& topic,
                         MsgType type, const FlatObject& body, int64_t now_utc) {
    if (hmac == nullptr || random == nullptr) return std::string();
    uint8_t rnd[16];
    random(rnd, sizeof(rnd));
    FlatObject fields;
    fields.push_back(IntField("v", kVersion));
    fields.push_back(StringField("type", MsgTypeName(type)));
    fields.push_back(StringField("id", HexEncode(rnd, 8)));
    fields.push_back(IntField("ts", now_utc > 0 ? now_utc : 0));
    fields.push_back(StringField("nonce", HexEncode(rnd + 8, 8)));
    for (const JsonField& f : body) fields.push_back(f);
    uint8_t sig[32];
    if (!Sign(hmac, key, topic, fields, sig)) return std::string();
    fields.push_back(StringField("sig", HexEncode(sig, sizeof(sig))));
    std::string out = WriteFlatJson(fields);
    if (out.size() > kMaxMessageBytes) return std::string();
    return out;
}

}  // namespace relay
}  // namespace clawdin
