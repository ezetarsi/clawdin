#include "relay_core.h"

#include <cstring>

namespace clawdin {
namespace relay {

RelayCore::RelayCore(HmacFn hmac, RandomFn random, RelaySink* sink)
    : hmac_(hmac), random_(random), sink_(sink), verifier_(hmac) {}

bool RelayCore::Configure(const std::string& device_id, const uint8_t key[kKeyBytes]) {
    configured_ = false;
    if (!IsValidDeviceId(device_id.c_str()) || key == nullptr) return false;
    device_id_ = device_id;
    std::memcpy(key_, key, kKeyBytes);
    verifier_.Configure(device_id, key);
    configured_ = true;
    return true;
}

std::string RelayCore::PresencePayload(bool online, int64_t now_utc) const {
    if (!configured_) return std::string();
    FlatObject body;
    body.push_back(BoolField("online", online));
    body.push_back(BoolField("ble", online && ble_));
    return BuildMessage(hmac_, random_, key_, topic(MsgType::Presence), MsgType::Presence, body, now_utc);
}

void RelayCore::PublishPresence(int64_t now_utc) {
    if (!configured_ || !connected_ || sink_ == nullptr) return;
    const std::string payload = PresencePayload(true, now_utc);
    if (!payload.empty()) sink_->Publish(topic(MsgType::Presence), payload, true);
}

void RelayCore::PublishDecision(const std::string& ref, const char* outcome, int64_t now_utc) {
    if (!configured_ || sink_ == nullptr) return;
    FlatObject body;
    body.push_back(StringField("ref", ref));
    body.push_back(StringField("outcome", outcome));
    const std::string payload = BuildMessage(hmac_, random_, key_, topic(MsgType::Dec), MsgType::Dec, body, now_utc);
    if (payload.empty()) return;
    // Published even while disconnected: esp-mqtt keeps QoS 1 messages in its
    // outbox and sends them after reconnecting (the hook may still be waiting).
    sink_->Publish(topic(MsgType::Dec), payload, false);
    stats_.decisions++;
}

void RelayCore::Close(bool notify_display) {
    if (!active_) return;
    active_ = false;
    req_id_.clear();
    prompt_id_.clear();
    if (sink_ != nullptr && notify_display) sink_->ClearPrompt();
}

void RelayCore::OnConnected(int64_t now_utc) {
    connected_ = true;
    presence_clock_ = false;  // Tick starts the 5 s recheck
    PublishPresence(now_utc);
}

void RelayCore::OnDisconnected() { connected_ = false; }

void RelayCore::OnMessage(const std::string& topic_name, const char* data, size_t len, int64_t now_utc,
                          uint32_t now_ms) {
    if (!configured_ || sink_ == nullptr) return;
    Message msg;
    const Error error = verifier_.Verify(topic_name, data, len, now_utc, &msg);
    if (error != Error::None) {
        stats_.rejected++;
        stats_.last_error = error;
        return;
    }
    stats_.accepted++;
    // With the BLE link up, Claude Desktop drives the face and the permissions:
    // a heartbeat from here would overwrite its snapshot. A request still gets
    // an answer, so the PC (which may have read a replayed presence without
    // BLE) goes back to its own dialog right away instead of waiting 33 s.
    if (ble_) {
        if (msg.type == MsgType::Req) PublishDecision(msg.id, "needs_pc", now_utc);
        return;
    }
    if (msg.type == MsgType::Req && (msg.tool.find('\0') != std::string::npos ||
                                     msg.hint.find('\0') != std::string::npos)) {
        // A \u0000 would cut the text on the director: what it cannot show
        // whole, it does not approve.
        PublishDecision(msg.id, "needs_pc", now_utc);
        return;
    }
    if (msg.type == MsgType::Req) {
        if (active_) {
            // A newer request supersedes the open one: its hook stops waiting.
            PublishDecision(req_id_, "no_decision", now_utc);
            active_ = false;  // ShowPrompt below replaces it on the director
        }
        active_ = true;
        req_id_ = msg.id;
        prompt_id_ = std::string(kPromptPrefix) + msg.id;
        opened_ms_ = now_ms;
        sink_->ShowPrompt(prompt_id_.c_str(), msg.tool.c_str(), msg.hint.c_str());
    } else if (msg.type == MsgType::Evt) {
        if (msg.kind == "needs") {
            sink_->NeedsYou();
        } else if (msg.kind == "done") {
            sink_->TurnDone();
        } else if (msg.kind == "cancel" && active_ && msg.ref == req_id_) {
            Close();
        }
    }
    // dec and presence come from the device itself: nothing to do.
}

bool RelayCore::OnApprovalDecision(const char* prompt_id, const char* outcome, int64_t now_utc) {
    if (prompt_id == nullptr || std::strncmp(prompt_id, kPromptPrefix, sizeof(kPromptPrefix) - 1) != 0) {
        return false;  // a BLE prompt
    }
    if (!active_ || prompt_id_ != prompt_id || outcome == nullptr || !IsValidOutcome(outcome)) {
        return true;  // ours but stale (superseded, cancelled, already answered)
    }
    PublishDecision(req_id_, outcome, now_utc);
    // approved / denied / no_decision: the director already closed it. needs_pc:
    // the PC hook gives up right away and asks on the PC, so close it here too.
    Close();
    return true;
}

void RelayCore::SetBleLink(bool connected, int64_t now_utc) {
    if (connected == ble_) return;
    ble_ = connected;
    if (ble_ && sink_ != nullptr) {
        // Claude Desktop takes over; the hook sees presence {ble: true} and
        // stops waiting. Its heartbeats own the director now: closing the
        // relay prompt there could close the prompt Claude Desktop just sent.
        Close(false);
        sink_->HandOver();
    }
    PublishPresence(now_utc);
}

void RelayCore::Tick(int64_t now_utc, uint32_t now_ms) {
    if (active_ && static_cast<uint32_t>(now_ms - opened_ms_) >= kPromptSafetyMs) {
        PublishDecision(req_id_, "no_decision", now_utc);
        Close();
    }
    if (connected_) {
        if (!presence_clock_) {
            presence_clock_ = true;
            presence_ms_ = now_ms;
            presence_wait_ms_ = kPresenceRecheckMs;
        } else if (static_cast<uint32_t>(now_ms - presence_ms_) >= presence_wait_ms_) {
            PublishPresence(now_utc);
            presence_ms_ = now_ms;
            presence_wait_ms_ = kPresenceRefreshMs;
        }
    }
}

}  // namespace relay
}  // namespace clawdin
