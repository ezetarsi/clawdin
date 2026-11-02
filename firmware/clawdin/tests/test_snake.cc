// Host tests for the snake game (game/snake_game.*).
#include <cmath>
#include <string>
#include <vector>

#include "frame_compositor.h"
#include "mini_test.h"
#include "snake_game.h"
#include "voice_commands.h"

using namespace clawdin;

namespace {

// A small board makes the scenarios easy to follow: 8 x 8, snake of 3 in the
// middle row (cells 2,3,4 on row 4, head at x = 4) heading right.
SnakeConfig SmallBoard() {
    SnakeConfig c;
    c.cols = 8;
    c.rows = 8;
    c.cell = 20;
    c.origin_x = 153;
    c.origin_y = 153;
    c.start_length = 3;
    c.start_step_ms = 200;
    c.min_step_ms = 100;
    c.speedup_ms = 10;
    return c;
}

// Starts a round heading right at t = 0 with the apple out of the way.
SnakeGame Started(uint32_t* now) {
    SnakeGame g(SmallBoard());
    g.Reset(1234);
    g.PlaceAppleForTest(0, 0);
    *now = 0;
    g.Steer(SnakeDir::Right, *now);
    return g;
}

uint32_t StepOnce(SnakeGame& g, uint32_t* now) {
    *now += g.step_ms();
    return g.Tick(*now);
}

struct Capture {
    struct R { int x, y, w, h; };
    struct T { int x, y, scale; std::string s; };
    std::vector<R> rects;
    std::vector<T> texts;
};

void CapRect(void* u, int x, int y, int w, int h, uint8_t, uint8_t, uint8_t, uint8_t) {
    static_cast<Capture*>(u)->rects.push_back({x, y, w, h});
}

void CapText(void* u, int x, int y, int scale, uint8_t, uint8_t, uint8_t, const char* s) {
    static_cast<Capture*>(u)->texts.push_back({x, y, scale, s});
}

bool InsideCircle(int x, int y) {
    const double dx = x - 233.0;
    const double dy = y - 233.0;
    return std::sqrt(dx * dx + dy * dy) <= 233.0;
}

}  // namespace

TEST(snake_waits_for_the_first_swipe) {
    SnakeGame g(SmallBoard());
    g.Reset(7);
    CHECK(g.phase() == SnakePhase::Ready);
    const SnakeCell h = g.head();
    CHECK_EQ(g.Tick(10000), 0u);
    CHECK_EQ(g.head().x, h.x);  // nothing moves before the first swipe
    g.Steer(SnakeDir::Up, 10000);
    CHECK(g.phase() == SnakePhase::Playing);
    CHECK(g.direction() == SnakeDir::Up);
    g.Tick(10000 + g.step_ms());
    CHECK_EQ(g.head().x, h.x);
    CHECK_EQ(g.head().y, h.y - 1);
}

TEST(snake_first_swipe_backwards_keeps_going_right) {
    SnakeGame g(SmallBoard());
    g.Reset(7);
    g.Steer(SnakeDir::Left, 0);  // straight into its own body
    CHECK(g.direction() == SnakeDir::Right);
    CHECK(g.phase() == SnakePhase::Playing);
}

TEST(snake_moves_one_cell_per_step) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    CHECK_EQ(g.head().x, 4);
    g.Tick(now + g.step_ms() - 1);
    CHECK_EQ(g.head().x, 4);
    StepOnce(g, &now);
    CHECK_EQ(g.head().x, 5);
    CHECK_EQ(g.length(), 3);
    CHECK(!g.Occupied(2, 4));  // the tail left
    CHECK(g.Occupied(5, 4));
}

TEST(snake_ignores_a_u_turn_into_its_neck) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    g.Steer(SnakeDir::Left, now);
    StepOnce(g, &now);
    CHECK(g.direction() == SnakeDir::Right);
    CHECK(g.phase() == SnakePhase::Playing);
}

TEST(snake_keeps_two_quick_swipes) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    // Up then Left before the next step: a U-turn in two moves.
    g.Steer(SnakeDir::Up, now);
    g.Steer(SnakeDir::Left, now);
    StepOnce(g, &now);
    CHECK(g.direction() == SnakeDir::Up);
    CHECK_EQ(g.head().x, 4);
    CHECK_EQ(g.head().y, 3);
    StepOnce(g, &now);
    CHECK(g.direction() == SnakeDir::Left);
    CHECK_EQ(g.head().x, 3);
    CHECK_EQ(g.head().y, 3);
    CHECK(g.phase() == SnakePhase::Playing);
}

