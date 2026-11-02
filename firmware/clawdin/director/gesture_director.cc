#include "gesture_director.h"

#include <cmath>
#include <cstdio>
#include <cstring>

#include "destructive_command.h"
#include "prompt_banner.h"

namespace clawdin {

namespace {

constexpr float kRadToDeg = 57.29577951f;

bool SameId(const char* a, const char* b) {
    if (a == b) return true;
    if (a == nullptr || b == nullptr) return false;
    return std::strcmp(a, b) == 0;
}

bool Eq(const char* a, const char* b) { return a != nullptr && b != nullptr && std::strcmp(a, b) == 0; }

// Returns true when `src` did not fit (it was cut).
bool CopyStr(char* dst, size_t cap, const char* src) {
    if (src == nullptr) src = "";
    if (cap == 0) return src[0] != '\0';
    size_t n = std::strlen(src);
    const bool truncated = n >= cap;
    if (truncated) n = cap - 1;
    std::memcpy(dst, src, n);
    dst[n] = '\0';
    return truncated;
}

uint32_t Elapsed(uint32_t now, uint32_t since) { return now - since; }

// true when a >= b on a wrapping clock
bool AtOrAfter(uint32_t a, uint32_t b) { return static_cast<int32_t>(a - b) >= 0; }

float WrapDeg(float d) {
    while (d > 180.0f) d -= 360.0f;
    while (d <= -180.0f) d += 360.0f;
    return d;
}

struct Estimate {
    const char* id;
    uint32_t ms;
};

// One-shot lengths from the v2 mockup ('dur' in seconds).
const Estimate kEstimates[] = {
    {gid::kSorprendido, 1500}, {gid::kNoEntendi, 1800}, {gid::kUps, 1000},
    {gid::kAprobado, 1600},    {gid::kDenegado, 1400},  {gid::kTareaLista, 2400},
    {gid::kSubirNivel, 3000},  {gid::kMirada, 3500},    {gid::kToque, 250},
    {gid::kAy, 1200},          {gid::kMareado, 3000},   {gid::kSiesta, 4000},
    {gid::kUpa, 1400},         {gid::kEnCasa, 2200},    {gid::kChau, 2600},
    {gid::kSinSenal, 3500},    {gid::kVolumen, 1600},   {gid::kNacimiento, 4200},
    {gid::kTeVi, 1600},        {gid::kRisa, 2500},      {gid::kFallo, 1500},
    {gid::kEnLaCompu, 1800},   {gid::kSubirNivelCompacto, 1200},
};

constexpr uint32_t kTapEstimateMs = 600;
constexpr uint32_t kOneShotHardLimitMs = 10000;

}  // namespace

const char* LayerName(Layer layer) {
    switch (layer) {
        case Layer::Ambient: return "ambient";
        case Layer::Voice: return "voice";
        case Layer::OneShot: return "one_shot";
        case Layer::Code: return "code";
        case Layer::Prompt: return "prompt";
        case Layer::System: return "system";
    }
    return "?";
}

const char* ApprovalOutcomeName(ApprovalOutcome outcome) {
    switch (outcome) {
        case ApprovalOutcome::Approved: return "approved";
        case ApprovalOutcome::Denied: return "denied";
        case ApprovalOutcome::NoDecision: return "no_decision";
        case ApprovalOutcome::NeedsPc: return "needs_pc";
    }
    return "?";
}

int ApprovalToolKind(const char* tool) {
    if (tool == nullptr || tool[0] == '\0') return -1;
    char lower[kPromptToolMax] = {};
    for (size_t i = 0; i + 1 < sizeof(lower) && tool[i] != '\0'; i++) {
        const char ch = tool[i];
        lower[i] = (ch >= 'A' && ch <= 'Z') ? static_cast<char>(ch - 'A' + 'a') : ch;
    }
    if (std::strstr(lower, "web") != nullptr || std::strstr(lower, "fetch") != nullptr ||
        std::strstr(lower, "browser") != nullptr) {
        return 2;
    }
    if (std::strstr(lower, "edit") != nullptr || std::strstr(lower, "write") != nullptr ||
        std::strstr(lower, "notebook") != nullptr) {
        return 1;
    }
    if (std::strstr(lower, "bash") != nullptr || std::strstr(lower, "shell") != nullptr ||
        std::strstr(lower, "powershell") != nullptr || std::strstr(lower, "terminal") != nullptr) {
        return 0;
    }
    return -1;
}

void FormatTokensShort(uint64_t tokens, char* out, size_t out_size) {
    if (out == nullptr || out_size == 0) return;
    if (tokens < 1000) {
        std::snprintf(out, out_size, "%u", static_cast<unsigned>(tokens));
    } else {
        uint64_t k = tokens / 1000;
        if (k > 999) k = 999;
        std::snprintf(out, out_size, "%uK", static_cast<unsigned>(k));
    }
}

void BuddyHeartbeat::SetPrompt(const char* id, const char* tool, const char* hint, bool pc_destructive) {
    has_prompt = true;
    CopyStr(prompt.id, sizeof(prompt.id), id);
    prompt.tool_truncated = CopyStr(prompt.tool, sizeof(prompt.tool), tool);
    prompt.hint_truncated = CopyStr(prompt.hint, sizeof(prompt.hint), hint);
    prompt.pc_destructive = pc_destructive;
}

bool PromptNeedsPc(const BuddyPrompt& prompt) {
    // The same rule for BLE and the relay: what the banner does not show whole
    // (prompt_banner.h) is decided on the PC.
    return PromptIsDestructive(prompt) || !PromptFitsBanner(prompt.tool, prompt.hint);
}

bool PromptIsDestructive(const BuddyPrompt& prompt) {
    // Fail closed: what the device cannot see in full, it does not approve.
    if (prompt.pc_destructive || prompt.tool_truncated || prompt.hint_truncated) return true;
    if (IsDestructiveCommand(prompt.hint) || IsDestructiveCommand(prompt.tool)) return true;
    // The command may be split between both fields (tool "rm", hint "-rf /").
    char joined[kPromptToolMax + kPromptHintMax + 2];
    std::snprintf(joined, sizeof(joined), "%s %s", prompt.tool, prompt.hint);
    return IsDestructiveCommand(joined);
}

GestureDirector::GestureDirector(const DirectorConfig& config) : cfg_(config) {}

// Other tasks stamp their own times (BLE, buttons, MCP): a call can carry a
// time a little older than one already seen. Elapsed(older, newer) would be
// ~4.29e9 and fire every timeout at once, so time never goes backwards here.
uint32_t GestureDirector::Clock(uint32_t now) {
    if (has_clock_ && !AtOrAfter(now, last_now_)) return last_now_;
    has_clock_ = true;
    last_now_ = now;
    return now;
}

uint32_t GestureDirector::ClockConst(uint32_t now) const {
    return (has_clock_ && !AtOrAfter(now, last_now_)) ? last_now_ : now;
}
// ---------------------------------------------------------------------------
// Configuration / persistence

void GestureDirector::SetMode(Mode mode, uint32_t now) {
    now = Clock(now);
    mode_ = mode;
    RefreshBase(now);
}

void GestureDirector::SetNightHours(int start_hour, int end_hour) {
    auto hour = [](int h) { return h < 0 ? 0 : (h > 23 ? 23 : h); };
    cfg_.night_start_hour = hour(start_hour);
    cfg_.night_end_hour = hour(end_hour);
}

void GestureDirector::SetUserBrightness(int percent) {
    if (percent < 0) percent = 0;
    if (percent > 100) percent = 100;
    user_brightness_ = percent;
}

void GestureDirector::RestoreProgress(const DirectorProgress& progress) {
    progress_ = progress;
    celebrated_level_ = level();
    progress_dirty_ = false;
}

int GestureDirector::level() const {
    if (cfg_.level_tokens_step == 0) return 0;
    return static_cast<int>(progress_.lifetime_output_tokens / cfg_.level_tokens_step);
}

// ---------------------------------------------------------------------------
// xiaozhi

void GestureDirector::OnVoiceState(VoiceState state, uint32_t now) {
    now = Clock(now);
    if (state == voice_) {
        return;
    }
    const VoiceState old = voice_;
    const uint32_t old_since = voice_since_;
    voice_ = state;
    voice_since_ = now;
    MarkActivity(now);

    switch (state) {
        case VoiceState::Connecting:
        case VoiceState::Listening:
            if (old != VoiceState::Listening) {
                user_text_this_turn_ = false;
                emotion_base_ = nullptr;
                emotion_shown_ = false;
                pending_emotion_oneshot_ = nullptr;
            }
            system_emotion_base_ = nullptr;
            break;
        case VoiceState::Speaking:
        case VoiceState::Notifying:
            if (emotion_base_ != nullptr) {
                emotion_shown_ = true;
                emotion_shown_since_ = now;
            }
            if (pending_emotion_oneshot_ != nullptr) {
                const char* id = pending_emotion_oneshot_;
                pending_emotion_oneshot_ = nullptr;
                RequestOneShot(id, nullptr, Layer::OneShot, now,
                               SameId(id, gid::kRisa) ? 3000 : 4000, false);
            }
            system_emotion_base_ = nullptr;
            break;
        case VoiceState::Idle: {
            const bool boot_cancel =
                had_boot_short_ && Elapsed(now, last_boot_short_ms_) < 1500;
            if (old == VoiceState::Listening && !user_text_this_turn_ && !boot_cancel &&
                Elapsed(now, old_since) >= cfg_.no_entendi_min_listen_ms) {
                RequestOneShot(gid::kNoEntendi, nullptr, Layer::OneShot, now, 3000, false);
            }
            user_text_this_turn_ = false;
            emotion_base_ = nullptr;
            emotion_shown_ = false;
            pending_emotion_oneshot_ = nullptr;
            system_emotion_base_ = nullptr;
            break;
        }
        default:
            break;
    }
    RefreshBase(now);
}

void GestureDirector::OnEmotion(const char* emotion, uint32_t now) {
    now = Clock(now);
    if (emotion == nullptr || emotion[0] == '\0') {
        return;
    }
    const bool speaking = voice_ == VoiceState::Speaking || voice_ == VoiceState::Notifying;

    if (Eq(emotion, "neutral")) {
        emotion_base_ = nullptr;
        emotion_shown_ = false;
        system_emotion_base_ = nullptr;
        RefreshBase(now);
        return;
    }

    // Emotions that xiaozhi uses for its own alerts.
    if (Eq(emotion, "cloud_download") || Eq(emotion, "download")) {
        system_emotion_base_ = gid::kActualizando;
        RefreshBase(now);
        return;
    }
    if (Eq(emotion, "cloud_off")) {
        MarkActivity(now);
        RequestOneShot(gid::kSinSenal, gid::kUps, Layer::OneShot, now, 10000, false);
        RefreshBase(now);
        return;
    }
    if (Eq(emotion, "cancel") || Eq(emotion, "warning") || Eq(emotion, "triangle_exclamation") ||
        Eq(emotion, "circle_xmark")) {
        MarkActivity(now);
        RequestOneShot(gid::kUps, nullptr, Layer::OneShot, now, 2000, false);
        RefreshBase(now);
        return;
    }

    // Emotions from the LLM (xiaozhi-server EMOJI_MAP).
    const char* base = nullptr;
    const char* one_shot = nullptr;
    if (Eq(emotion, "happy") || Eq(emotion, "relaxed") || Eq(emotion, "cool") ||
        Eq(emotion, "confident") || Eq(emotion, "winking") || Eq(emotion, "delicious") ||
        Eq(emotion, "silly") || Eq(emotion, "embarrassed")) {
        base = gid::kContento;
    } else if (Eq(emotion, "laughing") || Eq(emotion, "funny")) {
        base = gid::kContento;
        one_shot = gid::kRisa;
    } else if (Eq(emotion, "sad") || Eq(emotion, "crying")) {
        base = gid::kTriste;
    } else if (Eq(emotion, "angry")) {
        base = gid::kEnojado;
    } else if (Eq(emotion, "loving") || Eq(emotion, "kissy")) {
        base = gid::kEnamorado;
    } else if (Eq(emotion, "surprised") || Eq(emotion, "shocked")) {
        one_shot = gid::kSorprendido;
    } else if (Eq(emotion, "thinking")) {
        base = gid::kPensando;
    } else if (Eq(emotion, "confused")) {
        base = gid::kConfundido;
    } else {
        return;  // sleepy, gear, link, robot_2, unknown: nothing to show
    }

    MarkActivity(now);
    if (base != nullptr) {
        emotion_base_ = base;
        emotion_shown_ = speaking;
        emotion_shown_since_ = now;
    }
    if (one_shot != nullptr) {
        if (speaking) {
            RequestOneShot(one_shot, nullptr, Layer::OneShot, now,
                           SameId(one_shot, gid::kRisa) ? 3000 : 4000, false);
        } else {
            pending_emotion_oneshot_ = one_shot;
        }
    }
    RefreshBase(now);
}

void GestureDirector::OnChatMessage(const char* role, const char* content, uint32_t now) {
    now = Clock(now);
    if (Eq(role, "user") && content != nullptr && content[0] != '\0') {
        user_text_this_turn_ = true;
        MarkActivity(now);
        RefreshBase(now);
    }
}

void GestureDirector::OnSystemSleep(bool sleeping, uint32_t now) {
    now = Clock(now);
    system_sleep_ = sleeping;
    if (!sleeping) {
        MarkActivity(now);
    }
    RefreshBase(now);
}

void GestureDirector::OnVolumeChanged(uint32_t now) {
    now = Clock(now);
    MarkActivity(now);
    RequestOneShot(gid::kVolumen, nullptr, Layer::OneShot, now, 800, false);
    RefreshBase(now);
}

// ---------------------------------------------------------------------------
// Touch

bool GestureDirector::TouchEligibleForPrompt(const TouchSession& session) const {
    return PressEligibleForPrompt(session.start_ms);
}

// A touch or BOOT press can decide a prompt only while the prompt is visible
// and only if it began after the prompt had been visible for prompt_guard_ms
// ('esperando' on a lit screen, no other prompt's one-shot over it). So a
// second drag meant for the previous prompt, or a touch that started on a
// black screen (pocket, brightness 0) or with the banner covered (system text
// while xiaozhi activates, the pairing passkey), never decides this one.
bool GestureDirector::PressEligibleForPrompt(uint32_t press_start_ms) const {
    if (!prompt_.open || !prompt_.visible || SystemActive() || BannerCovered()) return false;
    return AtOrAfter(press_start_ms, prompt_.visible_since_ms + cfg_.prompt_guard_ms);
}

void GestureDirector::UpdatePromptVisibility(uint32_t now) {
    const bool covered = oneshot_.active && !oneshot_.keeps_prompt_visible;
    const bool visible = prompt_.open && !SystemActive() && !BannerCovered() && !covered &&
                         BrightnessPercent(now) > 0;
    if (visible && !prompt_.visible) {
        prompt_.visible_since_ms = now;
    }
    prompt_.visible = visible;
}

void GestureDirector::OnTouchDown(float x, float y, uint32_t now) {
    now = Clock(now);
    MarkActivity(now);
    // A relay prompt that lit the screen in the pocket is answered without
    // leaving it: when it is over the screen goes dark again. The IMU says
    // when Clawdin really came out (FaceUp).
    if (pocket_ && !PromptWakeActive()) {
        ExitPocket(now, false);
    }
    touch_ = TouchSession();
    touch_.active = true;
    touch_.began_face_down = pocket_;
    touch_.start_ms = now;
    touch_.x0 = touch_.x = x;
    touch_.y0 = touch_.y = y;
    const float dx = x - cfg_.center_x;
    const float dy = y - cfg_.center_y;
    touch_.prev_on_ring = std::sqrt(dx * dx + dy * dy) > cfg_.ring_min_radius;
    touch_.prev_angle_deg = std::atan2(dy, dx) * kRadToDeg;
    RefreshBase(now);
}

void GestureDirector::OnTouchMove(float x, float y, uint32_t now) {
    now = Clock(now);
    if (!touch_.active) {
        OnTouchDown(x, y, now);
        return;
    }
    last_activity_ms_ = now;
    const float sx = x - touch_.x;
    const float sy = y - touch_.y;
    touch_.path += std::sqrt(sx * sx + sy * sy);

    const float dx = x - cfg_.center_x;
    const float dy = y - cfg_.center_y;
    const bool on_ring = std::sqrt(dx * dx + dy * dy) > cfg_.ring_min_radius;
    const float angle = std::atan2(dy, dx) * kRadToDeg;

    if (prompt_.open && !touch_.decided && TouchEligibleForPrompt(touch_)) {
        if (on_ring && touch_.prev_on_ring) {
            const float step = WrapDeg(angle - touch_.prev_angle_deg);
            if (std::fabs(step) <= cfg_.max_step_degrees) {
                touch_.ring_acc_deg += step;  // clockwise on screen (y down) is positive
            }
        } else if (!on_ring) {
            touch_.ring_acc_deg = 0.0f;  // left the ring: start over
        }
        // Face down (pocket_), nobody is looking at the banner: a ring there
        // is the cloth or a leg, so it never approves (nor sends it to the
        // PC). To approve, take it out: FaceUp leaves the pocket. Swipe and
        // BOOT 1 s still deny, which is always safe.
        if (touch_.ring_acc_deg >= cfg_.approve_degrees && !pocket_ && !touch_.began_face_down) {
            touch_.decided = true;
            Approve(now);
        }
    }
    touch_.prev_on_ring = on_ring;
    touch_.prev_angle_deg = angle;
    touch_.x = x;
    touch_.y = y;

    if (!prompt_.open && !touch_.stroke && Elapsed(now, touch_.start_ms) >= cfg_.stroke_min_ms &&
        touch_.path >= cfg_.stroke_min_path) {
        touch_.stroke = true;
    }
    RefreshBase(now);
}

void GestureDirector::OnTouchUp(float x, float y, uint32_t now) {
    now = Clock(now);
    if (!touch_.active) {
        return;
    }
    if (x != touch_.x || y != touch_.y) {
        OnTouchMove(x, y, now);
    }
    MarkActivity(now);
    const bool was_stroke = touch_.stroke;
    const float dx = x - touch_.x0;
    const float dy = y - touch_.y0;
    const float disp = std::sqrt(dx * dx + dy * dy);
    const uint32_t dur = Elapsed(now, touch_.start_ms);

    if (prompt_.open) {
        if (!touch_.decided && TouchEligibleForPrompt(touch_)) {
            const bool swipe_down = dy >= cfg_.swipe_min_dy && dy >= 2.0f * std::fabs(dx) &&
                                    dur <= cfg_.swipe_max_ms &&
                                    touch_.path <= cfg_.swipe_max_straightness * disp &&
                                    std::fabs(touch_.ring_acc_deg) < 90.0f;
            if (swipe_down) {
                touch_.decided = true;
                Deny(now);
            }
        }
    } else if (!touch_.decided && !was_stroke) {
        if (dur <= cfg_.tap_max_ms && disp <= cfg_.tap_max_move) {
            if (has_last_tap_ && Elapsed(now, last_tap_ms_) <= cfg_.double_tap_ms) {
                has_last_tap_ = false;
                RequestOneShot(gid::kMirada, nullptr, Layer::Code, now, 1000, false);
            } else {
                has_last_tap_ = true;
                last_tap_ms_ = now;
                RequestTap(x, y, now);
            }
        }
    }
    if (was_stroke) {
        stroke_lingering_ = true;
        stroke_end_ms_ = now;
    }
    touch_.active = false;
    touch_.stroke = false;
    RefreshBase(now);
}

// ---------------------------------------------------------------------------
// BOOT button

void GestureDirector::OnBootDown(uint32_t now) {
    now = Clock(now);
    boot_down_ = true;
    boot_down_ms_ = now;
    boot_long_fired_ = false;
    MarkActivity(now);
    if (pocket_ && !PromptWakeActive()) {  // as with a touch (OnTouchDown)
        ExitPocket(now, false);
    }
    RefreshBase(now);
}

void GestureDirector::OnBootUp(uint32_t now) {
    now = Clock(now);
    if (!boot_down_) {
        return;
    }
    boot_down_ = false;
    MarkActivity(now);
    const uint32_t held = Elapsed(now, boot_down_ms_);
    if (!boot_long_fired_ && held >= cfg_.boot_long_ms) {
        boot_long_fired_ = true;
        if (PressEligibleForPrompt(boot_down_ms_)) {
            Deny(now);
        }
        RefreshBase(now);
        return;
    }
    if (boot_long_fired_) {
        RefreshBase(now);
        return;
    }
    // Short press.
    if (prompt_.open || PromptWakeActive()) {
        // Consumed: never open a voice chat over a prompt, nor over its
        // 'aprobado' / 'denegado' while the alert keeps the pocket lit (the
        // chat would run in the pocket with the screen going dark).
        RefreshBase(now);
        return;
    }
    if (voice_ == VoiceState::Speaking) {
        RequestOneShot(gid::kUps, nullptr, Layer::OneShot, now, 1000, false);
    }
    had_boot_short_ = true;
    last_boot_short_ms_ = now;
    PushAction(BoardAction::ToggleChat);
    RefreshBase(now);
}

// ---------------------------------------------------------------------------
// Power / sensors

void GestureDirector::OnVbus(bool present, uint32_t now) {
    now = Clock(now);
    if (!vbus_raw_known_ || present != vbus_raw_) {
        vbus_raw_known_ = true;
        vbus_raw_ = present;
        vbus_raw_since_ = now;
    }
}

void GestureDirector::OnBattery(int percent, bool charging, uint32_t now) {
    now = Clock(now);
    battery_percent_ = percent;
    charging_ = charging;
    RefreshBase(now);
}

void GestureDirector::OnImu(ImuEvent event, uint32_t now) {
    now = Clock(now);
    switch (event) {
        case ImuEvent::Shake:
            if (pocket_) break;
            MarkActivity(now);
            RequestOneShot(gid::kMareado, nullptr, Layer::OneShot, now, 8000, false);
            break;
        case ImuEvent::Pickup:
            if (pocket_) break;
            MarkActivity(now);
            if (dock_ != DockState::Present) {  // undocking is reported by VBUS
                RequestOneShot(gid::kUpa, nullptr, Layer::OneShot, now, 4000, false);
            }
            break;
        case ImuEvent::FaceDown:
            if (!pocket_) {
                pocket_ = true;
                pocket_since_ = now;
                touch_ = TouchSession();
                RequestOneShot(gid::kSiesta, nullptr, Layer::OneShot, now, 0, false);
            }
            break;
        case ImuEvent::FaceUp:
            if (pocket_) {
                ExitPocket(now, true);
            }
            break;
    }
    RefreshBase(now);
}

void GestureDirector::ExitPocket(uint32_t now, bool greet) {
    pocket_ = false;
    MarkActivity(now);
    if (oneshot_.active && SameId(oneshot_.id, gid::kSiesta)) {
        oneshot_.active = false;
    }
    if (greet) {
        RequestOneShot(gid::kTeVi, nullptr, Layer::OneShot, now, 0, false);
    }
}

void GestureDirector::SetLocalTime(int day_key, int hour, int minute, int second) {
    (void)second;
    has_time_ = day_key >= 0;
    day_key_ = day_key;
    hour_ = hour;
    minute_ = minute;
    if (has_time_) {
        RollDay();
    }
}

void GestureDirector::RollDay() {
    if (has_time_ && day_key_ >= 0 && day_key_ != progress_.celebration_day_key) {
        progress_.celebration_day_key = day_key_;
        progress_.celebrations_today = 0;
        progress_.tokens_today = 0;
        progress_dirty_ = true;
    }
}

bool GestureDirector::IsNight() const {
    if (!has_time_) return false;
    const int s = cfg_.night_start_hour;
    const int e = cfg_.night_end_hour;
    if (s == e) return false;
    if (s > e) return hour_ >= s || hour_ < e;
    return hour_ >= s && hour_ < e;
}

bool GestureDirector::IsSleeping(uint32_t now) const {
    now = ClockConst(now);
    if (system_sleep_) return true;
    const uint32_t idle = Elapsed(now, last_activity_ms_);
    if (IsNight()) return idle >= cfg_.night_sleep_after_ms;
    if (dock_ == DockState::Present) return false;  // the dock shows the clock instead
    return idle >= cfg_.sleep_after_ms;
}

// ---------------------------------------------------------------------------
// Claude Code buddy

bool GestureDirector::HeartbeatFresh(uint32_t now) const {
    now = ClockConst(now);
    return has_heartbeat_ && Elapsed(now, heartbeat_ms_) < cfg_.heartbeat_stale_ms;
}

bool GestureDirector::CodeRunning(uint32_t now) const {
    return HeartbeatFresh(now) && heartbeat_.running > 0;
}

void GestureDirector::OnBuddyHeartbeat(const BuddyHeartbeat& heartbeat, uint32_t now) {
    now = Clock(now);
    heartbeat_ = heartbeat;
    has_heartbeat_ = true;
    heartbeat_ms_ = now;
    if (heartbeat.running > 0 || heartbeat.waiting > 0) {
        MarkActivity(now);
    }
    if (heartbeat.has_prompt && heartbeat.prompt.id[0] != '\0') {
        if (prompt_.open && Eq(prompt_.prompt.id, heartbeat.prompt.id)) {
            const bool changed = std::strcmp(prompt_.prompt.tool, heartbeat.prompt.tool) != 0 ||
                                 std::strcmp(prompt_.prompt.hint, heartbeat.prompt.hint) != 0;
            prompt_.prompt = heartbeat.prompt;
            if (PromptNeedsPc(prompt_.prompt)) {
                prompt_.destructive = true;  // never goes back to approvable
            }
            if (changed) {
                // The user is now looking at another command: restart the
                // guard so a touch that began before cannot decide it.
                prompt_.visible = false;
            }
        } else if (!IdRecentlyClosed(heartbeat.prompt.id)) {
            if (prompt_.open) {
                ClosePrompt();  // superseded: it was answered somewhere else
            }
            OpenPrompt(heartbeat.prompt, now);
        }
    } else if (prompt_.open) {
        ClosePrompt();  // resolved on the PC
    }
    UpdateBanner();
    RefreshBase(now);
}

void GestureDirector::OnBuddyTurnCompleted(uint32_t now) {
    now = Clock(now);
    MarkActivity(now);
    const uint32_t cooldown = mode_ == Mode::Drama ? cfg_.tarea_lista_cooldown_drama_ms
                                                   : cfg_.tarea_lista_cooldown_office_ms;
    RequestOneShot(gid::kTareaLista, nullptr, Layer::Code, now, cooldown, true);
    RefreshBase(now);
}

void GestureDirector::OnBuddyTokens(uint64_t output_tokens_total, uint32_t now) {
    now = Clock(now);
    uint64_t delta;
    if (!progress_.has_last_reported) {
        delta = output_tokens_total;
    } else if (output_tokens_total >= progress_.last_reported_total) {
        delta = output_tokens_total - progress_.last_reported_total;
    } else {
        delta = output_tokens_total;  // the PC counter was reset
    }
    if (!progress_.has_last_reported || progress_.last_reported_total != output_tokens_total) {
        progress_.last_reported_total = output_tokens_total;
        progress_.has_last_reported = true;
        progress_dirty_ = true;
    }
    if (delta > 0) {
        RollDay();
        progress_.lifetime_output_tokens += delta;
        progress_.tokens_today += delta;
        progress_dirty_ = true;
    }
    CheckLevelUp(now);
    RefreshBase(now);
}

void GestureDirector::OnCommandFailed(uint32_t now) {
    now = Clock(now);
    MarkActivity(now);
    RequestOneShot(gid::kFallo, gid::kUps, Layer::Code, now, 4000, false);
    RefreshBase(now);
}

void GestureDirector::OnBuddyDisconnected(uint32_t now) {
    now = Clock(now);
    has_heartbeat_ = false;
    heartbeat_ = BuddyHeartbeat();
    if (prompt_.open) {
        ClosePrompt(/*remember=*/false);  // not answered: it may come back on reconnect
    }
    UpdateBanner();
    RefreshBase(now);
}

void GestureDirector::CheckLevelUp(uint32_t now) {
    const int lvl = level();
    if (lvl > celebrated_level_) {
        celebrated_level_ = lvl;
        pending_levelup_ = true;
    }
    if (pending_levelup_ && !prompt_.open) {
        CelebrateLevelUp(now);
    }
}

void GestureDirector::CelebrateLevelUp(uint32_t now) {
    if (IsNight()) {
        return;  // no celebrations at night: it waits for the morning
    }
    if (prompt_.open || pocket_) {
        return;  // keep it pending
    }
    RollDay();
    const bool full = progress_.celebrations_today < cfg_.max_full_celebrations_per_day;
    const bool played = full ? RequestOneShot(gid::kSubirNivel, nullptr, Layer::Code, now, 0, true)
                             : RequestOneShot(gid::kSubirNivelCompacto, gid::kTeVi, Layer::Code,
                                              now, 0, true);
    if (played) {
        pending_levelup_ = false;
        if (full) {
            progress_.celebrations_today++;
            progress_dirty_ = true;
        }
    }
}

// ---------------------------------------------------------------------------
// Prompt

void GestureDirector::OpenPrompt(const BuddyPrompt& prompt, uint32_t now) {
    if (oneshot_.active && oneshot_.layer == Layer::Prompt) {
        // The previous prompt's 'aprobado'/'denegado' is still on screen: cut
        // it so the new prompt is what the user sees (and the guard counts
        // from there).
        interrupt_next_base_ = true;
    }
    prompt_ = PromptState();
    prompt_.open = true;
    prompt_.prompt = prompt;
    prompt_.arrived_ms = now;
    prompt_.destructive = PromptNeedsPc(prompt);
    WakeForPrompt(prompt, now);
    MarkActivity(now);
    UpdateBanner();
}

// A relay prompt (you are away from the PC) that finds the screen dark, in
// the pocket or at brightness 0, lights it for itself and asks the board for
// a short sound: by day and with xiaozhi idle only, so it never talks over a
// conversation nor wakes anyone at night. When the prompt closes (decision,
// 30 s, the PC answered) and its 'aprobado' / 'denegado' ends, the screen
// goes back to what it was (BrightnessPercent). A prompt from Claude Desktop
// (BLE: you are at the PC) never wakes it.
void GestureDirector::WakeForPrompt(const BuddyPrompt& prompt, uint32_t now) {
    prompt_wake_ = false;
    if (!prompt.wake_screen) return;
    if (!pocket_ && Brightness(now, /*ignore_pocket=*/false) > 0) return;  // already in sight
    prompt_wake_ = true;
    // Only the screen at night, in a conversation, and also while the clock is
    // unknown (no OTA answer yet: it could be 3 am; the relay keeps its own UTC).
    if (!has_time_ || IsNight() || voice_ != VoiceState::Idle) return;
    if (has_chime_ && Elapsed(now, last_chime_ms_) < cfg_.prompt_chime_cooldown_ms) return;
    has_chime_ = true;
    last_chime_ms_ = now;
    PushAction(BoardAction::PromptChime);
}

bool GestureDirector::PromptWakeActive() const {
    return prompt_wake_ && (prompt_.open || (oneshot_.active && oneshot_.layer == Layer::Prompt));
}

void GestureDirector::ClosePrompt(bool remember) {
    if (prompt_.open && remember) {
        RememberClosed(prompt_.prompt.id);
    }
    prompt_ = PromptState();
    UpdateBanner();
}

bool GestureDirector::IdRecentlyClosed(const char* id) const {
    for (int i = 0; i < kClosedIds; i++) {
        if (closed_ids_[i][0] != '\0' && Eq(closed_ids_[i], id)) {
            return true;
        }
    }
    return false;
}

void GestureDirector::RememberClosed(const char* id) {
    if (id == nullptr || id[0] == '\0') return;
    CopyStr(closed_ids_[closed_next_], kPromptIdMax, id);
    closed_next_ = (closed_next_ + 1) % kClosedIds;
}

void GestureDirector::Approve(uint32_t now) {
    if (!prompt_.open) return;
    if (prompt_.destructive) {
        if (!CooldownActive(gid::kEnLaCompu, now, cfg_.needs_pc_cooldown_ms)) {
            PushApproval(prompt_.prompt.id, ApprovalOutcome::NeedsPc);
            if (RequestOneShot(gid::kEnLaCompu, gid::kNoEntendi, Layer::Prompt, now,
                               cfg_.needs_pc_cooldown_ms, false)) {
                oneshot_.keeps_prompt_visible = true;  // it belongs to this prompt
            }
        }
        prompt_.needs_pc_shown = true;
        UpdateBanner();
        return;
    }
    PushApproval(prompt_.prompt.id, ApprovalOutcome::Approved);
    ClosePrompt();
    RequestOneShot(gid::kAprobado, nullptr, Layer::Prompt, now, 0, false);
}

void GestureDirector::Deny(uint32_t now) {
    if (!prompt_.open) return;
    PushApproval(prompt_.prompt.id, ApprovalOutcome::Denied);
    ClosePrompt();
    RequestOneShot(gid::kDenegado, nullptr, Layer::Prompt, now, 0, false);
}

void GestureDirector::UpdateBanner() {
    if (prompt_.open) {
        const char* tool = prompt_.prompt.tool;
        const char* hint = prompt_.prompt.hint;
        const char* what = hint[0] != '\0' ? hint : tool;
        if (prompt_.destructive) {
            std::snprintf(banner_, sizeof(banner_), "En la compu: %s", what);
        } else if (tool[0] != '\0' && hint[0] != '\0') {
            std::snprintf(banner_, sizeof(banner_), "%s: %s", tool, hint);
        } else {
            std::snprintf(banner_, sizeof(banner_), "%s", what);
        }
    } else if (has_heartbeat_ && heartbeat_.waiting > 0) {
        std::snprintf(banner_, sizeof(banner_), "%s", "Te esperan en la compu");
    } else {
        banner_[0] = '\0';
    }
}

// ---------------------------------------------------------------------------
// Pomodoro / boot

void GestureDirector::StartPomodoro(uint32_t now, uint32_t duration_ms) {
    now = Clock(now);
    pomodoro_active_ = true;
    pomodoro_done_pending_ = false;
    pomodoro_start_ms_ = now;
    pomodoro_ms_ = duration_ms != 0 ? duration_ms : cfg_.pomodoro_ms;
    MarkActivity(now);
    RefreshBase(now);
}

void GestureDirector::StopPomodoro(uint32_t now) {
    now = Clock(now);
    pomodoro_active_ = false;
    MarkActivity(now);
    RefreshBase(now);
}

uint32_t GestureDirector::PomodoroRemainingMs(uint32_t now) const {
    now = ClockConst(now);
    if (!pomodoro_active_) return 0;
    const uint32_t e = Elapsed(now, pomodoro_start_ms_);
    return e >= pomodoro_ms_ ? 0 : pomodoro_ms_ - e;
}

void GestureDirector::OnBoot(uint32_t now) {
    now = Clock(now);
    MarkActivity(now);
    if (!progress_.born) {
        progress_.born = true;
        progress_dirty_ = true;
        RequestOneShot(gid::kNacimiento, nullptr, Layer::System, now, 0, false);
    }
    RefreshBase(now);
}

// ---------------------------------------------------------------------------
// Face feedback / clock

void GestureDirector::OnFaceStatus(bool one_shot_playing, uint32_t now) {
    now = Clock(now);
    face_feedback_ = true;
    if (!one_shot_playing && oneshot_.active) {
        oneshot_.active = false;
        RefreshBase(now);
    }
}

void GestureDirector::Tick(uint32_t now) {
    now = Clock(now);
    // BOOT held long enough: deny.
    if (boot_down_ && !boot_long_fired_ && Elapsed(now, boot_down_ms_) >= cfg_.boot_long_ms) {
        boot_long_fired_ = true;
        if (PressEligibleForPrompt(boot_down_ms_)) {
            Deny(now);
        }
    }

    // Dock (VBUS) debounce.
    if (vbus_raw_known_) {
        if (vbus_raw_ && dock_ != DockState::Present &&
            Elapsed(now, vbus_raw_since_) >= cfg_.vbus_present_stable_ms) {
            const bool initial = dock_ == DockState::Unknown;
            dock_ = DockState::Present;
            if (!initial) {
                MarkActivity(now);
                RequestOneShot(gid::kEnCasa, nullptr, Layer::OneShot, now, 4000, false);
            }
        } else if (!vbus_raw_ && dock_ != DockState::Absent &&
                   Elapsed(now, vbus_raw_since_) >= cfg_.vbus_absent_stable_ms) {
            const bool initial = dock_ == DockState::Unknown;
            dock_ = DockState::Absent;
            if (!initial) {
                MarkActivity(now);
                RequestOneShot(gid::kUpa, nullptr, Layer::OneShot, now, 4000, false);
            }
        }
    }

    // Approval timeout.
    if (prompt_.open && Elapsed(now, prompt_.arrived_ms) >= cfg_.approval_timeout_ms) {
        PushApproval(prompt_.prompt.id, ApprovalOutcome::NoDecision);
        ClosePrompt();
    }

    // Stale heartbeat: Claude Desktop went away.
    if (has_heartbeat_ && !HeartbeatFresh(now)) {
        has_heartbeat_ = false;
        heartbeat_ = BuddyHeartbeat();
        if (prompt_.open) {
            ClosePrompt(/*remember=*/false);
        }
        UpdateBanner();
    }

    // Pomodoro finished: 'tarea_lista' as a notice, not a celebration (it also
    // shows at night). Over a prompt or in the pocket it waits a little.
    if (pomodoro_active_ && Elapsed(now, pomodoro_start_ms_) >= pomodoro_ms_) {
        pomodoro_active_ = false;
        MarkActivity(now);
        pomodoro_done_pending_ = true;
        pomodoro_done_ms_ = now;
    }
    if (pomodoro_done_pending_) {
        if (Elapsed(now, pomodoro_done_ms_) >= cfg_.pomodoro_done_wait_ms ||
            RequestOneShot(gid::kTareaLista, nullptr, Layer::Code, now, 0, false)) {
            pomodoro_done_pending_ = false;
        }
    }

    if (stroke_lingering_ && Elapsed(now, stroke_end_ms_) >= cfg_.stroke_linger_ms) {
        stroke_lingering_ = false;
    }

    if (pending_levelup_ && !prompt_.open) {
        CelebrateLevelUp(now);
    }

    RefreshBase(now);
}

// ---------------------------------------------------------------------------
// Base resolution

bool GestureDirector::SystemActive() const {
    return voice_ == VoiceState::WifiConfiguring || voice_ == VoiceState::Upgrading ||
           voice_ == VoiceState::FatalError || system_emotion_base_ != nullptr;
}

// The display draws something else where the banner goes: xiaozhi's text
// while it activates (ClawdinFaceDisplay: IsSystemTextState) or the pairing
// passkey (SetBannerCovered). The face may still show 'esperando'.
bool GestureDirector::BannerCovered() const {
    return banner_covered_ || voice_ == VoiceState::Activating;
}

GestureDirector::BaseChoice GestureDirector::ResolveBase(uint32_t now) const {
    if (SystemActive()) {
        if (voice_ == VoiceState::Upgrading) return {gid::kActualizando, gid::kReposo, Layer::System};
        if (voice_ == VoiceState::FatalError) return {gid::kTriste, gid::kReposo, Layer::System};
        if (system_emotion_base_ != nullptr) return {system_emotion_base_, gid::kReposo, Layer::System};
        return {gid::kReposo, nullptr, Layer::System};  // WiFi setup: the banner explains
    }
    if (prompt_.open) {
        return {gid::kEsperando, gid::kReposo, Layer::Prompt};
    }
    if (HeartbeatFresh(now)) {
        if (heartbeat_.waiting > 0) return {gid::kEsperando, gid::kTrabajando, Layer::Code};
        if (heartbeat_.running > 0) return {gid::kTrabajando, gid::kReposo, Layer::Code};
    }
    if (touch_.stroke || (stroke_lingering_ && Elapsed(now, stroke_end_ms_) < cfg_.stroke_linger_ms)) {
        return {gid::kMimos, gid::kReposo, Layer::OneShot};
    }
    switch (voice_) {
        case VoiceState::Connecting:
        case VoiceState::Listening:
        case VoiceState::Speaking:
        case VoiceState::Notifying:
        case VoiceState::AudioTesting:
            return VoiceBase(now);
        default:
            break;
    }
    return AmbientBase(now);
}

GestureDirector::BaseChoice GestureDirector::VoiceBase(uint32_t now) const {
    switch (voice_) {
        case VoiceState::Listening:
            return {user_text_this_turn_ ? gid::kPensando : gid::kEscuchando, gid::kReposo,
                    Layer::Voice};
        case VoiceState::Speaking:
        case VoiceState::Notifying:
            if (emotion_base_ != nullptr && emotion_shown_ &&
                (mode_ == Mode::Drama ||
                 Elapsed(now, emotion_shown_since_) < cfg_.emotion_hold_office_ms)) {
                return {emotion_base_, gid::kHablando, Layer::Voice};
            }
            return {gid::kHablando, gid::kReposo, Layer::Voice};
        default:
            return {gid::kEscuchando, gid::kReposo, Layer::Voice};
    }
}

GestureDirector::BaseChoice GestureDirector::AmbientBase(uint32_t now) const {
    if (pocket_) return {gid::kDurmiendo, gid::kReposo, Layer::Ambient};
    if (pomodoro_active_) return {gid::kFoco, gid::kReposo, Layer::Ambient};
    if (battery_percent_ >= 0 && battery_percent_ <= cfg_.low_battery_percent && !charging_ &&
        dock_ != DockState::Present) {
        return {gid::kHambre, gid::kReposo, Layer::Ambient};
    }
    if (IsSleeping(now)) return {gid::kDurmiendo, gid::kReposo, Layer::Ambient};
    if (dock_ == DockState::Present && has_time_ && !IsNight() &&
        Elapsed(now, last_activity_ms_) >= cfg_.idle_to_clock_ms) {
        return {gid::kReloj, gid::kReposo, Layer::Ambient};
    }
    return {gid::kReposo, nullptr, Layer::Ambient};
}

void GestureDirector::RefreshBase(uint32_t now) {
    UpdateOneShot(now);
    if (prompt_wake_ && !PromptWakeActive()) {
        prompt_wake_ = false;  // the prompt and its answer are over: dark again
    }
    const BaseChoice b = ResolveBase(now);
    const bool force = interrupt_next_base_ && oneshot_.active && b.layer >= oneshot_.layer;
    interrupt_next_base_ = false;
    if (SameId(b.id, emitted_base_id_) && !force) {
        emitted_base_layer_ = b.layer;
        UpdatePromptVisibility(now);
        return;
    }
    // FaceEngine::setBase() keeps a running one-shot and shows the new base
    // when it ends (ignoring the one-shot's 'after'), so the base is sent right
    // away. Only a more important base (or a new prompt over the previous
    // prompt's 'aprobado'/'denegado') cuts the one-shot.
    bool interrupt = false;
    if (oneshot_.active && (force || b.layer > oneshot_.layer)) {
        oneshot_.active = false;
        interrupt = true;
    }
    FaceCommand cmd;
    cmd.type = CommandType::SetBase;
    cmd.id = b.id;
    cmd.fallback = b.fallback;
    cmd.layer = b.layer;
    cmd.interrupt = interrupt;
    PushCommand(cmd);
    emitted_base_id_ = b.id;
    emitted_base_layer_ = b.layer;
    UpdatePromptVisibility(now);
}

// ---------------------------------------------------------------------------
// One-shots

void GestureDirector::UpdateOneShot(uint32_t now) {
    if (!oneshot_.active) return;
    const uint32_t e = Elapsed(now, oneshot_.started_ms);
    if ((!face_feedback_ && e >= oneshot_.estimate_ms) || e >= kOneShotHardLimitMs) {
        oneshot_.active = false;
    }
}

uint32_t GestureDirector::EstimateMs(const char* id) const {
    for (const Estimate& e : kEstimates) {
        if (SameId(e.id, id)) return e.ms;
    }
    return cfg_.default_oneshot_ms;
}

bool GestureDirector::CooldownActive(const char* id, uint32_t now, uint32_t cooldown_ms) const {
    for (const Cooldown& c : cooldowns_) {
        if (c.id != nullptr && SameId(c.id, id)) {
            return Elapsed(now, c.last_ms) < cooldown_ms;
        }
    }
    return false;
}

void GestureDirector::MarkCooldown(const char* id, uint32_t now) {
    int slot = -1;
    for (int i = 0; i < kCooldowns; i++) {
        if (cooldowns_[i].id != nullptr && SameId(cooldowns_[i].id, id)) {
            slot = i;
            break;
        }
        if (slot < 0 && cooldowns_[i].id == nullptr) {
            slot = i;
        }
    }
    if (slot < 0) {
        // Replace the oldest entry.
        slot = 0;
        for (int i = 1; i < kCooldowns; i++) {
            if (Elapsed(now, cooldowns_[i].last_ms) > Elapsed(now, cooldowns_[slot].last_ms)) {
                slot = i;
            }
        }
    }
    cooldowns_[slot].id = id;
    cooldowns_[slot].last_ms = now;
}

bool GestureDirector::RequestOneShot(const char* id, const char* fallback, Layer layer,
                                     uint32_t now, uint32_t cooldown_ms, bool celebration) {
    if (celebration && (prompt_.open || IsNight())) {
        return false;
    }
    // In the pocket only 'siesta', and the answer to a prompt that woke the
    // screen ('aprobado', 'denegado', 'en_la_compu').
    if (pocket_ && !SameId(id, gid::kSiesta) && !(prompt_wake_ && layer == Layer::Prompt)) {
        return false;
    }
    if (layer < ResolveBase(now).layer) {
        return false;
    }
    UpdateOneShot(now);
    if (oneshot_.active && layer < oneshot_.layer) {
        return false;
    }
    if (cooldown_ms > 0 && CooldownActive(id, now, cooldown_ms)) {
        return false;
    }
    MarkCooldown(id, now);
    oneshot_.active = true;
    oneshot_.id = id;
    oneshot_.layer = layer;
    oneshot_.started_ms = now;
    oneshot_.estimate_ms = EstimateMs(id);
    oneshot_.keeps_prompt_visible = false;

    FaceCommand cmd;
    cmd.type = CommandType::PlayOneShot;
    cmd.id = id;
    cmd.fallback = fallback;
    cmd.layer = layer;
    PushCommand(cmd);
    return true;
}

bool GestureDirector::RequestTap(float x, float y, uint32_t now) {
    if (pocket_) return false;
    if (Layer::OneShot < ResolveBase(now).layer) return false;
    UpdateOneShot(now);
    if (oneshot_.active && Layer::OneShot < oneshot_.layer) return false;
    oneshot_.active = true;
    oneshot_.id = gid::kToque;
    oneshot_.layer = Layer::OneShot;
    oneshot_.started_ms = now;
    oneshot_.estimate_ms = kTapEstimateMs;
    oneshot_.keeps_prompt_visible = false;

    FaceCommand cmd;
    cmd.type = CommandType::Tap;
    cmd.id = gid::kToque;
    cmd.x = x;
    cmd.y = y;
    cmd.layer = Layer::OneShot;
    PushCommand(cmd);
    return true;
}

// ---------------------------------------------------------------------------
// Queues / misc

void GestureDirector::MarkActivity(uint32_t now) {
    last_activity_ms_ = now;
    system_sleep_ = false;
}

void GestureDirector::PushCommand(const FaceCommand& cmd) {
    if (cmd_count_ == kCommandQueue) {
        cmd_head_ = (cmd_head_ + 1) % kCommandQueue;  // drop the oldest
        cmd_count_--;
    }
    commands_[(cmd_head_ + cmd_count_) % kCommandQueue] = cmd;
    cmd_count_++;
}

bool GestureDirector::PollCommand(FaceCommand* out) {
    if (cmd_count_ == 0) return false;
    if (out != nullptr) *out = commands_[cmd_head_];
    cmd_head_ = (cmd_head_ + 1) % kCommandQueue;
    cmd_count_--;
    return true;
}

void GestureDirector::PushApproval(const char* prompt_id, ApprovalOutcome outcome) {
    if (appr_count_ == kApprovalQueue) {
        appr_head_ = (appr_head_ + 1) % kApprovalQueue;
        appr_count_--;
    }
    ApprovalDecision& d = approvals_[(appr_head_ + appr_count_) % kApprovalQueue];
    CopyStr(d.prompt_id, sizeof(d.prompt_id), prompt_id);
    d.outcome = outcome;
    appr_count_++;
}

bool GestureDirector::PollApproval(ApprovalDecision* out) {
    if (appr_count_ == 0) return false;
    if (out != nullptr) *out = approvals_[appr_head_];
    appr_head_ = (appr_head_ + 1) % kApprovalQueue;
    appr_count_--;
    return true;
}

void GestureDirector::PushAction(BoardAction action) {
    if (act_count_ == kActionQueue) {
        act_head_ = (act_head_ + 1) % kActionQueue;
        act_count_--;
    }
    actions_[(act_head_ + act_count_) % kActionQueue] = action;
    act_count_++;
}

bool GestureDirector::PollAction(BoardAction* out) {
    if (act_count_ == 0) return false;
    if (out != nullptr) *out = actions_[act_head_];
    act_head_ = (act_head_ + 1) % kActionQueue;
    act_count_--;
    return true;
}

int GestureDirector::BrightnessPercent(uint32_t now) const {
    now = ClockConst(now);
    if (!PromptWakeActive()) return Brightness(now, /*ignore_pocket=*/false);
    // A relay prompt woke the dark screen (WakeForPrompt).
    const int lit = Brightness(now, /*ignore_pocket=*/true);
    if (lit > 0) return lit;
    return IsNight() ? cfg_.night_brightness : cfg_.prompt_wake_brightness;
}

int GestureDirector::Brightness(uint32_t now, bool ignore_pocket) const {
    if (!ignore_pocket && pocket_ && Elapsed(now, pocket_since_) >= cfg_.pocket_screen_off_ms) {
        return 0;
    }
    int cap = 100;
    if (IsNight()) {
        cap = cfg_.night_brightness;
    } else if (IsSleeping(now) && ResolveBase(now).layer == Layer::Ambient) {
        cap = cfg_.sleep_brightness;
    } else if (dock_ == DockState::Present &&
               Elapsed(now, last_activity_ms_) >= cfg_.docked_dim_after_ms &&
               ResolveBase(now).layer == Layer::Ambient) {
        // Docked and idle for long: the clock is almost static, keep the
        // AMOLED from burning in (the display also orbits the pixels).
        cap = cfg_.docked_idle_brightness;
    }
    return user_brightness_ < cap ? user_brightness_ : cap;
}

bool GestureDirector::SoundsAllowed() const { return mode_ == Mode::Drama && !IsNight(); }

}  // namespace clawdin
