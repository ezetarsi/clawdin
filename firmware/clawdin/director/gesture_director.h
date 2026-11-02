// GestureDirector: decides what Clawdin's face does.
//
// Pure C++17, no ESP-IDF. Inputs are plain method calls with a millisecond
// clock (uint32_t, wrap-safe). Several tasks stamp their own times, so a call
// may carry a time slightly older than one already seen: every entry point
// clamps `now` to the newest time seen (the clock never runs backwards here).
// Outputs are polled from small queues:
//   - FaceCommand: SetBase / PlayOneShot / Tap for clawdin::FaceEngine,
//     each with a fallback id for gestures the engine may not know yet.
//   - ApprovalDecision: what the device decided for a Claude Code permission
//     prompt (approved, denied, no decision after the timeout, or "needs PC").
//   - BoardAction: things the board must do (toggle the voice chat, the
//     short sound of a relay prompt that woke the screen).
//   - BrightnessPercent(), BannerText(), SoundsAllowed() as state.
//
// Layer priorities (highest first). "System" is an addition for states where
// the device cannot work normally (WiFi setup, OTA, activation, fatal error):
//   System > Prompt > Code > OneShot > Voice > Ambient
// A base gesture comes from the highest layer that wants the screen. A
// one-shot from layer L only plays if L >= the current base layer and L >= the
// layer of the one-shot already playing. Base changes are sent right away (the
// face engine shows them when the running one-shot ends); a base from a higher
// layer than the running one-shot is flagged `interrupt` so the display cuts it.
#pragma once

#include <cstddef>
#include <cstdint>

#include "gesture_ids.h"
#include "motion_classifier.h"

namespace clawdin {

enum class Layer : uint8_t { Ambient = 0, Voice = 1, OneShot = 2, Code = 3, Prompt = 4, System = 5 };

const char* LayerName(Layer layer);

// Mirrors xiaozhi's DeviceState (main/device_state.h) without including it.
enum class VoiceState : uint8_t {
    Unknown,
    Starting,
    WifiConfiguring,
    Idle,
    Connecting,
    Listening,
    Speaking,
    Notifying,
    Upgrading,
    Activating,
    AudioTesting,
    FatalError,
};

enum class Mode : uint8_t { Office, Drama };

enum class ApprovalOutcome : uint8_t {
    Approved,    // ring drag >= 180 degrees clockwise
    Denied,      // swipe down or BOOT held >= 1 s
    NoDecision,  // 30 s without a decision on the device
    NeedsPc,     // approve attempted on a destructive command: do it on the PC
};

const char* ApprovalOutcomeName(ApprovalOutcome outcome);

enum class CommandType : uint8_t { SetBase, PlayOneShot, Tap };

struct FaceCommand {
    CommandType type = CommandType::SetBase;
    const char* id = nullptr;        // static string (gid::k*)
    const char* fallback = nullptr;  // may be null: skip if id is unknown
    float x = 0.0f;                  // Tap only: grid cells 0..24
    float y = 0.0f;
    Layer layer = Layer::Ambient;
    // SetBase only: a more important base arrived while a lower one-shot was
    // playing. FaceEngine::setBase() never cuts a one-shot, so the display
    // cuts it by playing the shortest one-shot ('toque').
    bool interrupt = false;
};

// Which icon 'esperando' shows (FaceEngine::setApprovalTool): 0 shell,
// 1 file edit, 2 web, -1 unknown (the engine rotates the icons).
int ApprovalToolKind(const char* tool);

// "12K"-style text for 'mirada' (digits and K, at most 4 characters).
void FormatTokensShort(uint64_t tokens, char* out, size_t out_size);

// PromptChime: a short sound for a relay prompt that woke a dark screen (only
// by day and with xiaozhi idle; the board checks the state and the volume
// again right before playing it).
enum class BoardAction : uint8_t { ToggleChat, PromptChime };

constexpr size_t kPromptIdMax = 48;
constexpr size_t kPromptToolMax = 72;  // MCP tool names go up to 64
constexpr size_t kPromptHintMax = 512;

struct BuddyPrompt {
    char id[kPromptIdMax] = {};
    char tool[kPromptToolMax] = {};
    char hint[kPromptHintMax] = {};
    // Set by SetPrompt when the text did not fit: the device cannot see the
    // whole command, so the prompt counts as destructive (fail closed).
    bool tool_truncated = false;
    bool hint_truncated = false;
    // The PC's own verdict on the FULL command (the BLE layer should send it):
    // OR-ed with the device's check, never the other way around.
    bool pc_destructive = false;
    // Set by the relay adapter (you are away from the PC): if it arrives with
    // the screen dark (pocket, brightness 0) the director lights it for this
    // prompt and asks for a short sound (BoardAction::PromptChime).
    bool wake_screen = false;
};

// Claude Code status as reported by the PC (heartbeat).
struct BuddyHeartbeat {
    int total = 0;    // sessions
    int running = 0;  // sessions generating
    int waiting = 0;  // sessions blocked on a permission prompt
    bool has_prompt = false;
    BuddyPrompt prompt;

