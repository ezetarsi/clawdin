// RelayBuddyAdapter: turns RelayCore's actions into the same calls the BLE
// buddy layer makes (docs/arquitectura.md, section 4), so a relay prompt goes
// through the director's normal permission path: 'esperando' with the tool's
// icon, ring to approve, swipe/BOOT to deny, 30 s timeout, destructive
// commands to the PC, and clawdin_on_approval_decision at the end.
//
//   ShowPrompt(id, tool, hint) -> heartbeat {total 1, waiting 1, prompt}
//   ClearPrompt()              -> heartbeat without prompt (closes it on the director)
//   NeedsYou()                 -> heartbeat {waiting 1}: 'esperando' + "Te esperan en
//                                 la compu" until it goes stale (45 s) or is cleared
//   TurnDone()                 -> OnBuddyTurnCompleted ('tarea_lista') + clear
//   HandOver()                 -> nothing on the director (the BLE layer owns it now);
//                                 forgets the relay's prompt and notice
//
// The BLE probe (SetBleProbe, clawdin_buddy_ble_connected on the device) closes
// the gap until RelayCore learns that Claude Desktop is connected: while it
// says true, nothing reaches the director (as after HandOver). Otherwise a
// relay heartbeat in that window would close Claude Desktop's prompt, and the
// director would not reopen it (it remembers the closed id).
//
// What the device approves is at most what it shows: the director prints the
// prompt as "<tool>: <hint>" on ONE banner line. A prompt that does not fit
// (PromptFitsBanner, prompt_banner.h: the same rule as for BLE) goes with
// pc_destructive set, so the ring answers needs_pc ("En la compu").
//
// Every relay prompt goes with wake_screen set: you are away from the PC, so
// if it finds the screen dark (pocket, brightness 0) the director lights it
// and asks for a short sound (docs/relay.md, "En el bolsillo"). The one-way
// notices (NeedsYou, TurnDone) do not wake it.
//
// Pure C++17 (no ESP-IDF): the target is the face display on the device and a
// GestureDirector with a fake clock in the host tests.
#pragma once

#include <cstddef>
#include <functional>
#include <string>

#include "gesture_director.h"
#include "prompt_banner.h"
#include "relay_core.h"

namespace clawdin {
namespace relay {

class BuddyTarget {
public:
    virtual ~BuddyTarget() = default;
    virtual void Heartbeat(const BuddyHeartbeat& heartbeat) = 0;
    virtual void TurnCompleted() = 0;
};

class RelayBuddyAdapter : public RelaySink {
public:
    using PublishFn = std::function<void(const std::string& topic, const std::string& payload, bool retain)>;

    RelayBuddyAdapter(BuddyTarget* target, PublishFn publish)
        : target_(target), publish_(std::move(publish)) {}

    // Must not block: it is called with the relay's lock held.
    void SetBleProbe(std::function<bool()> ble_alive) { ble_alive_ = std::move(ble_alive); }

    void Publish(const std::string& topic, const std::string& payload, bool retain) override;
    void ShowPrompt(const char* prompt_id, const char* tool, const char* hint) override;
    void ClearPrompt() override;
    void NeedsYou() override;
    void TurnDone() override;
    void HandOver() override;

private:
    void Send();
    bool BleOwnsDirector();

    BuddyTarget* target_;
    PublishFn publish_;
    std::function<bool()> ble_alive_;
    bool has_prompt_ = false;
    std::string prompt_id_;
    std::string tool_;
    std::string hint_;
    bool waiting_ = false;
};

}  // namespace relay
}  // namespace clawdin
