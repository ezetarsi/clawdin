// Turns raw accelerometer samples (in g, ~25-60 Hz) into the few physical
// events the gesture director cares about: shake, pickup, face down and face up.
//
// Pure C++ (no ESP-IDF). The QMI8658 driver in drivers/ feeds it on the device;
// the host tests feed it synthetic streams.
#pragma once

#include <cstdint>

namespace clawdin {

enum class ImuEvent : uint8_t { Shake, Pickup, FaceDown, FaceUp };

struct MotionConfig {
    // Which sign of the accelerometer Z axis means "screen facing up" when the
    // device rests flat. Needs a calibration check on real hardware.
    int screen_up_sign = +1;

    // Shake: N jolts (|delta a| between consecutive samples) inside a window.
    float jolt_g = 0.7f;
    int shake_min_jolts = 5;
    uint32_t shake_window_ms = 1200;
    uint32_t shake_cooldown_ms = 2500;

    // Face down: screen normal pointing to the floor, held still.
    float face_down_z = -0.75f;     // normalized z_up below this
    uint32_t face_down_ms = 1500;
    float face_up_z = -0.30f;       // leaving face down above this
    uint32_t face_up_ms = 300;

    // Rest / pickup.
    float rest_tolerance_g = 0.06f;  // | |a| - 1 | while resting
    float rest_jitter_g = 0.05f;     // |delta a| while resting
    uint32_t rest_before_pickup_ms = 1500;
    float pickup_delta_g = 0.20f;    // | |a| - 1 | that counts as a lift
    float pickup_tilt_deg = 25.0f;   // or a tilt away from the rest orientation
    int pickup_min_samples = 2;
};

class MotionClassifier {
public:
    explicit MotionClassifier(const MotionConfig& config = MotionConfig());

    // Feeds one sample. Writes up to `max_out` events and returns how many.
    int Feed(float ax, float ay, float az, uint32_t now_ms, ImuEvent* out, int max_out);

    bool face_down() const { return face_down_; }
    bool resting() const { return resting_; }
    void Reset();

private:
    MotionConfig cfg_;
    bool has_prev_ = false;
    float prev_[3] = {0, 0, 0};

    // shake
    uint32_t jolts_[16] = {};
    int jolt_count_ = 0;
    bool shake_cooldown_active_ = false;
    uint32_t last_shake_ms_ = 0;

    // face down / up
    bool face_down_ = false;
    bool down_candidate_ = false;
    uint32_t down_since_ = 0;
    bool up_candidate_ = false;
    uint32_t up_since_ = 0;

    // rest / pickup
    bool still_ = false;
    uint32_t still_since_ = 0;
    bool resting_ = false;
    float rest_dir_[3] = {0, 0, 1};
    int lift_samples_ = 0;
};

}  // namespace clawdin
