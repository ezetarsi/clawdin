// ClawdinFaceDisplay: xiaozhi Display that shows Clawdin's face.
//
// Rendering approach (see README): no LVGL screen and no framebuffer. A render
// task records the FaceEngine frame as a rect list (FrameCompositor), finds
// the bands of 16 rows whose content changed and pushes only those, cropped
// to the changed columns, with esp_lcd_panel_draw_bitmap() from two small
// internal DMA buffers (2 x 466 x 16 x 2 B = 29.8 KB, double buffered). Host
// estimates with the real face engine (dirty pixels at a theoretical 10 Mpx/s,
// without the per-band CASET/RASET commands, full redraws or CPU time):
// 0.1-2.2 ms of QSPI per frame on average and 10 ms in the worst gesture,
// against 21.7 ms for a full frame. Not measured on the ESP32-S3 yet.
//
// xiaozhi calls (SetStatus, SetEmotion, SetChatMessage, ...) and board events
// (touch, BOOT, VBUS, IMU, buddy) feed a GestureDirector; the render task
// applies its commands to the FaceEngine through a FaceBridge.
#pragma once

#include <esp_lcd_panel_io.h>
#include <esp_lcd_panel_ops.h>
#include <esp_lcd_touch.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <freertos/task.h>

#include <atomic>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>

#include "clawdin_face.h"
#include "display.h"
#include "face_bridge.h"
#include "frame_compositor.h"
#include "gesture_director.h"
#include "motion_classifier.h"
#include "snake_game.h"

namespace clawdin {

struct ClawdinDisplayConfig {
    int width = 466;
    int height = 466;
    int target_fps = 30;      // the face engine is designed for 30; capped at the tick rate
    int idle_fps = 10;        // while the screen is off (pocket, brightness 0)
    // AMOLED burn-in: the picture moves by up to 2 px, one step this often
    // (see PixelOrbitOffset). 0 turns it off.
    uint32_t orbit_step_ms = 3 * 60 * 1000;
    int band_rows = 16;       // even; 2 DMA buffers of width * band_rows * 2 bytes
    UBaseType_t task_priority = 1;  // same as xiaozhi's LVGL task: audio first
    BaseType_t task_core = 1;
    uint32_t task_stack = 8192;
    int brightness_step = 4;  // percent per frame when fading
    Style style = Style::FloatingEyes;
};

struct PowerReading {
    bool vbus_present = false;
    int battery_percent = -1;  // -1 unknown
    bool charging = false;
};

class ClawdinFaceDisplay : public Display {
public:
    using PowerReader = std::function<bool(PowerReading&)>;
    using AccelReader = std::function<bool(float& x, float& y, float& z)>;
    using ApprovalCallback = std::function<void(const ApprovalDecision&)>;
    using ActionCallback = std::function<void(BoardAction)>;

    ClawdinFaceDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel,
                       const ClawdinDisplayConfig& config = ClawdinDisplayConfig());
    ~ClawdinFaceDisplay() override;

    // ---- xiaozhi Display interface ----------------------------------------
    void SetupUI() override;
    void SetStatus(const char* status) override;
    void ShowNotification(const char* notification, int duration_ms = 3000) override;
    void ShowNotification(const std::string& notification, int duration_ms = 3000) override;
    void SetEmotion(const char* emotion) override;
    void SetChatMessage(const char* role, const char* content) override;
    void ClearChatMessages() override;
    void SetTheme(Theme* theme) override;  // no LVGL themes: ignored
    void UpdateStatusBar(bool update_all = false) override;
    void SetPowerSaveMode(bool on) override;

    // ---- Board hooks (set them in the board constructor) --------------------
    void SetTouch(esp_lcd_touch_handle_t touch) { touch_ = touch; }
    void SetPowerReader(PowerReader reader) { power_reader_ = std::move(reader); }
    void SetAccelReader(AccelReader reader, const MotionConfig& motion = MotionConfig());
    void SetActionCallback(ActionCallback cb) { action_cb_ = std::move(cb); }
    // BOOT edges (iot_button callbacks on the esp_timer task). They do not
    // take the display lock: the edge and its time go into a small lock-free
    // queue that the face task hands to the director on the next frame.
    void OnBootButtonDown();
    void OnBootButtonUp();
    // Called by the board's Backlight: the user's brightness (settings / MCP).
    void SetUserBrightness(uint8_t percent) { user_brightness_.store(percent); }

    // ---- Claude Code buddy (called by the BLE layer) --------------------------
    void SetApprovalCallback(ApprovalCallback cb);
    void OnBuddyHeartbeat(const BuddyHeartbeat& heartbeat);
    void OnBuddyTurnCompleted();
    void OnBuddyTokens(uint64_t output_tokens_total);
    void OnBuddyCommandFailed();
    void OnBuddyDisconnected();
    // BLE pairing: the 6-digit passkey over the face (pairing_overlay.h),
    // with the screen lit, until HidePairingPasskey(). Lock-free (atomic).
    void ShowPairingPasskey(uint32_t passkey) { pairing_passkey_.store(static_cast<int32_t>(passkey % 1000000u)); }
    void HidePairingPasskey() { pairing_passkey_.store(-1); }
    int BuddyLevel();  // for the BLE status ("lvl")

