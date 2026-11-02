#include "clawdin_face_display.h"

#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_random.h>
#include <esp_timer.h>

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "application.h"
#include "audio_codec.h"
#include "board.h"
#include "pairing_overlay.h"
#include "pixel_font.h"
#include "settings.h"
#include "voice_commands.h"

#define TAG "ClawdinFace"

namespace clawdin {

namespace {

constexpr int kLcdOpcodeWriteCmd = 0x02;  // CO5300 QSPI opcode for register writes
constexpr int kLcdCmdBrightness = 0x51;
constexpr uint32_t kPowerPollMs = 250;  // VBUS debounce is 500 ms / 1 s
constexpr uint32_t kClockPollMs = 1000;
constexpr uint32_t kVolumePollMs = 500;
constexpr uint32_t kSaveEveryMs = 5 * 60 * 1000;
constexpr const char* kNvsNamespace = "clawdin";
constexpr int kPairingMinBrightness = 60;  // the passkey must be readable (pocket, night)
// La viborita.
constexpr uint32_t kGameReadyTimeoutMs = 60 * 1000;  // nobody swiped: back to the face
constexpr uint32_t kGameOverTimeoutMs = 30 * 1000;   // lost and nobody tapped for another
constexpr uint32_t kGameRestartGuardMs = 600;        // the tap that killed it is not "another"
constexpr uint32_t kGameWakeGraceMs = 1500;          // the voice session that started it
constexpr int kGameMinBrightness = 20;               // playable at night or at brightness 0

VoiceState MapState(DeviceState state) {
    switch (state) {
        case kDeviceStateStarting: return VoiceState::Starting;
        case kDeviceStateWifiConfiguring: return VoiceState::WifiConfiguring;
        case kDeviceStateIdle: return VoiceState::Idle;
        case kDeviceStateConnecting: return VoiceState::Connecting;
        case kDeviceStateListening: return VoiceState::Listening;
        case kDeviceStateSpeaking: return VoiceState::Speaking;
        case kDeviceStateNotifying: return VoiceState::Notifying;
        case kDeviceStateUpgrading: return VoiceState::Upgrading;
        case kDeviceStateActivating: return VoiceState::Activating;
        case kDeviceStateAudioTesting: return VoiceState::AudioTesting;
        case kDeviceStateFatalError: return VoiceState::FatalError;
        default: return VoiceState::Unknown;
    }
}

bool IsSystemTextState(VoiceState s) {
    return s == VoiceState::WifiConfiguring || s == VoiceState::Activating ||
           s == VoiceState::Upgrading || s == VoiceState::FatalError;
}

struct OrbitFill {
    FrameCompositor* comp;
    int dx;
    int dy;
    int width;
    int height;
};

void FaceFill(void* user, int x, int y, int w, int h, Rgb color, uint8_t alpha) {
    auto* target = static_cast<OrbitFill*>(user);
    // Full-screen rects (background, dimming veil) stay put; the rest follows
    // the pixel orbit.
    const bool full_screen = x <= 0 && y <= 0 && x + w >= target->width && y + h >= target->height;
    if (!full_screen) {
        x += target->dx;
        y += target->dy;
    }
    target->comp->AddRect(x, y, w, h, color.r, color.g, color.b, alpha);
}

void GameRect(void* user, int x, int y, int w, int h, uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
    static_cast<FrameCompositor*>(user)->AddRect(x, y, w, h, r, g, b, a);
}

void GameText(void* user, int x, int y, int scale, uint8_t r, uint8_t g, uint8_t b, const char* ascii) {
    static_cast<FrameCompositor*>(user)->AddText(x, y, scale, r, g, b, ascii);
}

bool EqualsIgnoreCase(const char* a, const char* b) {
    for (; *a != '\0' && *b != '\0'; a++, b++) {
        const char ca = (*a >= 'A' && *a <= 'Z') ? static_cast<char>(*a - 'A' + 'a') : *a;
        const char cb = (*b >= 'A' && *b <= 'Z') ? static_cast<char>(*b - 'A' + 'a') : *b;
        if (ca != cb) return false;
    }
    return *a == *b;
}

uint64_t ParseU64(const std::string& s) {
    return s.empty() ? 0 : static_cast<uint64_t>(std::strtoull(s.c_str(), nullptr, 10));
}

// "45% 120KB/s" -> 45; -1 when there is no percentage.
int ParsePercent(const char* text) {
    if (text == nullptr) return -1;
    const char* pct = std::strchr(text, '%');
    if (pct == nullptr || pct == text) return -1;
    const char* p = pct;
    while (p > text && p[-1] >= '0' && p[-1] <= '9') p--;
    if (p == pct) return -1;
    int v = std::atoi(p);
    return v < 0 ? 0 : (v > 100 ? 100 : v);
}

}  // namespace

ClawdinFaceDisplay::ClawdinFaceDisplay(esp_lcd_panel_io_handle_t panel_io,
                                       esp_lcd_panel_handle_t panel,
                                       const ClawdinDisplayConfig& config)
    : cfg_(config),
      panel_io_(panel_io),
      panel_(panel),
      face_(config.width),
      bridge_(&face_),
      compositor_(config.width, config.height, config.band_rows) {
    width_ = cfg_.width;
    height_ = cfg_.height;
    mutex_ = xSemaphoreCreateRecursiveMutex();

#if HAVE_LVGL
    // There is no LVGL screen, but xiaozhi's asset loader may still create
    // LVGL fonts and images (LvglCBinFont uses lv_malloc).
    if (!lv_is_initialized()) {
        lv_init();
    }
#endif

    face_.setStyle(cfg_.style);
    face_.setSeed(esp_random());

    // Two band buffers in internal DMA-capable RAM. Fall back to thinner bands
    // when internal RAM is tight.
    for (int rows = cfg_.band_rows; rows >= 4; rows /= 2) {
        const size_t bytes = static_cast<size_t>(cfg_.width) * rows * sizeof(uint16_t);
        band_buf_[0] = static_cast<uint16_t*>(heap_caps_malloc(bytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
        band_buf_[1] = static_cast<uint16_t*>(heap_caps_malloc(bytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
        if (band_buf_[0] != nullptr && band_buf_[1] != nullptr) {
            if (rows != cfg_.band_rows) {
                ESP_LOGW(TAG, "Using %d-row bands (not enough internal DMA RAM for %d)", rows,
                         cfg_.band_rows);
                cfg_.band_rows = rows;
                compositor_ = FrameCompositor(cfg_.width, cfg_.height, rows);
            }
            ESP_LOGI(TAG, "Band buffers: 2 x %u bytes (internal DMA)", static_cast<unsigned>(bytes));
            break;
        }
        heap_caps_free(band_buf_[0]);
        heap_caps_free(band_buf_[1]);
        band_buf_[0] = band_buf_[1] = nullptr;
    }
    if (band_buf_[0] == nullptr) {
        ESP_LOGE(TAG, "No DMA memory for the face: the screen will stay black");
    }

    // Start dark and clean: the panel RAM holds garbage after reset.
    SendBrightness(0);
    panel_brightness_ = 0;
    ClearPanel();
}

ClawdinFaceDisplay::~ClawdinFaceDisplay() {
    if (task_ != nullptr) {
        vTaskDelete(task_);
        task_ = nullptr;
    }
    heap_caps_free(band_buf_[0]);
    heap_caps_free(band_buf_[1]);
    if (mutex_ != nullptr) {
        vSemaphoreDelete(mutex_);
    }
}

bool ClawdinFaceDisplay::Lock(int timeout_ms) {
    if (mutex_ == nullptr) return false;
    const TickType_t ticks = timeout_ms == 0 ? portMAX_DELAY : pdMS_TO_TICKS(timeout_ms);
    return xSemaphoreTakeRecursive(mutex_, ticks) == pdTRUE;
}

void ClawdinFaceDisplay::Unlock() {
    if (mutex_ != nullptr) {
        xSemaphoreGiveRecursive(mutex_);
    }
}

uint32_t ClawdinFaceDisplay::NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

// ---------------------------------------------------------------------------
// xiaozhi Display interface

void ClawdinFaceDisplay::SetupUI() {
    if (setup_ui_called_) {
        ESP_LOGW(TAG, "SetupUI() called twice");
        return;
    }
    Display::SetupUI();
    {
        DisplayLockGuard lock(this);
        LoadProgress();
        director_.OnBoot(NowMs());
    }
    const BaseType_t ok = xTaskCreatePinnedToCore(RenderTaskEntry, "clawdin_face", cfg_.task_stack,
                                                  this, cfg_.task_priority, &task_, cfg_.task_core);
    if (ok != pdPASS) {
        ESP_LOGE(TAG, "Could not start the face task");
        task_ = nullptr;
    }
}

void ClawdinFaceDisplay::SetStatus(const char* status) {
    DisplayLockGuard lock(this);
    status_text_ = status != nullptr ? status : "";
}

void ClawdinFaceDisplay::ShowNotification(const char* notification, int duration_ms) {
    DisplayLockGuard lock(this);
    notification_text_ = notification != nullptr ? notification : "";
    notification_until_ = NowMs() + static_cast<uint32_t>(duration_ms > 0 ? duration_ms : 0);
}

void ClawdinFaceDisplay::ShowNotification(const std::string& notification, int duration_ms) {
    ShowNotification(notification.c_str(), duration_ms);
}

void ClawdinFaceDisplay::SetEmotion(const char* emotion) {
    DisplayLockGuard lock(this);
    director_.OnEmotion(emotion, NowMs());
}

void ClawdinFaceDisplay::SetChatMessage(const char* role, const char* content) {
    DisplayLockGuard lock(this);
    if (role != nullptr && std::strcmp(role, "system") == 0) {
        system_text_ = content != nullptr ? content : "";
        const int pct = ParsePercent(content);
        if (pct >= 0) {
            update_percent_ = pct;  // OTA: "45% 120KB/s"
        }
        return;
    }
    // Subtitles are not shown on the face; they only feed the director.
    director_.OnChatMessage(role, content, NowMs());
}

void ClawdinFaceDisplay::ClearChatMessages() {
    DisplayLockGuard lock(this);
    system_text_.clear();
}

void ClawdinFaceDisplay::SetTheme(Theme* theme) {
    (void)theme;  // Clawdin has a single look: floating eyes on black.
}

void ClawdinFaceDisplay::UpdateStatusBar(bool update_all) {
    (void)update_all;  // battery and clock are polled by the render task
}

void ClawdinFaceDisplay::SetPowerSaveMode(bool on) {
    DisplayLockGuard lock(this);
    director_.OnSystemSleep(on, NowMs());
}

// ---------------------------------------------------------------------------
// Board hooks

void ClawdinFaceDisplay::SetAccelReader(AccelReader reader, const MotionConfig& motion) {
    DisplayLockGuard lock(this);
    accel_reader_ = std::move(reader);
    motion_ = MotionClassifier(motion);
    has_accel_ = static_cast<bool>(accel_reader_);
}

void ClawdinFaceDisplay::OnBootButtonDown() { PushBootEdge(true); }

void ClawdinFaceDisplay::OnBootButtonUp() { PushBootEdge(false); }

// Runs on the esp_timer task. Never blocks: while the face task renders it
// holds the display lock, and every other esp_timer callback (the Backlight
// fade, xiaozhi's clock) would wait behind this one.
void ClawdinFaceDisplay::PushBootEdge(bool down) {
    const uint32_t head = boot_head_.load(std::memory_order_relaxed);
    const uint32_t tail = boot_tail_.load(std::memory_order_acquire);
    if (head - tail >= kBootRing) {
        ESP_LOGW(TAG, "BOOT edge dropped (queue full)");
        return;
    }
    boot_ring_[head % kBootRing] = BootEdge{NowMs(), down};
    boot_head_.store(head + 1, std::memory_order_release);
}

void ClawdinFaceDisplay::DrainBootEdges() {
    uint32_t tail = boot_tail_.load(std::memory_order_relaxed);
    const uint32_t head = boot_head_.load(std::memory_order_acquire);
    while (tail != head) {
        const BootEdge edge = boot_ring_[tail % kBootRing];
        if (edge.down) {
            if (game_active_) {
                // BOOT ends the game; its release must not reach the director
                // (a press it never saw).
                EndGame(edge.ms, "BOOT");
                boot_swallow_up_ = true;
            } else {
                director_.OnBootDown(edge.ms);
            }
        } else if (boot_swallow_up_) {
            boot_swallow_up_ = false;
        } else {
            director_.OnBootUp(edge.ms);
        }
        tail++;
    }
    boot_tail_.store(tail, std::memory_order_release);
}

void ClawdinFaceDisplay::SetApprovalCallback(ApprovalCallback cb) {
    DisplayLockGuard lock(this);
    approval_cb_ = std::move(cb);
}

void ClawdinFaceDisplay::OnBuddyHeartbeat(const BuddyHeartbeat& heartbeat) {
    DisplayLockGuard lock(this);
    director_.OnBuddyHeartbeat(heartbeat, NowMs());
}

void ClawdinFaceDisplay::OnBuddyTurnCompleted() {
    DisplayLockGuard lock(this);
    director_.OnBuddyTurnCompleted(NowMs());
}

void ClawdinFaceDisplay::OnBuddyTokens(uint64_t output_tokens_total) {
    DisplayLockGuard lock(this);
    director_.OnBuddyTokens(output_tokens_total, NowMs());
}

void ClawdinFaceDisplay::OnBuddyCommandFailed() {
    DisplayLockGuard lock(this);
    director_.OnCommandFailed(NowMs());
}

void ClawdinFaceDisplay::OnBuddyDisconnected() {
    DisplayLockGuard lock(this);
    director_.OnBuddyDisconnected(NowMs());
}

int ClawdinFaceDisplay::BuddyLevel() {
    DisplayLockGuard lock(this);
    return director_.level();
}

void ClawdinFaceDisplay::StartPomodoro(int minutes) {
    DisplayLockGuard lock(this);
    const uint32_t ms = minutes > 0 ? static_cast<uint32_t>(minutes) * 60000u : 0u;
    director_.StartPomodoro(NowMs(), ms);
}

void ClawdinFaceDisplay::StopPomodoro() {
    DisplayLockGuard lock(this);
    director_.StopPomodoro(NowMs());
}

void ClawdinFaceDisplay::SetDramaMode(bool drama) {
    {
        DisplayLockGuard lock(this);
        director_.SetMode(drama ? Mode::Drama : Mode::Office, NowMs());
    }
    Settings settings(kNvsNamespace, true);
    settings.SetInt("mode", drama ? 1 : 0);
}

bool ClawdinFaceDisplay::drama_mode() {
    DisplayLockGuard lock(this);
    return director_.mode() == Mode::Drama;
}

void ClawdinFaceDisplay::SetNightHours(int start_hour, int end_hour) {
    DisplayLockGuard lock(this);
    director_.SetNightHours(start_hour, end_hour);
}

bool ClawdinFaceDisplay::SoundsAllowed() {
    DisplayLockGuard lock(this);
    return director_.SoundsAllowed();
}

// ---------------------------------------------------------------------------
// Games

bool ClawdinFaceDisplay::StartGame(const char* name) {
    const char* n = name != nullptr ? name : "";
    if (!(n[0] == '\0' || EqualsIgnoreCase(n, "snake") || EqualsIgnoreCase(n, "viborita"))) {
        ESP_LOGW(TAG, "Unknown game '%s'", n);
        return false;
    }
    DisplayLockGuard lock(this);
    const uint32_t now = NowMs();
    snake_.Reset(esp_random());  // keeps the record
    game_active_ = true;
    game_started_ms_ = now;
    game_input_ms_ = now;
    ESP_LOGI(TAG, "Viborita: start (record %d)", snake_.best());
    return true;
}

void ClawdinFaceDisplay::StopGame() {
    DisplayLockGuard lock(this);
    if (game_active_) EndGame(NowMs(), "MCP");
}

bool ClawdinFaceDisplay::game_active() {
    DisplayLockGuard lock(this);
    return game_active_;
}

void ClawdinFaceDisplay::EndGame(uint32_t now, const char* why) {
    if (!game_active_) return;
    game_active_ = false;
    ESP_LOGI(TAG, "Viborita: end (%s) after %u s, %d apples, record %d", why,
             static_cast<unsigned>((now - game_started_ms_) / 1000), snake_.score(), snake_.best());
}

void ClawdinFaceDisplay::TickGame(uint32_t now, VoiceState voice, bool voice_changed) {
    const int voice_dir = voice_dir_.exchange(-1);
    if (!game_active_) return;
    if (voice_dir >= 0) HandleGameVoice(static_cast<SnakeDir>(voice_dir), now);
    // Anything more important than a game takes the screen back.
    if (director_.open_prompt() != nullptr) {
        EndGame(now, "permission prompt");
        return;
    }
    if (IsSystemTextState(voice)) {
        EndGame(now, "system");
        return;
    }
    // "Hola Clawdin" (or BOOT through xiaozhi) opens a new conversation: the
    // face is back to listen. The session that asked for the game is closing
    // when the game starts, hence the grace period.
    if (voice_changed && voice == VoiceState::Connecting && now - game_started_ms_ > kGameWakeGraceMs) {
        EndGame(now, "wake word");
        return;
    }
    const uint32_t events = snake_.Tick(now);
    if ((events & (kSnakeDied | kSnakeWon)) != 0) {
        ESP_LOGI(TAG, "Viborita: %s with %d apples (record %d)", (events & kSnakeWon) ? "won" : "lost",
                 snake_.score(), snake_.best());
    }
    if (snake_.phase() == SnakePhase::Ready && now - game_input_ms_ > kGameReadyTimeoutMs) {
        EndGame(now, "nobody played");
    } else if (snake_.phase() == SnakePhase::Over && now - snake_.over_since_ms() > kGameOverTimeoutMs &&
               now - game_input_ms_ > kGameOverTimeoutMs) {
        EndGame(now, "game over");
    }
}

void ClawdinFaceDisplay::HandleGameTouch(SwipeTracker::Gesture gesture, uint32_t now) {
    if (!game_active_ || gesture.kind == SwipeTracker::Kind::None) return;
    game_input_ms_ = now;
    if (gesture.kind == SwipeTracker::Kind::Swipe) {
        snake_.Steer(gesture.dir, now);
    } else if (snake_.phase() == SnakePhase::Over && now - snake_.over_since_ms() >= kGameRestartGuardMs) {
        snake_.Reset(esp_random());  // a tap after losing: another round
    }
}

void ClawdinFaceDisplay::OnVoiceCommand(const std::string& action) {
    SnakeDir dir;
    if (!ParseSnakeDirection(action, &dir)) {
        ESP_LOGW(TAG, "Unknown voice command '%s'", action.c_str());
        return;
    }
    ESP_LOGI(TAG, "Voice command: %s", action.c_str());
    voice_dir_.store(static_cast<int>(dir));
}

void ClawdinFaceDisplay::HandleGameVoice(SnakeDir dir, uint32_t now) {
    game_input_ms_ = now;
    if (snake_.phase() == SnakePhase::Over) {
        if (now - snake_.over_since_ms() < kGameRestartGuardMs) return;
        snake_.Reset(esp_random());  // a direction after losing: another round, already moving
    }
    snake_.set_voice(true);
    snake_.Steer(dir, now);
}

// ---------------------------------------------------------------------------
// Persistence

void ClawdinFaceDisplay::LoadProgress() {
    Settings settings(kNvsNamespace, false);
    DirectorProgress p;
    p.lifetime_output_tokens = ParseU64(settings.GetString("tok_life", "0"));
    p.last_reported_total = ParseU64(settings.GetString("tok_last", "0"));
    p.has_last_reported = settings.GetBool("tok_has_last", false);
    p.tokens_today = ParseU64(settings.GetString("tok_today", "0"));
    p.celebrations_today = settings.GetInt("celeb_n", 0);
    p.celebration_day_key = settings.GetInt("celeb_day", -1);
    p.born = settings.GetBool("born", false);
    director_.RestoreProgress(p);
    director_.SetMode(settings.GetInt("mode", 0) == 1 ? Mode::Drama : Mode::Office, NowMs());
    snake_saved_best_ = settings.GetInt("snake_best", 0);
    snake_.set_best(snake_saved_best_);
    saved_level_ = director_.level();
    saved_born_ = p.born;
    saved_celebrations_ = p.celebrations_today;
    ESP_LOGI(TAG, "Progress: level %d, %llu output tokens, born=%d", saved_level_,
             static_cast<unsigned long long>(p.lifetime_output_tokens), p.born ? 1 : 0);
}

void ClawdinFaceDisplay::SaveProgressIfNeeded(uint32_t now) {
    DirectorProgress p;
    int level = 0;
    {
        DisplayLockGuard lock(this);
        if (!director_.progress_dirty()) return;
        level = director_.level();
        const DirectorProgress& cur = director_.progress();
        // Tokens change all the time: write them every few minutes, but write
        // right away what must survive a reboot (level, daily cap, first boot).
        const bool urgent = level != saved_level_ || cur.born != saved_born_ ||
                            cur.celebrations_today != saved_celebrations_;
        if (!urgent && now - last_save_ms_ < kSaveEveryMs) return;
        p = cur;
        director_.ClearProgressDirty();
    }
    Settings settings(kNvsNamespace, true);
    settings.SetString("tok_life", std::to_string(p.lifetime_output_tokens));
    settings.SetString("tok_last", std::to_string(p.last_reported_total));
    settings.SetBool("tok_has_last", p.has_last_reported);
    settings.SetString("tok_today", std::to_string(p.tokens_today));
    settings.SetInt("celeb_n", p.celebrations_today);
    settings.SetInt("celeb_day", p.celebration_day_key);
    settings.SetBool("born", p.born);
    saved_level_ = level;
    saved_born_ = p.born;
    saved_celebrations_ = p.celebrations_today;
    last_save_ms_ = now;
}

// ---------------------------------------------------------------------------
// Render task

void ClawdinFaceDisplay::RenderTaskEntry(void* arg) {
    static_cast<ClawdinFaceDisplay*>(arg)->RenderLoop();
    vTaskDelete(nullptr);
}

void ClawdinFaceDisplay::RenderLoop() {
    next_frame_us_ = esp_timer_get_time();
    for (;;) {
        // The polls read I2C outside the lock; each one stamps its own time.
        PollTouch(NowMs());
        PollSensors(NowMs());
        PollClockAndVolume(NowMs());

        ApprovalDecision decisions[4];
        int n_decisions = 0;
        BoardAction actions[4];
        int n_actions = 0;
        ApprovalCallback approval_cb;
        ActionCallback action_cb;
        int target = 0;
        bool record_pixels = false;
        int snake_best_to_save = -1;
        uint32_t now = 0;
        const int64_t work_start_us = esp_timer_get_time();
        {
            DisplayLockGuard lock(this);
            // Read the clock after taking the lock: other tasks (BLE, MCP,
            // xiaozhi) stamp their events while holding it, so `now` is never
            // older than any of them. (The director also clamps every time it
            // gets to the newest one it has seen.)
            now = NowMs();
            DrainBootEdges();
            const VoiceState voice = MapState(Application::GetInstance().GetDeviceState());
            const bool voice_changed = voice != last_voice_;
            if (voice_changed) {
                if (voice != VoiceState::Upgrading) update_percent_ = -1;
                last_voice_ = voice;
                director_.OnVoiceState(voice, now);
            }
            director_.SetUserBrightness(user_brightness_.load());
            // The passkey is drawn over the prompt's banner (RecordFrame).
            director_.SetBannerCovered(pairing_passkey_.load() >= 0);
            director_.Tick(now);
            TickGame(now, voice, voice_changed);

            FaceCommand cmd;
            while (director_.PollCommand(&cmd)) {
                if (!bridge_.Apply(cmd, now)) {
                    ESP_LOGD(TAG, "Gesture '%s' not in the face engine: skipped", cmd.id);
                }
            }
            while (n_decisions < 4 && director_.PollApproval(&decisions[n_decisions])) n_decisions++;
            while (n_actions < 4 && director_.PollAction(&actions[n_actions])) n_actions++;
            if (n_decisions > 0) approval_cb = approval_cb_;
            if (n_actions > 0) action_cb = action_cb_;

            // Without DMA buffers nothing can be drawn: keep the panel dark.
            target = band_buf_[0] != nullptr ? director_.BrightnessPercent(now) : 0;
            if (band_buf_[0] != nullptr && pairing_passkey_.load() >= 0 && target < kPairingMinBrightness) {
                target = kPairingMinBrightness;
            }
            if (band_buf_[0] != nullptr && game_active_) {
                // Playing: the user's brightness, whatever the director wants
                // (night dimming, the idle nap).
                const int user = user_brightness_.load();
                target = user < kGameMinBrightness ? kGameMinBrightness : user;
            }
            if (target > 0 && !screen_on_) {
                screen_on_ = true;
                compositor_.ForceFullRedraw();  // the panel RAM may be stale
            }
            record_pixels = screen_on_ && band_buf_[0] != nullptr;
            RecordFrame(now, record_pixels);
            if (snake_.best() > snake_saved_best_) {
                snake_best_to_save = snake_.best();
                snake_saved_best_ = snake_best_to_save;
            }
        }
        if (snake_best_to_save >= 0) {
            Settings settings(kNvsNamespace, true);
            settings.SetInt("snake_best", snake_best_to_save);
        }

        for (int i = 0; i < n_decisions; i++) {
            ESP_LOGI(TAG, "Prompt %s: %s", decisions[i].prompt_id,
                     ApprovalOutcomeName(decisions[i].outcome));
            if (approval_cb) approval_cb(decisions[i]);
        }
        for (int i = 0; i < n_actions; i++) {
            if (action_cb) action_cb(actions[i]);
        }

        if (record_pixels) {
            PushDirtyBands();
        }

        // Frame cost on the device (director + face + rasterize + QSPI): the
        // host numbers are estimates. Visible with the log level at DEBUG.
        const int64_t work_us = esp_timer_get_time() - work_start_us;
        if (work_us > frame_work_worst_us_) frame_work_worst_us_ = work_us;
        if (now - frame_timing_since_ms_ >= 10000) {
            ESP_LOGD(TAG, "Frame work: worst %lld us in the last 10 s (%d fps target)",
                     static_cast<long long>(frame_work_worst_us_), screen_on_ ? cfg_.target_fps : cfg_.idle_fps);
            frame_work_worst_us_ = 0;
            frame_timing_since_ms_ = now;
        }

        // Fade the panel brightness toward the target (after the first full
        // frame, so turning on never shows stale pixels).
        int next = panel_brightness_ < 0 ? 0 : panel_brightness_;
        if (next < target) {
            next = next + cfg_.brightness_step > target ? target : next + cfg_.brightness_step;
        } else if (next > target) {
            next = next - cfg_.brightness_step < target ? target : next - cfg_.brightness_step;
        }
        if (next != panel_brightness_) {
            SendBrightness(next);
            panel_brightness_ = next;
        }
        if (target == 0 && panel_brightness_ == 0) {
            screen_on_ = false;
        }

        SaveProgressIfNeeded(now);
        WaitForNextFrame();
    }
}

// Frame pacing in microseconds. xiaozhi keeps FreeRTOS at the IDF default of
// 100 Hz, where pdMS_TO_TICKS(33) is 3 ticks (30 ms, 33 fps) and
// pdMS_TO_TICKS(16) is 1 tick (100 fps). Absolute deadlines on esp_timer, with
// each wait rounded up to whole ticks, keep the average at the target rate.
void ClawdinFaceDisplay::WaitForNextFrame() {
    int fps = screen_on_ ? cfg_.target_fps : cfg_.idle_fps;
    if (fps <= 0) fps = 30;
    const int tick_ms = static_cast<int>(portTICK_PERIOD_MS) > 0 ? static_cast<int>(portTICK_PERIOD_MS) : 1;
    const int max_fps = 1000 / tick_ms;  // at most one frame per tick
    if (fps > max_fps) fps = max_fps;
    const int64_t period_us = 1000000 / fps;
    const int64_t tick_us = static_cast<int64_t>(tick_ms) * 1000;
    next_frame_us_ += period_us;
    const int64_t now_us = esp_timer_get_time();
    if (now_us - next_frame_us_ > period_us) {
        next_frame_us_ = now_us;  // overran by more than a frame: do not try to catch up
    }
    const int64_t wait_us = next_frame_us_ - now_us;
    TickType_t ticks = wait_us > 0 ? static_cast<TickType_t>((wait_us + tick_us - 1) / tick_us) : 0;
    if (ticks == 0) ticks = 1;  // always yield: the audio tasks share this core
    vTaskDelay(ticks);
}

void ClawdinFaceDisplay::RecordFrame(uint32_t now, bool pixels) {
    // Real data for the gestures that show numbers (face engine extensions).
    face_.setLevel(director_.level() % 1000);
    char tokens[8];
    FormatTokensShort(director_.progress().tokens_today, tokens, sizeof(tokens));
    face_.setGlance(director_.sessions_running(now), tokens);
    if (director_.pomodoro_active() && director_.pomodoro_duration_ms() > 0) {
        face_.setFocusRemaining(static_cast<float>(director_.PomodoroRemainingMs(now)) /
                                static_cast<float>(director_.pomodoro_duration_ms()));
    }
    const BuddyPrompt* prompt = director_.open_prompt();
    face_.setApprovalTool(prompt != nullptr ? ApprovalToolKind(prompt->tool) : -1);
    face_.setUpdateProgress(last_voice_ == VoiceState::Upgrading && update_percent_ >= 0
                                ? update_percent_ / 100.0f
                                : -1.0f);

    if (!pixels) {
        face_.render(now, nullptr, nullptr);  // keep the animation clock running
        bridge_.AfterRender(&director_, now);
        return;
    }

    // Burn-in protection: everything but full-screen rects moves by up to 2 px.
    int orbit_dx = 0;
    int orbit_dy = 0;
    PixelOrbitOffset(now, cfg_.orbit_step_ms, &orbit_dx, &orbit_dy);
    OrbitFill target{&compositor_, orbit_dx, orbit_dy, cfg_.width, cfg_.height};

    if (game_active_) {
        // The game owns the screen; the face keeps its clock running.
        compositor_.BeginFrame();
        face_.render(now, nullptr, nullptr);
        snake_.Render(now, cfg_.width, cfg_.height, orbit_dx, orbit_dy, GameRect, GameText, &compositor_);
        const int32_t game_passkey = pairing_passkey_.load();
        if (game_passkey >= 0) {
            AddPairingOverlay(&compositor_, static_cast<uint32_t>(game_passkey), orbit_dx, orbit_dy);
        }
        compositor_.EndFrame();
        bridge_.AfterRender(&director_, now);
        return;
    }

    compositor_.BeginFrame();
    face_.render(now, FaceFill, &target);

    char ascii[256];
    const int32_t passkey = pairing_passkey_.load();
    if (passkey >= 0) {
        // Pairing wins over every banner: the user is typing this number.
        AddPairingOverlay(&compositor_, static_cast<uint32_t>(passkey), orbit_dx, orbit_dy);
    } else if (IsSystemTextState(last_voice_)) {
        const std::string& text = system_text_.empty() ? status_text_ : system_text_;
        if (!text.empty() && font::ToBannerAscii(text.c_str(), ascii, sizeof(ascii)) > 0) {
            BannerStyle style;
            style.y_top = 262 + orbit_dy;
            style.x_shift = orbit_dx;
            style.max_lines = 7;
            AddBanner(&compositor_, ascii, style);
        }
    } else if (director_.BannerText()[0] != '\0') {
        if (font::ToBannerAscii(director_.BannerText(), ascii, sizeof(ascii)) > 0) {
            BannerStyle style;  // one line between the eyes and the tool icon
            style.y_top += orbit_dy;
            style.x_shift = orbit_dx;
            AddBanner(&compositor_, ascii, style);
        }
    }
    if (passkey < 0 && !notification_text_.empty() && static_cast<int32_t>(notification_until_ - now) > 0) {
        if (font::ToBannerAscii(notification_text_.c_str(), ascii, sizeof(ascii)) > 0) {
            BannerStyle style;
            style.y_top = 376 + orbit_dy;
            style.x_shift = orbit_dx;
            style.max_lines = 2;
            AddBanner(&compositor_, ascii, style);
        }
    }
    compositor_.EndFrame();
    if (compositor_.overflowed()) {
        ESP_LOGW(TAG, "Too many rectangles in one frame: some were dropped");
    }
    bridge_.AfterRender(&director_, now);
}

void ClawdinFaceDisplay::PushDirtyBands() {
    for (int band = 0; band < compositor_.band_count(); band++) {
        int x0, x1, y0, y1;
        if (!compositor_.BandDirty(band, &x0, &x1, &y0, &y1)) {
            continue;
        }
        uint16_t* buf = band_buf_[next_buf_];
        next_buf_ ^= 1;
        // Safe to overwrite: draw_bitmap() first sends CASET/RASET with
        // esp_lcd_panel_io_tx_param(), which waits until every queued color
        // transfer (the one that used this buffer two bands ago) is done.
        compositor_.RasterizeBand(band, x0, x1, buf, /*swap_bytes=*/true);
        esp_err_t err = esp_lcd_panel_draw_bitmap(panel_, x0, y0, x1, y1, buf);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "draw_bitmap failed: %s", esp_err_to_name(err));
            compositor_.ForceFullRedraw();
            return;
        }
    }
}

void ClawdinFaceDisplay::ClearPanel() {
    if (band_buf_[0] == nullptr || panel_ == nullptr) return;
    const int rows = cfg_.band_rows;
    std::memset(band_buf_[0], 0, static_cast<size_t>(cfg_.width) * rows * sizeof(uint16_t));
    for (int y = 0; y < cfg_.height; y += rows) {
        const int y1 = y + rows > cfg_.height ? cfg_.height : y + rows;
        esp_lcd_panel_draw_bitmap(panel_, 0, y, cfg_.width, y1, band_buf_[0]);
    }
}

void ClawdinFaceDisplay::SendBrightness(int percent) {
    if (panel_io_ == nullptr) return;
    if (percent < 0) percent = 0;
    if (percent > 100) percent = 100;
    // Same command as the stock Waveshare board: CO5300 0x51 over QSPI.
    uint8_t data[1] = {static_cast<uint8_t>((255 * percent) / 100)};
    int lcd_cmd = kLcdCmdBrightness;
    lcd_cmd &= 0xff;
    lcd_cmd <<= 8;
    lcd_cmd |= kLcdOpcodeWriteCmd << 24;
    esp_lcd_panel_io_tx_param(panel_io_, lcd_cmd, data, sizeof(data));
}

// ---------------------------------------------------------------------------
// Inputs

void ClawdinFaceDisplay::PollTouch(uint32_t now) {
    if (touch_ == nullptr) return;
    uint16_t x = 0;
    uint16_t y = 0;
    uint16_t strength = 0;
    uint8_t count = 0;
    bool pressed = false;
    if (esp_lcd_touch_read_data(touch_) == ESP_OK) {
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
        // esp_lcd_touch >= 1.2 prefers esp_lcd_touch_get_data(); this call
        // exists in every 1.x version and applies the mirror flags.
        pressed = esp_lcd_touch_get_coordinates(touch_, &x, &y, &strength, &count, 1) && count > 0;
#pragma GCC diagnostic pop
    }
    const float cell = static_cast<float>(cfg_.width) / 24.0f;
    if (pressed) {
        touch_misses_ = 0;
        const float cx = x / cell;
        const float cy = y / cell;
        DisplayLockGuard lock(this);
        // A press belongs to whoever had the screen when it began: the game
        // or the director (which must see every press it gets released).
        if (!touch_down_) {
            touch_down_ = true;
            touch_for_game_ = game_active_;
            if (touch_for_game_) {
                HandleGameTouch(swipe_.Down(x, y), now);
            } else {
                director_.OnTouchDown(cx, cy, now);
            }
        } else if (std::fabs(cx - touch_x_) > 0.02f || std::fabs(cy - touch_y_) > 0.02f) {
            if (touch_for_game_) {
                HandleGameTouch(swipe_.Move(x, y), now);
            } else {
                director_.OnTouchMove(cx, cy, now);
            }
        }
        if (!touch_for_game_) face_.setPointer(cx, cy, true, now);
        touch_x_ = cx;
        touch_y_ = cy;
        touch_px_x_ = x;
        touch_px_y_ = y;
    } else if (touch_down_) {
        // The CST9217 sometimes drops a single report mid-drag: wait for two
        // empty reads before calling it a release (keeps ring drags intact).
        if (++touch_misses_ >= 2) {
            touch_down_ = false;
            touch_misses_ = 0;
            DisplayLockGuard lock(this);
            if (touch_for_game_) {
                HandleGameTouch(swipe_.Up(touch_px_x_, touch_px_y_), now);
            } else {
                director_.OnTouchUp(touch_x_, touch_y_, now);
            }
            touch_for_game_ = false;
        }
    }
}

void ClawdinFaceDisplay::PollSensors(uint32_t now) {
    if (power_reader_ && now - last_power_poll_ >= kPowerPollMs) {
        last_power_poll_ = now;
        PowerReading reading;
        if (power_reader_(reading)) {
            DisplayLockGuard lock(this);
            director_.OnVbus(reading.vbus_present, now);
            if (reading.battery_percent != last_battery_ || reading.charging != last_charging_ ||
                now - last_battery_ms_ >= 10000) {
                last_battery_ = reading.battery_percent;
                last_charging_ = reading.charging;
                last_battery_ms_ = now;
                director_.OnBattery(reading.battery_percent, reading.charging, now);
            }
        }
    }
    if (has_accel_) {
        float ax, ay, az;
        if (accel_reader_(ax, ay, az)) {
            ImuEvent events[4];
            const int n = motion_.Feed(ax, ay, az, now, events, 4);
            if (n > 0) {
                DisplayLockGuard lock(this);
                for (int i = 0; i < n; i++) director_.OnImu(events[i], now);
            }
        }
    }
}

void ClawdinFaceDisplay::PollClockAndVolume(uint32_t now) {
    if (now - last_clock_ms_ >= kClockPollMs) {
        last_clock_ms_ = now;
        time_t t = time(nullptr);
        struct tm local = {};
        localtime_r(&t, &local);
        DisplayLockGuard lock(this);
        if (local.tm_year >= 2025 - 1900) {
            director_.SetLocalTime((local.tm_year + 1900) * 1000 + local.tm_yday, local.tm_hour,
                                   local.tm_min, local.tm_sec);
            face_.setLocalTime(local.tm_hour, local.tm_min, local.tm_sec);
        } else {
            director_.SetLocalTime(-1, local.tm_hour, local.tm_min, local.tm_sec);
        }
    }
    // The codec is created by Application::Initialize() while the state is
    // still "starting": do not touch it from this task before that.
    const DeviceState state = Application::GetInstance().GetDeviceState();
    const bool codec_ready = state != kDeviceStateUnknown && state != kDeviceStateStarting;
    if (codec_ready && now - last_volume_ms_ >= kVolumePollMs) {
        last_volume_ms_ = now;
        AudioCodec* codec = Board::GetInstance().GetAudioCodec();
        if (codec != nullptr) {
            const int volume = codec->output_volume();
            if (last_volume_ >= 0 && volume != last_volume_) {
                DisplayLockGuard lock(this);
                face_.setVolume(volume / 100.0f);
                director_.OnVolumeChanged(now);
            }
            last_volume_ = volume;
        }
    }
}

}  // namespace clawdin