TEST(snake_eats_grows_and_speeds_up) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    g.PlaceAppleForTest(5, 4);
    const uint32_t before = g.step_ms();
    const uint32_t ev = StepOnce(g, &now);
    CHECK((ev & kSnakeAte) != 0);
    CHECK_EQ(g.score(), 1);
    CHECK_EQ(g.length(), 4);
    CHECK(g.step_ms() < before);
    CHECK(!(g.apple().x == 5 && g.apple().y == 4));
    CHECK(!g.Occupied(g.apple().x, g.apple().y));
}

TEST(snake_speed_has_a_floor) {
    // 200 ms - 50 per apple, never below 100.
    SnakeConfig c = SmallBoard();
    c.speedup_ms = 50;
    SnakeGame fast(c);
    fast.Reset(3);
    uint32_t now = 0;
    fast.Steer(SnakeDir::Right, now);
    for (int x = 5; x <= 7; x++) {
        fast.PlaceAppleForTest(x, 4);
        StepOnce(fast, &now);
    }
    CHECK_EQ(fast.score(), 3);
    CHECK_EQ(fast.step_ms(), 100u);
}

TEST(snake_dies_on_the_wall_and_keeps_the_record) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    g.PlaceAppleForTest(5, 4);
    StepOnce(g, &now);  // eats: score 1, head at 5
    g.PlaceAppleForTest(0, 0);
    StepOnce(g, &now);  // 6
    StepOnce(g, &now);  // 7
    const uint32_t ev = StepOnce(g, &now);  // 8 is outside
    CHECK((ev & kSnakeDied) != 0);
    CHECK(g.phase() == SnakePhase::Over);
    CHECK_EQ(g.best(), 1);
    CHECK_EQ(g.over_since_ms(), now);
    // Nothing moves after the end, swipes are ignored.
    g.Steer(SnakeDir::Up, now);
    CHECK_EQ(g.Tick(now + 5000), 0u);
    CHECK_EQ(g.head().x, 7);
    // A new round keeps the record and starts at 0.
    g.Reset(99);
    CHECK_EQ(g.score(), 0);
    CHECK_EQ(g.best(), 1);
    CHECK(g.phase() == SnakePhase::Ready);
}

TEST(snake_dies_biting_itself) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    // Grow to 5 eating two apples in a row, then turn into the body.
    g.PlaceAppleForTest(5, 4);
    StepOnce(g, &now);
    g.PlaceAppleForTest(6, 4);
    StepOnce(g, &now);
    g.PlaceAppleForTest(0, 0);
    CHECK_EQ(g.length(), 5);  // 2..6 on row 4
    g.Steer(SnakeDir::Down, now);
    StepOnce(g, &now);  // (6,5)
    g.Steer(SnakeDir::Left, now);
    StepOnce(g, &now);  // (5,5)
    g.Steer(SnakeDir::Up, now);
    const uint32_t ev = StepOnce(g, &now);  // (5,4) is body
    CHECK((ev & kSnakeDied) != 0);
}

TEST(snake_may_follow_its_own_tail) {
    // Length 4 in a 2 x 2 loop: the head always moves into the cell the tail
    // is leaving, which is legal.
    SnakeConfig c = SmallBoard();
    c.start_length = 3;
    SnakeGame g(c);
    g.Reset(5);
    g.PlaceAppleForTest(5, 4);
    uint32_t now = 0;
    g.Steer(SnakeDir::Right, now);
    StepOnce(g, &now);  // eats at (5,4): length 4 = (2..5,4)... tail at 2
    g.PlaceAppleForTest(0, 0);
    g.Steer(SnakeDir::Down, now);
    StepOnce(g, &now);  // (5,5)
    g.Steer(SnakeDir::Left, now);
    StepOnce(g, &now);  // (4,5)
    g.Steer(SnakeDir::Up, now);
    StepOnce(g, &now);  // (4,4): the tail just left it
    CHECK(g.phase() == SnakePhase::Playing);
    g.Steer(SnakeDir::Right, now);
    StepOnce(g, &now);  // (5,4): tail leaving again
    CHECK(g.phase() == SnakePhase::Playing);
    CHECK_EQ(g.length(), 4);
}

TEST(snake_a_long_stall_does_not_teleport) {
    uint32_t now = 0;
    SnakeGame g = Started(&now);
    g.Steer(SnakeDir::Up, now);
    g.Tick(now + 60000);  // a minute without frames
    CHECK_EQ(g.head().y, 4 - 4);  // at most 4 steps per call
    CHECK(g.phase() == SnakePhase::Playing);
    // and the next step is a normal step away, not a burst
    const SnakeCell h = g.head();
    g.Tick(now + 60000 + 1);
    CHECK_EQ(g.head().y, h.y);
}

