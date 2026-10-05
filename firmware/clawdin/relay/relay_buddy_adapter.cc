#include "relay_buddy_adapter.h"

namespace clawdin {
namespace relay {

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
    if (target_ != nullptr) target_->TurnCompleted();
    waiting_ = false;
    Send();
}

void RelayBuddyAdapter::Send() {
    if (target_ == nullptr) return;
    BuddyHeartbeat hb;
    const bool anything = has_prompt_ || waiting_;
    hb.total = anything ? 1 : 0;
    hb.running = 0;
    hb.waiting = anything ? 1 : 0;
    if (has_prompt_) {
        // The PC never sends a destructive command (pc_destructive stays false),
        // but the director checks the text again anyway.
        hb.SetPrompt(prompt_id_.c_str(), tool_.c_str(), hint_.c_str());
    }
    target_->Heartbeat(hb);
}

}  // namespace relay
}  // namespace clawdin