    // hint: the command as the user would see it. pc_destructive: the PC
    // flagged the full command as destructive.
    void SetPrompt(const char* id, const char* tool, const char* hint, bool pc_destructive = false);
};

// True when a prompt must be approved on the PC: PromptIsDestructive, or the
// banner would not show it whole (PromptFitsBanner in prompt_banner.h, the
// same rule for BLE and the relay).
bool PromptNeedsPc(const BuddyPrompt& prompt);

// The part of PromptNeedsPc that is about the command itself, not about the
// banner: the PC said so, the text was truncated, or the tool, the hint or
// both together look destructive. The BLE layer remembers these ids apart
// from the ones that only did not fit (buddy_protocol.cc).
bool PromptIsDestructive(const BuddyPrompt& prompt);

struct ApprovalDecision {
    char prompt_id[kPromptIdMax] = {};
    ApprovalOutcome outcome = ApprovalOutcome::NoDecision;
};

// What must survive a reboot (the display stores it in NVS).
struct DirectorProgress {
    uint64_t lifetime_output_tokens = 0;
    uint64_t last_reported_total = 0;
    bool has_last_reported = false;
    int celebrations_today = 0;
    int celebration_day_key = -1;  // also the day of tokens_today
    uint64_t tokens_today = 0;
    bool born = false;  // 'nacimiento' already played once
};

struct DirectorConfig {
    // Approval
    uint32_t prompt_guard_ms = 600;        // touches that began before arrival+guard are ignored
    uint32_t approval_timeout_ms = 30000;  // then NoDecision
    float center_x = 12.0f;
    float center_y = 12.0f;
    float ring_min_radius = 9.0f;          // cells; the drag must stay outside
    float approve_degrees = 180.0f;        // clockwise
    float max_step_degrees = 100.0f;       // larger jumps are touch glitches
    float swipe_min_dy = 4.0f;             // cells
    uint32_t swipe_max_ms = 1000;
    float swipe_max_straightness = 1.10f;  // path length / displacement
    uint32_t boot_long_ms = 1000;
    uint32_t needs_pc_cooldown_ms = 2000;
    // A relay prompt (BuddyPrompt::wake_screen) over a dark screen (pocket,
    // brightness 0) lights it while the prompt is open and while its
    // 'aprobado' / 'denegado' / 'en_la_compu' plays; then it goes dark again.
    // With the user's brightness at 0 it uses this one (night_brightness at
    // night). The sound: by day, with xiaozhi idle, at most once this often.
    int prompt_wake_brightness = 40;
    uint32_t prompt_chime_cooldown_ms = 5000;

    // Touch
    uint32_t tap_max_ms = 300;
    float tap_max_move = 1.0f;
    uint32_t double_tap_ms = 350;
    uint32_t stroke_min_ms = 1200;
    float stroke_min_path = 6.0f;
    uint32_t stroke_linger_ms = 800;

    // Dock / battery
    uint32_t vbus_present_stable_ms = 500;
    uint32_t vbus_absent_stable_ms = 1000;
    int low_battery_percent = 15;

    // Ambient
    uint32_t idle_to_clock_ms = 60000;       // docked, daytime
    // Docked and idle for this long (daytime): brightness capped at
    // docked_idle_brightness so the static clock does not burn the AMOLED.
    uint32_t docked_dim_after_ms = 10 * 60000;
    int docked_idle_brightness = 30;
    uint32_t sleep_after_ms = 5 * 60000;     // undocked, daytime
    uint32_t night_sleep_after_ms = 60000;
    int night_start_hour = 23;
    int night_end_hour = 8;
    int night_brightness = 10;
    int sleep_brightness = 20;
    uint32_t pocket_screen_off_ms = 1300;    // 'siesta' turns the screen off here

    // Voice
    uint32_t emotion_hold_office_ms = 2500;  // drama: the whole spoken turn
    uint32_t no_entendi_min_listen_ms = 2000;

