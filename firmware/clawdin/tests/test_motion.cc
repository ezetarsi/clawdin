// Host tests for MotionClassifier with synthetic accelerometer streams.
#include <cmath>
#include <vector>

#include "mini_test.h"
#include "motion_classifier.h"

using namespace clawdin;

namespace {

struct Stream {
    MotionClassifier mc;
    uint32_t now = 0;
    std::vector<ImuEvent> events;

    void Feed(float x, float y, float z, uint32_t ms, uint32_t period = 33) {
        for (uint32_t t = 0; t < ms; t += period) {
            now += period;
            // tiny deterministic noise
            const float n = 0.004f * std::sin(now * 0.37f);
            ImuEvent out[4];
            int k = mc.Feed(x + n, y - n, z + n, now, out, 4);
            for (int i = 0; i < k; i++) events.push_back(out[i]);
        }
    }

    int Count(ImuEvent e) const {
        int n = 0;
        for (ImuEvent v : events) n += v == e ? 1 : 0;
        return n;
    }
};

}  // namespace

TEST(motion_rest_produces_nothing) {
    Stream s;
    s.Feed(0.0f, 0.0f, 1.0f, 10000);
    CHECK(s.events.empty());
    CHECK(s.mc.resting());
}

TEST(motion_pickup_after_rest) {
    Stream s;
    s.Feed(0.0f, 0.0f, 1.0f, 2000);
    CHECK(s.mc.resting());
    // lifting: a little extra g, then tilting toward the user
    s.Feed(0.0f, 0.15f, 1.25f, 100);
    s.Feed(0.0f, 0.6f, 0.8f, 300);
    CHECK_EQ(s.Count(ImuEvent::Pickup), 1);
    CHECK_EQ(s.Count(ImuEvent::Shake), 0);
}

TEST(motion_no_pickup_without_previous_rest) {
    Stream s;
    s.Feed(0.0f, 0.0f, 1.0f, 800);  // not resting long enough
    s.Feed(0.0f, 0.6f, 0.8f, 300);
    CHECK_EQ(s.Count(ImuEvent::Pickup), 0);
}

TEST(motion_shake) {
    Stream s;
    s.Feed(0.0f, 0.0f, 1.0f, 500);
    for (int i = 0; i < 12; i++) {
        s.Feed(i % 2 ? 1.8f : -1.8f, 0.0f, 1.0f, 66);  // ~7.5 Hz back and forth
    }
    CHECK_EQ(s.Count(ImuEvent::Shake), 1);
    // keeps shaking inside the cooldown: no second event
    for (int i = 0; i < 12; i++) {
        s.Feed(i % 2 ? 1.8f : -1.8f, 0.0f, 1.0f, 66);
    }
    CHECK_EQ(s.Count(ImuEvent::Shake), 1);
}

TEST(motion_face_down_and_up) {
    Stream s;
    s.Feed(0.0f, 0.0f, 1.0f, 1000);
    s.Feed(0.0f, 0.0f, -1.0f, 1200);
    CHECK_EQ(s.Count(ImuEvent::FaceDown), 0);  // needs 1.5 s
    s.Feed(0.0f, 0.0f, -1.0f, 600);
    CHECK_EQ(s.Count(ImuEvent::FaceDown), 1);
    CHECK(s.mc.face_down());
    s.Feed(0.0f, 0.0f, -1.0f, 3000);
    CHECK_EQ(s.Count(ImuEvent::FaceDown), 1);
    s.Feed(0.0f, 0.3f, 0.95f, 500);
    CHECK_EQ(s.Count(ImuEvent::FaceUp), 1);
    CHECK(!s.mc.face_down());
}

TEST(motion_face_down_respects_axis_sign) {
    MotionConfig cfg;
    cfg.screen_up_sign = -1;  // chip mounted upside down
    Stream s;
    s.mc = MotionClassifier(cfg);
    s.Feed(0.0f, 0.0f, -1.0f, 3000);  // screen up for this mounting
    CHECK_EQ(s.Count(ImuEvent::FaceDown), 0);
    s.Feed(0.0f, 0.0f, 1.0f, 2000);
    CHECK_EQ(s.Count(ImuEvent::FaceDown), 1);
}

TEST(motion_walking_in_pocket_does_not_cancel_face_down_once_reached) {
    Stream s;
    s.Feed(0.0f, 0.0f, -1.0f, 2000);
    CHECK(s.mc.face_down());
    for (int i = 0; i < 30; i++) {
        s.Feed(0.1f, 0.0f, i % 2 ? -1.2f : -0.85f, 100);  // steps
    }
    CHECK(s.mc.face_down());
    CHECK_EQ(s.Count(ImuEvent::FaceUp), 0);
}