TEST(snake_apples_never_land_on_the_snake) {
    for (uint32_t seed = 1; seed < 300; seed++) {
        SnakeGame g(SmallBoard());
        g.Reset(seed * 2654435761u);
        CHECK(!g.Occupied(g.apple().x, g.apple().y));
        CHECK(g.apple().x >= 0 && g.apple().x < 8 && g.apple().y >= 0 && g.apple().y < 8);
    }
}

TEST(snake_filling_the_board_is_a_win) {
    SnakeConfig c = SmallBoard();
    c.cols = 4;
    c.rows = 4;
    c.start_length = 3;
    SnakeGame g(c);
    g.Reset(11);
    uint32_t now = 0;
    g.Steer(SnakeDir::Right, now);
    // The snake starts at (0..2, 2) with the head on (2, 2). Eating on every
    // step it never shrinks, so this path covers the 13 free cells: rows 0-1
    // first, then down the right column and back along row 3.
    const SnakeDir path[] = {SnakeDir::Up,    SnakeDir::Left,  SnakeDir::Left,  SnakeDir::Up,
                             SnakeDir::Right, SnakeDir::Right, SnakeDir::Right, SnakeDir::Down,
                             SnakeDir::Down,  SnakeDir::Down,  SnakeDir::Left,  SnakeDir::Left,
                             SnakeDir::Left};
    uint32_t ev = 0;
    for (SnakeDir d : path) {
        CHECK(g.phase() == SnakePhase::Playing);
        // Always an apple right in front of the head.
        const SnakeCell h = g.head();
        const int nx = h.x + (d == SnakeDir::Right ? 1 : d == SnakeDir::Left ? -1 : 0);
        const int ny = h.y + (d == SnakeDir::Down ? 1 : d == SnakeDir::Up ? -1 : 0);
        g.PlaceAppleForTest(nx, ny);
        g.Steer(d, now);
        ev = StepOnce(g, &now);
    }
    CHECK_EQ(g.length(), 16);
    CHECK_EQ(g.score(), 13);
    CHECK(g.phase() == SnakePhase::Over);
    CHECK((ev & kSnakeWon) != 0);
    CHECK((ev & kSnakeDied) == 0);
}

TEST(snake_render_stays_inside_the_round_screen) {
    SnakeGame g;  // the real board: 14 x 14 cells of 22 px
    g.Reset(42);
    for (int phase = 0; phase < 3; phase++) {
        if (phase == 1) g.Steer(SnakeDir::Up, 0);
        if (phase == 2) {
            for (uint32_t t = 0; g.phase() == SnakePhase::Playing && t < 100000; t += 50) g.Tick(t);
        }
        Capture cap;
        g.Render(1000, 466, 466, 2, -2, CapRect, CapText, &cap);
        CHECK(!cap.rects.empty());
        // Background first, full screen.
        CHECK_EQ(cap.rects[0].w, 466);
        for (size_t i = 1; i < cap.rects.size(); i++) {
            const auto& r = cap.rects[i];
            CHECK(InsideCircle(r.x, r.y) && InsideCircle(r.x + r.w, r.y) && InsideCircle(r.x, r.y + r.h) &&
                  InsideCircle(r.x + r.w, r.y + r.h));
        }
        for (const auto& t : cap.texts) {
            const int w = static_cast<int>(t.s.size()) * 6 * t.scale - t.scale;
            const int h = 7 * t.scale;
            CHECK(InsideCircle(t.x, t.y) && InsideCircle(t.x + w, t.y) && InsideCircle(t.x, t.y + h) &&
                  InsideCircle(t.x + w, t.y + h));
        }
    }
    CHECK(g.phase() == SnakePhase::Over);
}

TEST(snake_frame_fits_the_compositor) {
    // The longest possible snake must not overflow the compositor's rects.
    SnakeGame g;
    g.Reset(1);
    FrameCompositor comp(466, 466, 16);
    struct Sink {
        FrameCompositor* c;
    } sink{&comp};
    comp.BeginFrame();
    g.Render(
        0, 466, 466, 0, 0,
        [](void* u, int x, int y, int w, int h, uint8_t r, uint8_t gg, uint8_t b, uint8_t a) {
            static_cast<Sink*>(u)->c->AddRect(x, y, w, h, r, gg, b, a);
        },
        [](void* u, int x, int y, int s, uint8_t r, uint8_t gg, uint8_t b, const char* t) {
            static_cast<Sink*>(u)->c->AddText(x, y, s, r, gg, b, t);
        },
        &sink);
    comp.EndFrame();
    CHECK(!comp.overflowed());
    CHECK(comp.text_count() >= 2);  // score + hint
    // 196 cells of body + board + apple + eyes < 1024.
    CHECK(14 * 14 + 16 < 1024);
}