    // Claude Code
    uint32_t heartbeat_stale_ms = 45000;
    uint64_t level_tokens_step = 50000;      // level n needs step*n cumulative output tokens
    int max_full_celebrations_per_day = 2;
    uint32_t tarea_lista_cooldown_office_ms = 20000;
    uint32_t tarea_lista_cooldown_drama_ms = 5000;

    // Pomodoro
    uint32_t pomodoro_ms = 25 * 60000;
    // The end of a pomodoro is announced with 'tarea_lista' (not a
    // celebration: also at night). If it cannot play (prompt open, pocket)
    // it waits up to this long.
    uint32_t pomodoro_done_wait_ms = 10 * 60000;

    // One-shot length when the face engine never reports its status.
    uint32_t default_oneshot_ms = 1500;
};

class GestureDirector {
public:
    explicit GestureDirector(const DirectorConfig& config = DirectorConfig());

    // ---- Configuration / persistence --------------------------------------
    void SetMode(Mode mode, uint32_t now);
    Mode mode() const { return mode_; }
    // Night hours, local time (0-23; start == end: no night). A Studio setting:
    // the board keeps it in NVS and applies it at boot.
    void SetNightHours(int start_hour, int end_hour);
    int night_start_hour() const { return cfg_.night_start_hour; }
    int night_end_hour() const { return cfg_.night_end_hour; }
    void SetUserBrightness(int percent);
    // Something else is drawn where the prompt's banner goes (the display:
    // the BLE pairing passkey). While covered the prompt is not visible, so
    // neither a touch nor BOOT decides it; the guard restarts when it shows.
    void SetBannerCovered(bool covered) { banner_covered_ = covered; }
    void RestoreProgress(const DirectorProgress& progress);
    const DirectorProgress& progress() const { return progress_; }
    bool progress_dirty() const { return progress_dirty_; }
    void ClearProgressDirty() { progress_dirty_ = false; }

    // ---- xiaozhi ----------------------------------------------------------
    void OnVoiceState(VoiceState state, uint32_t now);
    void OnEmotion(const char* emotion, uint32_t now);
    void OnChatMessage(const char* role, const char* content, uint32_t now);
    void OnSystemSleep(bool sleeping, uint32_t now);  // Display::SetPowerSaveMode
    void OnVolumeChanged(uint32_t now);

    // ---- Touch (grid cells 0..24, center 12,12) ---------------------------
    void OnTouchDown(float x, float y, uint32_t now);
    void OnTouchMove(float x, float y, uint32_t now);
    void OnTouchUp(float x, float y, uint32_t now);

    // ---- BOOT button ------------------------------------------------------
    void OnBootDown(uint32_t now);
    void OnBootUp(uint32_t now);

    // ---- Power / sensors --------------------------------------------------
    void OnVbus(bool present, uint32_t now);  // raw samples, debounced here
    void OnBattery(int percent, bool charging, uint32_t now);
    void OnImu(ImuEvent event, uint32_t now);
    // day_key: any number that changes once per local day (e.g. y*1000+yday);
    // pass day_key < 0 while the clock is not synchronized.
    void SetLocalTime(int day_key, int hour, int minute, int second);

    // ---- Claude Code buddy ------------------------------------------------
    void OnBuddyHeartbeat(const BuddyHeartbeat& heartbeat, uint32_t now);
    void OnBuddyTurnCompleted(uint32_t now);
    void OnBuddyTokens(uint64_t output_tokens_total, uint32_t now);
    void OnCommandFailed(uint32_t now);
    void OnBuddyDisconnected(uint32_t now);

    // ---- Pomodoro ---------------------------------------------------------
    void StartPomodoro(uint32_t now, uint32_t duration_ms = 0);  // 0 = config default
    void StopPomodoro(uint32_t now);
    bool pomodoro_active() const { return pomodoro_active_; }
    uint32_t PomodoroRemainingMs(uint32_t now) const;
    uint32_t pomodoro_duration_ms() const { return pomodoro_ms_; }

    // ---- First boot -------------------------------------------------------
    // Plays 'nacimiento' once in the device's life (uses progress().born).
    void OnBoot(uint32_t now);

    // ---- Face feedback ----------------------------------------------------
    // Call once per frame with FaceEngine::isOneShotPlaying(). When it is
    // never called, one-shot lengths are estimated from the mockup.
    void OnFaceStatus(bool one_shot_playing, uint32_t now);

    // ---- Clock --------------------------------------------------------------
    void Tick(uint32_t now);

    // ---- Outputs ----------------------------------------------------------
    bool PollCommand(FaceCommand* out);
    bool PollApproval(ApprovalDecision* out);
    bool PollAction(BoardAction* out);

