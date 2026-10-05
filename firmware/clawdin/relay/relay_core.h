// RelayCore: the device side of the Claude Code relay over MQTT (docs/relay.md).
//
// Pure C++17 state machine, no ESP-IDF and no threads: the ESP-IDF glue
// (relay_esp.cc) feeds it MQTT events, the director's decisions and the BLE
// link state, all under one mutex, and the core answers through a RelaySink
// (publish, show/clear the prompt, notices).
//
//   req (signed, fresh, not seen)  -> ShowPrompt("r-<id>", tool, hint)
//                                     (a previous relay prompt gets "no_decision")
//   director decision for "r-<id>" -> publish dec {ref, outcome}, ClearPrompt
//   evt needs / done               -> NeedsYou / TurnDone
//   evt cancel {ref}               -> ClearPrompt (the PC stopped waiting)
//   BLE link to Claude Desktop up  -> presence {ble: true}; an open relay prompt
//                                     is dropped without touching the director
//                                     (HandOver); notices are ignored and each
//                                     request gets "needs_pc" right away (the
//                                     PC may have read a stale presence)
//   connected                      -> presence {online: true} (retained); the
//                                     LWT (PresencePayload(false)) says offline;
//                                     published again 5 s later and every 5 min
//                                     (a late LWT from a broker takeover must
//                                     not leave the device "offline")
//   req whose text has a NUL       -> "needs_pc" (the director would cut it)
//
// Never approves anything by itself: the outcome is whatever the director
// decided (ring, swipe, BOOT, timeout, needs_pc).
#pragma once

#include <cstdint>
#include <string>

#include "relay_protocol.h"

namespace clawdin {
namespace relay {

constexpr const char kPromptPrefix[] = "r-";
// Safety net if the director never answers (its own timeout is 30 s).
constexpr uint32_t kPromptSafetyMs = 40000;
// Retained presence again after connecting, and then every few minutes.
constexpr uint32_t kPresenceRecheckMs = 5000;
constexpr uint32_t kPresenceRefreshMs = 5 * 60 * 1000;

class RelaySink {
public:
    virtual ~RelaySink() = default;
    // QoS 1. Must not block (the ESP glue enqueues into esp-mqtt's outbox).
    virtual void Publish(const std::string& topic, const std::string& payload, bool retain) = 0;
    virtual void ShowPrompt(const char* prompt_id, const char* tool, const char* hint) = 0;
    virtual void ClearPrompt() = 0;
    virtual void NeedsYou() = 0;
    virtual void TurnDone() = 0;
    // The BLE layer took the display: forget the relay's prompt and notice
    // without sending anything to the director.
    virtual void HandOver() {}
};

struct RelayStats {
    uint32_t accepted = 0;
    uint32_t rejected = 0;
    Error last_error = Error::None;
    uint32_t decisions = 0;
};

class RelayCore {
public:
    RelayCore(HmacFn hmac, RandomFn random, RelaySink* sink);

    // False if the id or key are invalid (the core stays unconfigured).
    bool Configure(const std::string& device_id, const uint8_t key[kKeyBytes]);
    bool configured() const { return configured_; }
    const std::string& device_id() const { return device_id_; }
    std::string topic(MsgType type) const { return Topic(device_id_, type); }

    // Signed presence for the retained topic and for the MQTT last will.
    std::string PresencePayload(bool online, int64_t now_utc) const;

    void OnConnected(int64_t now_utc);
    void OnDisconnected();
    void OnMessage(const std::string& topic, const char* data, size_t len, int64_t now_utc, uint32_t now_ms);
    // From the director (clawdin_on_approval_decision's prompt id and outcome
    // name). True if the prompt belongs to the relay ("r-..."), handled or not.
    bool OnApprovalDecision(const char* prompt_id, const char* outcome, int64_t now_utc);
    void SetBleLink(bool connected, int64_t now_utc);
    void Tick(int64_t now_utc, uint32_t now_ms);

    bool connected() const { return connected_; }
    bool ble() const { return ble_; }
    bool prompt_open() const { return active_; }
    const std::string& prompt_id() const { return prompt_id_; }
    const RelayStats& stats() const { return stats_; }

private:
    void PublishDecision(const std::string& ref, const char* outcome, int64_t now_utc);
    void PublishPresence(int64_t now_utc);
    void Close(bool notify_display = true);

    HmacFn hmac_;
    RandomFn random_;
    RelaySink* sink_;
    Verifier verifier_;
    bool configured_ = false;
    std::string device_id_;
    uint8_t key_[kKeyBytes] = {};
    bool connected_ = false;
    bool ble_ = false;

    bool active_ = false;
    std::string req_id_;
    std::string prompt_id_;
    uint32_t opened_ms_ = 0;

    bool presence_clock_ = false;  // presence_ms_ is set (first Tick after connecting)
    uint32_t presence_ms_ = 0;
    uint32_t presence_wait_ms_ = kPresenceRecheckMs;

    RelayStats stats_;
};

}  // namespace relay
}  // namespace clawdin