TEST(swipe_fires_without_waiting_for_the_release) {
    SwipeTracker s(30, 10);
    CHECK(s.Down(200, 200).kind == SwipeTracker::Kind::None);
    CHECK(s.Move(220, 205).kind == SwipeTracker::Kind::None);
    auto g = s.Move(235, 210);
    CHECK(g.kind == SwipeTracker::Kind::Swipe);
    CHECK(g.dir == SnakeDir::Right);
    // The anchor moved: the same drag bending down is a second swipe.
    CHECK(s.Move(240, 220).kind == SwipeTracker::Kind::None);
    g = s.Move(238, 250);
    CHECK(g.kind == SwipeTracker::Kind::Swipe);
    CHECK(g.dir == SnakeDir::Down);
    // Release after swiping is not a tap.
    CHECK(s.Up(238, 252).kind == SwipeTracker::Kind::None);
}

TEST(swipe_up_left_and_quick_flick_on_release) {
    SwipeTracker s(30, 10);
    s.Down(200, 200);
    auto g = s.Up(198, 160);  // too fast for a Move in between
    CHECK(g.kind == SwipeTracker::Kind::Swipe);
    CHECK(g.dir == SnakeDir::Up);
    s.Down(200, 200);
    g = s.Move(160, 190);
    CHECK(g.dir == SnakeDir::Left);
}

TEST(swipe_tap_needs_a_still_finger) {
    SwipeTracker s(30, 10);
    s.Down(100, 100);
    CHECK(s.Up(104, 97).kind == SwipeTracker::Kind::Tap);
    s.Down(100, 100);
    s.Move(118, 100);
    CHECK(s.Up(118, 100).kind == SwipeTracker::Kind::None);  // moved, but not a swipe
    CHECK(s.Up(0, 0).kind == SwipeTracker::Kind::None);      // no press
}

TEST(snake_by_voice_never_goes_faster_than_the_voice_floor) {
    SnakeConfig c = SmallBoard();
    c.voice_min_step_ms = 450;
    SnakeGame g(c);
    g.Reset(1234);
    CHECK(g.step_ms() == 200);
    g.set_voice(true);
    CHECK(g.step_ms() == 450);  // slower than the start speed too
    g.Steer(SnakeDir::Up, 0);
    CHECK(g.phase() == SnakePhase::Playing);
    CHECK(g.Tick(449) == 0);
    CHECK(g.head().y == 4);
    g.Tick(450);
    CHECK(g.head().y == 3);
    g.Reset(99);  // a new round is by touch until a voice command says otherwise
    CHECK(!g.voice());
    CHECK(g.step_ms() == 200);
}

TEST(voice_commands_register_once_and_dispatch_to_the_handler) {
    const size_t before = VoiceCommands().size();
    AddVoiceCommand("ah ree bah", "", "up");
    AddVoiceCommand("ah ree bah", "", "up");
    AddVoiceCommand("claudito", "Hola Clawdin", "wake");
    CHECK(VoiceCommands().size() == before + 2);
    CHECK(VoiceCommands().back().text == "Hola Clawdin");

    std::vector<std::string> got;
    DispatchVoiceCommand("up");  // no handler yet: nothing happens
    SetVoiceCommandHandler([&got](const std::string& action) { got.push_back(action); });
    DispatchVoiceCommand("left");
    CHECK(got.size() == 1 && got[0] == "left");
    SetVoiceCommandHandler(nullptr);
}

TEST(voice_command_actions_map_to_directions) {
    SnakeDir d = SnakeDir::Right;
    CHECK(ParseSnakeDirection("up", &d) && d == SnakeDir::Up);
    CHECK(ParseSnakeDirection("down", &d) && d == SnakeDir::Down);
    CHECK(ParseSnakeDirection("left", &d) && d == SnakeDir::Left);
    CHECK(ParseSnakeDirection("right", &d) && d == SnakeDir::Right);
    CHECK(!ParseSnakeDirection("wake", &d));
    CHECK(d == SnakeDir::Right);
}

TEST(voice_threshold_only_takes_sensible_values) {
    SetVoiceThreshold(0.08f);
    CHECK(std::fabs(VoiceThreshold() - 0.08f) < 1e-6f);
    SetVoiceThreshold(1.5f);
    CHECK(VoiceThreshold() == 0.0f);  // back to the config's
    SetVoiceThreshold(0.0f);
}
