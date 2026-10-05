// Relay protocol v1 (docs/relay.md): signed JSON messages between the PC's
// Claude Code hooks and Clawdin over a third-party MQTT broker.
//
// The exact twin of tools/relay/relay_protocol.py: same topics, same canonical
// bytes for the HMAC-SHA256, same checks in the same order and the same error
// codes, all pinned by firmware/clawdin/tests/relay_vectors.json. The HMAC and
// the random numbers are injected (mbedtls/PSA and esp_fill_random on the
// device, a reference SHA-256 in the host tests). Pure C++17, no ESP-IDF.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

#include "relay_codec.h"

namespace clawdin {
namespace relay {

constexpr int kVersion = 1;
constexpr size_t kMaxMessageBytes = 1024;
constexpr int64_t kWindowS = 60;
constexpr int kNonceCache = 64;
constexpr size_t kKeyBytes = 32;
constexpr size_t kToolMax = 64;
constexpr size_t kHintMax = 400;
constexpr size_t kTokenMax = 32;  // id, nonce, ref: 16..32 lowercase hex
constexpr size_t kDeviceIdMax = 32;
constexpr int64_t kMaxInt = (int64_t{1} << 53) - 1;

// HMAC-SHA256(key, data) -> out[32]. False on a crypto failure (= reject).
using HmacFn = bool (*)(const uint8_t* key, size_t key_len, const uint8_t* data, size_t len,
                        uint8_t out[32]);
// Fills `out` with cryptographically random bytes.
using RandomFn = void (*)(uint8_t* out, size_t len);

enum class Error : uint8_t { None, TooBig, Json, Version, Field, Topic, Sig, Clock, Old, Replay };
// "ok", "too_big", "json", "version", "field", "topic", "sig", "clock", "old", "replay".
const char* ErrorName(Error error);

enum class MsgType : uint8_t { Req, Dec, Evt, Presence };
const char* MsgTypeName(MsgType type);

struct Message {
    MsgType type = MsgType::Req;
    std::string id;
    std::string nonce;
    int64_t ts = 0;
    // req
    std::string tool;
    std::string hint;
    // dec / evt cancel
    std::string ref;
    // dec
    std::string outcome;  // approved | denied | no_decision | needs_pc
    // evt
    std::string kind;     // needs | done | cancel
    // presence
    bool online = false;
    bool ble = false;
};

// Lowercase letters, digits and '-', 1..32, starting with a letter or digit.
bool IsValidDeviceId(const char* id);
// "clawdin/<device>/<req|dec|evt|presence>".
std::string Topic(const std::string& device_id, MsgType type);
bool IsValidOutcome(const std::string& outcome);

// "clawdin-relay/1\n" + topic + "\n" + every field but "sig", sorted by name,
// as name "=" value "\n" (s<len>:<bytes> | i<decimal> | b1/b0).
std::string Canonical(const std::string& topic, const FlatObject& fields);

// Size, JSON, version and schema checks (no signature): too_big, json,
// version or field.
Error Decode(const char* data, size_t len, FlatObject* fields, Message* msg);

// Verifies messages from the other side: decode, topic, HMAC, ±60 s window
// (not for presence, a retained state) and a nonce cache of the last 120 s.
// When the cache is full of live nonces it rejects (fails closed).
class Verifier {
public:
    explicit Verifier(HmacFn hmac) : hmac_(hmac) {}
    void Configure(const std::string& device_id, const uint8_t key[kKeyBytes]);
    // now_utc <= 0: the device has no clock yet -> "clock" (after the HMAC).
    Error Verify(const std::string& topic, const char* data, size_t len, int64_t now_utc, Message* out);
    void ForgetNonces();

private:
    bool Remember(const std::string& nonce, int64_t now_utc);

    struct Seen {
        char nonce[kTokenMax + 1];
        int64_t expires;
    };
    HmacFn hmac_;
    std::string device_id_;
    uint8_t key_[kKeyBytes] = {};
    bool configured_ = false;
    Seen seen_[kNonceCache] = {};
};

// Builds and signs a message: v, type, id, ts and nonce (random) first, then
// `body`, then sig. Empty string on failure (crypto error, too big).
std::string BuildMessage(HmacFn hmac, RandomFn random, const uint8_t key[kKeyBytes],
                         const std::string& topic, MsgType type, const FlatObject& body,
                         int64_t now_utc);

// Constant-time comparison of two equally long buffers.
bool ConstantTimeEquals(const uint8_t* a, const uint8_t* b, size_t len);

}  // namespace relay
}  // namespace clawdin