    int BrightnessPercent(uint32_t now) const;  // min(user brightness, caps)
    bool ScreenOff(uint32_t now) const { return BrightnessPercent(now) == 0; }
    const char* BannerText() const { return banner_; }  // "" when none
    bool SoundsAllowed() const;

    // ---- Introspection (tests, logs) --------------------------------------
    const char* base_id() const { return emitted_base_id_ ? emitted_base_id_ : ""; }
    Layer base_layer() const { return emitted_base_layer_; }
    bool prompt_open() const { return prompt_.open; }
    // The prompt is on screen: 'esperando' without a one-shot over it (other
    // than this prompt's own 'en_la_compu'), screen lit, no system state.
    // Touches and BOOT presses only count if they began prompt_guard_ms after
    // this became true.
    bool prompt_visible() const { return prompt_.open && prompt_.visible; }
    bool prompt_destructive() const { return prompt_.open && prompt_.destructive; }
    const BuddyPrompt* open_prompt() const { return prompt_.open ? &prompt_.prompt : nullptr; }
    int sessions_running(uint32_t now) const { return HeartbeatFresh(now) ? heartbeat_.running : 0; }
    bool docked() const { return dock_ == DockState::Present; }
    bool pocket() const { return pocket_; }
    // A relay prompt lit the dark screen and it is still lit for it.
    bool prompt_wake() const { return PromptWakeActive(); }
    bool IsNight() const;
    bool IsSleeping(uint32_t now) const;
    int level() const;
    bool one_shot_active() const { return oneshot_.active; }
    const char* one_shot_id() const { return oneshot_.active ? oneshot_.id : ""; }

private:
    struct BaseChoice {
        const char* id;
        const char* fallback;
        Layer layer;
    };

    struct TouchSession {
        bool active = false;
        uint32_t start_ms = 0;
        float x0 = 0, y0 = 0;
        float x = 0, y = 0;
        float path = 0;
        float ring_acc_deg = 0;
        bool prev_on_ring = false;
        float prev_angle_deg = 0;
        bool decided = false;
        bool stroke = false;
        bool began_face_down = false;  // pocket_: it never approves (OnTouchMove)
    };

    struct PromptState {
        bool open = false;
        BuddyPrompt prompt;
        uint32_t arrived_ms = 0;
        bool destructive = false;
        bool needs_pc_shown = false;
        uint32_t last_needs_pc_ms = 0;
        bool visible = false;
        uint32_t visible_since_ms = 0;
    };

    struct OneShotState {
        bool active = false;
        const char* id = nullptr;
        Layer layer = Layer::Ambient;
        uint32_t started_ms = 0;
        uint32_t estimate_ms = 0;
        bool keeps_prompt_visible = false;  // 'en_la_compu' of the open prompt
    };

    enum class DockState : uint8_t { Unknown, Present, Absent };

    static constexpr int kCommandQueue = 16;
    static constexpr int kApprovalQueue = 4;
    static constexpr int kActionQueue = 4;
    static constexpr int kClosedIds = 6;
    static constexpr int kCooldowns = 24;

    // helpers
    uint32_t Clock(uint32_t now);             // clamps and records `now`
    uint32_t ClockConst(uint32_t now) const;  // clamps only (const queries)
    void UpdatePromptVisibility(uint32_t now);
    void MarkActivity(uint32_t now);
    BaseChoice ResolveBase(uint32_t now) const;
    BaseChoice VoiceBase(uint32_t now) const;
    BaseChoice AmbientBase(uint32_t now) const;
    bool SystemActive() const;
    bool BannerCovered() const;
    bool CodeRunning(uint32_t now) const;
    bool HeartbeatFresh(uint32_t now) const;
    void RefreshBase(uint32_t now);
    bool RequestOneShot(const char* id, const char* fallback, Layer layer, uint32_t now,
                        uint32_t cooldown_ms, bool celebration);
    bool RequestTap(float x, float y, uint32_t now);
    void UpdateOneShot(uint32_t now);
    uint32_t EstimateMs(const char* id) const;
    bool CooldownActive(const char* id, uint32_t now, uint32_t cooldown_ms) const;
    void MarkCooldown(const char* id, uint32_t now);
    void PushCommand(const FaceCommand& cmd);
    void PushApproval(const char* prompt_id, ApprovalOutcome outcome);
    void PushAction(BoardAction action);