    // ---- Modes and timers (MCP tools) -----------------------------------------
    void StartPomodoro(int minutes);
    void StopPomodoro();
    void SetDramaMode(bool drama);
    bool drama_mode();
    void SetNightHours(int start_hour, int end_hour);  // the board persists them (NVS)
    bool SoundsAllowed();

    // ---- Games (MCP self.game.start) ----------------------------------------
    // La viborita takes the whole screen: swipes steer, a tap after losing
    // starts another round. It ends with BOOT, the wake word, a permission
    // prompt, or a while without playing. Returns false for an unknown game.
    bool StartGame(const char* name);
    void StopGame();
    bool game_active();
    // A voice command (voice_commands.h), from the audio task. Lock-free: the
    // face task applies it on the next frame; ignored when no game is on.
    void OnVoiceCommand(const std::string& action);

protected:
    bool Lock(int timeout_ms = 0) override;
    void Unlock() override;

private:
    static void RenderTaskEntry(void* arg);
    void RenderLoop();
    void WaitForNextFrame();
    void PushBootEdge(bool down);
    void DrainBootEdges();  // face task, with the lock held
    void PollTouch(uint32_t now);
    void PollSensors(uint32_t now);
    void PollClockAndVolume(uint32_t now);
    void RecordFrame(uint32_t now, bool pixels);
    void PushDirtyBands();
    void SendBrightness(int percent);
    void ClearPanel();
    void LoadProgress();
    void SaveProgressIfNeeded(uint32_t now);
    void TickGame(uint32_t now, VoiceState voice, bool voice_changed);  // with the lock held
    void EndGame(uint32_t now, const char* why);                       // with the lock held
    void HandleGameTouch(SwipeTracker::Gesture gesture, uint32_t now);  // with the lock held
    void HandleGameVoice(SnakeDir dir, uint32_t now);                   // with the lock held
    static uint32_t NowMs();

    ClawdinDisplayConfig cfg_;
    esp_lcd_panel_io_handle_t panel_io_;
    esp_lcd_panel_handle_t panel_;
    esp_lcd_touch_handle_t touch_ = nullptr;

    SemaphoreHandle_t mutex_ = nullptr;
    TaskHandle_t task_ = nullptr;

    // Guarded by mutex_.
    FaceEngine face_;
    FaceBridge bridge_;
    GestureDirector director_;
    std::string status_text_;
    std::string system_text_;
    std::string notification_text_;
    uint32_t notification_until_ = 0;
    VoiceState last_voice_ = VoiceState::Unknown;
    int update_percent_ = -1;
    SnakeGame snake_;
    bool game_active_ = false;
    uint32_t game_started_ms_ = 0;
    uint32_t game_input_ms_ = 0;  // last swipe or tap
    int snake_saved_best_ = 0;    // what NVS has
    bool boot_swallow_up_ = false;  // the BOOT press that ended a game

    // Render task only.
    FrameCompositor compositor_;
    uint16_t* band_buf_[2] = {nullptr, nullptr};
    int next_buf_ = 0;
    int panel_brightness_ = -1;
    bool screen_on_ = false;
    MotionClassifier motion_;
    bool has_accel_ = false;
    PowerReader power_reader_;
    AccelReader accel_reader_;
    ApprovalCallback approval_cb_;
    ActionCallback action_cb_;
    uint32_t last_power_poll_ = 0;
    uint32_t last_battery_ms_ = 0;
    int last_battery_ = -2;
    bool last_charging_ = false;
    uint32_t last_clock_ms_ = 0;
    uint32_t last_volume_ms_ = 0;
    int last_volume_ = -1;
    uint32_t last_save_ms_ = 0;
    int saved_level_ = -1;
    bool saved_born_ = false;
    int saved_celebrations_ = 0;
    bool touch_down_ = false;
    bool touch_for_game_ = false;  // this press began during a game
    int touch_misses_ = 0;
    float touch_x_ = 12.0f;
    float touch_y_ = 12.0f;
    int touch_px_x_ = 0;  // the same point in screen pixels (the game's swipes)
    int touch_px_y_ = 0;
    SwipeTracker swipe_;

    std::atomic<uint8_t> user_brightness_{75};
    std::atomic<int32_t> pairing_passkey_{-1};  // -1: no pairing in progress
    std::atomic<int> voice_dir_{-1};            // pending SnakeDir from a voice command, -1: none

    // BOOT edges: single producer (esp_timer task), single consumer (face task).
    struct BootEdge {
        uint32_t ms;
        bool down;
    };
    static constexpr uint32_t kBootRing = 16;
    BootEdge boot_ring_[kBootRing] = {};
    std::atomic<uint32_t> boot_head_{0};
    std::atomic<uint32_t> boot_tail_{0};

    int64_t next_frame_us_ = 0;  // render task only
    int64_t frame_work_worst_us_ = 0;
    uint32_t frame_timing_since_ms_ = 0;
};

}  // namespace clawdin
