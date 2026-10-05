#include "motion_classifier.h"

#include <cmath>

namespace clawdin {

namespace {
constexpr float kRadToDeg = 57.29577951f;
}

MotionClassifier::MotionClassifier(const MotionConfig& config) : cfg_(config) {}

void MotionClassifier::Reset() {
    MotionConfig cfg = cfg_;
    *this = MotionClassifier(cfg);
}

int MotionClassifier::Feed(float ax, float ay, float az, uint32_t now, ImuEvent* out, int max_out) {
    int produced = 0;
    auto emit = [&](ImuEvent e) {
        if (out != nullptr && produced < max_out) {
            out[produced++] = e;
        }
    };

    float m = std::sqrt(ax * ax + ay * ay + az * az);
    if (m < 1e-3f) {
        m = 1e-3f;
    }
    const float dev = std::fabs(m - 1.0f);
    float jolt = 0.0f;
    if (has_prev_) {
        const float dx = ax - prev_[0];
        const float dy = ay - prev_[1];
        const float dz = az - prev_[2];
        jolt = std::sqrt(dx * dx + dy * dy + dz * dz);
    }
    has_prev_ = true;
    prev_[0] = ax;
    prev_[1] = ay;
    prev_[2] = az;

    // --- Shake -------------------------------------------------------------
    if (jolt > cfg_.jolt_g) {
        if (jolt_count_ < 16) {
            jolts_[jolt_count_++] = now;
        } else {
            for (int i = 1; i < 16; i++) jolts_[i - 1] = jolts_[i];
            jolts_[15] = now;
        }
    }
    int keep = 0;
    for (int i = 0; i < jolt_count_; i++) {
        if (now - jolts_[i] <= cfg_.shake_window_ms) {
            jolts_[keep++] = jolts_[i];
        }
    }
    jolt_count_ = keep;
    if (jolt_count_ >= cfg_.shake_min_jolts) {
        bool cooled = !shake_cooldown_active_ || (now - last_shake_ms_) >= cfg_.shake_cooldown_ms;
        if (cooled) {
            emit(ImuEvent::Shake);
            shake_cooldown_active_ = true;
            last_shake_ms_ = now;
            resting_ = false;  // a shaken device is not resting anymore
            still_ = false;
        }
        jolt_count_ = 0;
    }

    // --- Stillness ---------------------------------------------------------
    const bool still_now = dev < cfg_.rest_tolerance_g && jolt < cfg_.rest_jitter_g;
    if (still_now) {
        if (!still_) {
            still_ = true;
            still_since_ = now;
        }
    } else {
        still_ = false;
    }

    // --- Face down / up ----------------------------------------------------
    const float z_up = static_cast<float>(cfg_.screen_up_sign) * az / m;
    if (!face_down_) {
        if (z_up < cfg_.face_down_z && dev < 0.35f) {
            if (!down_candidate_) {
                down_candidate_ = true;
                down_since_ = now;
            } else if (now - down_since_ >= cfg_.face_down_ms) {
                face_down_ = true;
                down_candidate_ = false;
                up_candidate_ = false;
                emit(ImuEvent::FaceDown);
            }
        } else {
            down_candidate_ = false;
        }
    } else {
        if (z_up > cfg_.face_up_z) {
            if (!up_candidate_) {
                up_candidate_ = true;
                up_since_ = now;
            } else if (now - up_since_ >= cfg_.face_up_ms) {
                face_down_ = false;
                up_candidate_ = false;
                emit(ImuEvent::FaceUp);
            }
        } else {
            up_candidate_ = false;
        }
    }

    // --- Rest / pickup -----------------------------------------------------
    if (!resting_) {
        if (still_ && now - still_since_ >= cfg_.rest_before_pickup_ms) {
            resting_ = true;
            rest_dir_[0] = ax / m;
            rest_dir_[1] = ay / m;
            rest_dir_[2] = az / m;
            lift_samples_ = 0;
        }
    } else {
        float dot = (ax * rest_dir_[0] + ay * rest_dir_[1] + az * rest_dir_[2]) / m;
        if (dot > 1.0f) dot = 1.0f;
        if (dot < -1.0f) dot = -1.0f;
        const float tilt = std::acos(dot) * kRadToDeg;
        const bool lifted = dev > cfg_.pickup_delta_g || tilt > cfg_.pickup_tilt_deg;
        if (lifted) {
            if (++lift_samples_ >= cfg_.pickup_min_samples) {
                emit(ImuEvent::Pickup);
                resting_ = false;
                still_ = false;
                lift_samples_ = 0;
            }
        } else {
            lift_samples_ = 0;
        }
    }

    return produced;
}

}  // namespace clawdin