    void OpenPrompt(const BuddyPrompt& prompt, uint32_t now);
    // remember=false: the link went away (BLE cut or silence), not an answer;
    // if the PC sends the same prompt again after reconnecting, it reopens.
    void ClosePrompt(bool remember = true);
    bool IdRecentlyClosed(const char* id) const;
    void RememberClosed(const char* id);
    bool TouchEligibleForPrompt(const TouchSession& session) const;
    bool PressEligibleForPrompt(uint32_t press_start_ms) const;
    void Approve(uint32_t now);
    void Deny(uint32_t now);
    void UpdateBanner();

    void CheckLevelUp(uint32_t now);
    void CelebrateLevelUp(uint32_t now);
    void RollDay();

    void ExitPocket(uint32_t now, bool greet);
    int Brightness(uint32_t now, bool ignore_pocket) const;
    bool PromptWakeActive() const;
    void WakeForPrompt(const BuddyPrompt& prompt, uint32_t now);

    DirectorConfig cfg_;
    Mode mode_ = Mode::Office;
    int user_brightness_ = 75;

    // newest time seen (see Clock)
    bool has_clock_ = false;
    uint32_t last_now_ = 0;

    // xiaozhi
    VoiceState voice_ = VoiceState::Unknown;
    uint32_t voice_since_ = 0;
    bool user_text_this_turn_ = false;
    const char* emotion_base_ = nullptr;  // conversation emotion as a base
    bool emotion_shown_ = false;
    uint32_t emotion_shown_since_ = 0;
    const char* pending_emotion_oneshot_ = nullptr;
    const char* system_emotion_base_ = nullptr;  // e.g. 'actualizando' while assets download
    bool system_sleep_ = false;
    uint32_t last_boot_short_ms_ = 0;
    bool had_boot_short_ = false;

    // activity
    uint32_t last_activity_ms_ = 0;

    // touch
    TouchSession touch_;
    bool has_last_tap_ = false;
    uint32_t last_tap_ms_ = 0;
    bool stroke_lingering_ = false;
    uint32_t stroke_end_ms_ = 0;

    // boot button
    bool boot_down_ = false;
    uint32_t boot_down_ms_ = 0;
    bool boot_long_fired_ = false;

    // dock / battery
    DockState dock_ = DockState::Unknown;
    bool vbus_raw_ = false;
    bool vbus_raw_known_ = false;
    uint32_t vbus_raw_since_ = 0;
    int battery_percent_ = -1;
    bool charging_ = false;

    bool banner_covered_ = false;  // SetBannerCovered

    // pocket
    bool pocket_ = false;
    uint32_t pocket_since_ = 0;

    // relay prompt over a dark screen (see prompt_wake_brightness)
    bool prompt_wake_ = false;
    bool has_chime_ = false;
    uint32_t last_chime_ms_ = 0;

    // time
    bool has_time_ = false;
    int day_key_ = -1;
    int hour_ = 12;
    int minute_ = 0;

    // buddy
    BuddyHeartbeat heartbeat_;
    bool has_heartbeat_ = false;
    uint32_t heartbeat_ms_ = 0;
    PromptState prompt_;
    char closed_ids_[kClosedIds][kPromptIdMax] = {};
    int closed_next_ = 0;
    bool pending_levelup_ = false;
    int celebrated_level_ = 0;

    // pomodoro
    bool pomodoro_active_ = false;
    uint32_t pomodoro_start_ms_ = 0;
    uint32_t pomodoro_ms_ = 0;
    bool pomodoro_done_pending_ = false;
    uint32_t pomodoro_done_ms_ = 0;

    // progress
    DirectorProgress progress_;
    bool progress_dirty_ = false;

    // face
    OneShotState oneshot_;
    bool face_feedback_ = false;
    const char* emitted_base_id_ = nullptr;
    Layer emitted_base_layer_ = Layer::Ambient;
    // A new prompt opened while a previous prompt's 'aprobado'/'denegado' was
    // playing: the next base command cuts it even if the id is the same.
    bool interrupt_next_base_ = false;

    struct Cooldown {
        const char* id = nullptr;
        uint32_t last_ms = 0;
    };
    Cooldown cooldowns_[kCooldowns];

    // queues
    FaceCommand commands_[kCommandQueue];
    int cmd_head_ = 0, cmd_count_ = 0;
    ApprovalDecision approvals_[kApprovalQueue];
    int appr_head_ = 0, appr_count_ = 0;
    BoardAction actions_[kActionQueue] = {};
    int act_head_ = 0, act_count_ = 0;

    char banner_[kPromptToolMax + kPromptHintMax + 32] = {};
};

}  // namespace clawdin
