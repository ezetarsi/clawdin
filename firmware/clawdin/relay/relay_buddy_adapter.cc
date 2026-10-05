#include "relay_buddy_adapter.h"

namespace clawdin {
namespace relay {

namespace {

size_t CodePoints(const std::string& s) {
    size_t n = 0;
    for (unsigned char c : s) {
        if ((c & 0xC0) != 0x80) n++;  // every byte but UTF-8 continuation bytes
    }
    return n;
}

}  // namespace

bool FitsBanner(const std::string& tool, const std::string& hint) {
    // GestureDirector::UpdateBanner: "<tool>: <hint>", or whichever is not empty.
    size_t n = CodePoints(tool) + CodePoints(hint);
    if (!tool.empty() && !hint.empty()) n += 2;
    return n <= kBannerMaxChars;
}

void RelayBuddyAdapter::Publish(const std::string& topic, const std::string& payload, bool retain) {
    if (publish_) publish_(topic, payload, retain);
}

void RelayBuddyAdapter::ShowPrompt(const char* prompt_id, const char* tool, const char* hint) {
    has_prompt_ = true;
    prompt_id_ = prompt_id != nullptr ? prompt_id : "";
    tool_ = tool != nullptr ? tool : "";
    hint_ = hint != nullptr ? hint : "";
    Send();
}

void RelayBuddyAdapter::ClearPrompt() {
    has_prompt_ = false;
    waiting_ = false;
    Send();
}

void RelayBuddyAdapter::NeedsYou() {
    waiting_ = true;
    Send();
}

void RelayBuddyAdapter::TurnDone() {
    if (BleOwnsDirector()) return;
    if (target_ != nullptr) target_->TurnCompleted();
    waiting_ = false;
    Send();
}

void RelayBuddyAdapter::HandOver() {
    // Claude Desktop's heartbeats drive the director from now on: an empty
    // heartbeat from here would close the prompt it may have just opened.
    has_prompt_ = false;
    waiting_ = false;
}

bool RelayBuddyAdapter::BleOwnsDirector() {
    if (!ble_alive_ || !ble_alive_()) return false;
    HandOver();  // RelayCore hands over too as soon as it sees the BLE link
    return true;
}

void RelayBuddyAdapter::Send() {
    if (target_ == nullptr || BleOwnsDirector()) return;
    BuddyHeartbeat hb;
    const bool anything = has_prompt_ || waiting_;
    hb.total = anything ? 1 : 0;
    hb.running = 0;
    hb.waiting = anything ? 1 : 0;
    if (has_prompt_) {
        // The PC never sends a destructive command nor one that does not fit
        // the banner, but the device checks again: the director looks for
        // destructive commands, and what it cannot show whole goes to the PC.
        hb.SetPrompt(prompt_id_.c_str(), tool_.c_str(), hint_.c_str(), !FitsBanner(tool_, hint_));
    }
    target_->Heartbeat(hb);
}

}  // namespace relay
}  // namespace clawdin
