// La viborita: the snake game on Clawdin's round screen.
//
// A square board inscribed in the 466 x 466 circle, a coral snake (Clawd's
// color) with eyes on its head, and red apples. You steer by swiping on the
// touch screen; every apple makes it longer and a little faster. Hitting a
// wall or itself ends the round; a tap starts another one.
//
// Pure C++, no ESP-IDF: the display task owns one SnakeGame and one
// SwipeTracker, feeds them touch and time, and asks for the frame as
// rectangles and text (the FrameCompositor draws them like the face).
// Covered by the host tests (tests/test_snake.cc).
#pragma once

#include <cstddef>
#include <cstdint>

namespace clawdin {

enum class SnakeDir : uint8_t { Up, Right, Down, Left };
enum class SnakePhase : uint8_t { Ready, Playing, Over };

struct SnakeConfig {
    int cols = 14;
    int rows = 14;
    int cell = 22;        // px; 14 x 22 = 308 px fits inside the circle with its corners
    int origin_x = 79;    // (466 - 308) / 2
    int origin_y = 79;
    int start_length = 3;
    uint32_t start_step_ms = 260;  // one cell every 260 ms at the start...
    uint32_t min_step_ms = 110;    // ...and never faster than this
    uint32_t speedup_ms = 8;       // per apple
    // Steering by voice (voice_commands.h) reacts half a second late: once a
    // round gets a voice command, it never goes faster than this.
    uint32_t voice_min_step_ms = 450;
};

// What happened in a Tick (bit mask).
enum SnakeEvent : uint32_t {
    kSnakeAte = 1u << 0,
    kSnakeDied = 1u << 1,
    kSnakeWon = 1u << 2,  // the snake fills the board
};

struct SnakeCell {
    int8_t x;
    int8_t y;
};

class SnakeGame {
public:
    static constexpr int kMaxCells = 32 * 32;

    explicit SnakeGame(const SnakeConfig& config = SnakeConfig());

    // New round, waiting for the first swipe (it also gives the direction).
    void Reset(uint32_t seed);
    // A swipe. Reversing straight into the neck is ignored; two quick swipes
    // between steps are both kept (a U-turn in two moves).
    void Steer(SnakeDir dir, uint32_t now);
    // Advances as many steps as are due. Returns SnakeEvent bits.
    uint32_t Tick(uint32_t now);

    // Draws the frame with `rect` (x, y, w, h, r, g, b, a) and `text` (x, y,
    // scale, r, g, b, uppercase ASCII). `dx`/`dy` move everything but the
    // full-screen background (the AMOLED pixel orbit).
    using RectFn = void (*)(void* user, int x, int y, int w, int h, uint8_t r, uint8_t g, uint8_t b,
                            uint8_t a);
    using TextFn = void (*)(void* user, int x, int y, int scale, uint8_t r, uint8_t g, uint8_t b,
                            const char* ascii);
    void Render(uint32_t now, int screen_w, int screen_h, int dx, int dy, RectFn rect, TextFn text,
                void* user) const;

    SnakePhase phase() const { return phase_; }
    int score() const { return score_; }
    int best() const { return best_; }
    void set_best(int best) { best_ = best; }
    int length() const { return length_; }
    // This round is played by voice (slower, see voice_min_step_ms). Reset clears it.
    void set_voice(bool voice) { voice_ = voice; }
    bool voice() const { return voice_; }
    SnakeDir direction() const { return dir_; }
    SnakeCell head() const { return Segment(0); }
    SnakeCell apple() const { return apple_; }
    // 0 = head.
    SnakeCell Segment(int i) const;
    bool Occupied(int x, int y) const;
    uint32_t step_ms() const;
    uint32_t over_since_ms() const { return over_since_; }
    const SnakeConfig& config() const { return cfg_; }

    // Tests: put the apple somewhere.
    void PlaceAppleForTest(int x, int y) { apple_ = SnakeCell{static_cast<int8_t>(x), static_cast<int8_t>(y)}; }

private:
    uint32_t Random();
    void PlaceApple();
    void Step(uint32_t* events, uint32_t now);
    void SetOccupied(int x, int y, bool on);

    SnakeConfig cfg_;
    SnakePhase phase_ = SnakePhase::Ready;
    // Ring buffer of segments: head at body_[head_], the tail behind it.
    SnakeCell body_[kMaxCells];
    int head_ = 0;
    int length_ = 0;
    uint8_t occupied_[kMaxCells] = {};
    SnakeDir dir_ = SnakeDir::Right;
    SnakeDir queued_[2] = {SnakeDir::Right, SnakeDir::Right};
    int queued_count_ = 0;
    SnakeCell apple_{0, 0};
    uint32_t rng_ = 1;
    int score_ = 0;
    int best_ = 0;
    uint32_t next_step_ms_ = 0;
    uint32_t over_since_ = 0;
    uint32_t ate_at_ms_ = 0;
    bool has_time_ = false;
    bool voice_ = false;
};

// Turns raw touch points (screen pixels) into swipes and taps. A swipe fires
// as soon as the finger has moved `threshold_px` along one axis, without
// waiting for the release, and the anchor moves there: one long drag that
// bends is two swipes.
class SwipeTracker {
public:
    enum class Kind : uint8_t { None, Swipe, Tap };
    struct Gesture {
        Kind kind = Kind::None;
        SnakeDir dir = SnakeDir::Right;
    };

    explicit SwipeTracker(int threshold_px = 34, int tap_slop_px = 14)
        : threshold_(threshold_px), slop_(tap_slop_px) {}

    Gesture Down(int x, int y);
    Gesture Move(int x, int y);
    Gesture Up(int x, int y);
    bool down() const { return down_; }

private:
    Gesture Check(int x, int y);

    int threshold_;
    int slop_;
    bool down_ = false;
    bool swiped_ = false;
    int anchor_x_ = 0, anchor_y_ = 0;
    int start_x_ = 0, start_y_ = 0;
};

}  // namespace clawdin
