#include "snake_game.h"

#include <cstdio>
#include <cstdlib>

namespace clawdin {

namespace {

// Clawd's coral, a lighter head, apple red, the board's border and the text.
constexpr uint8_t kBodyR = 0xD9, kBodyG = 0x77, kBodyB = 0x57;
constexpr uint8_t kHeadR = 0xF0, kHeadG = 0x95, kHeadB = 0x72;
constexpr uint8_t kAppleR = 0xE5, kAppleG = 0x48, kAppleB = 0x4D;
constexpr uint8_t kLeafR = 0x5B, kLeafG = 0xB9, kLeafB = 0x6B;
constexpr uint8_t kEdgeR = 0x5A, kEdgeG = 0x34, kEdgeB = 0x28;
constexpr uint8_t kTextR = 0xF0, kTextG = 0xEE, kTextB = 0xE6;
constexpr uint32_t kAteFlashMs = 220;

int Dx(SnakeDir d) { return d == SnakeDir::Right ? 1 : (d == SnakeDir::Left ? -1 : 0); }
int Dy(SnakeDir d) { return d == SnakeDir::Down ? 1 : (d == SnakeDir::Up ? -1 : 0); }

bool Opposite(SnakeDir a, SnakeDir b) { return Dx(a) == -Dx(b) && Dy(a) == -Dy(b); }

// Text centered on x = cx (the font advances 6 px per glyph at scale 1).
int CenteredX(int cx, const char* s, int scale) {
    int n = 0;
    while (s[n] != '\0') n++;
    const int width = n * 6 * scale - scale;
    return cx - width / 2;
}

}  // namespace

SnakeGame::SnakeGame(const SnakeConfig& config) : cfg_(config) {
    if (cfg_.cols < 4) cfg_.cols = 4;
    if (cfg_.rows < 4) cfg_.rows = 4;
    if (cfg_.cols * cfg_.rows > kMaxCells) {
        cfg_.cols = 32;
        cfg_.rows = 32;
    }
    if (cfg_.start_length < 1) cfg_.start_length = 1;
    if (cfg_.start_length > cfg_.cols - 1) cfg_.start_length = cfg_.cols - 1;
    Reset(1);
}

uint32_t SnakeGame::Random() {
    // xorshift32: small, deterministic for the tests, seeded with esp_random().
    uint32_t x = rng_;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_ = x;
    return x;
}

void SnakeGame::SetOccupied(int x, int y, bool on) { occupied_[y * cfg_.cols + x] = on ? 1 : 0; }

bool SnakeGame::Occupied(int x, int y) const {
    if (x < 0 || y < 0 || x >= cfg_.cols || y >= cfg_.rows) return false;
    return occupied_[y * cfg_.cols + x] != 0;
}

SnakeCell SnakeGame::Segment(int i) const {
    if (length_ == 0) return SnakeCell{0, 0};
    if (i < 0) i = 0;
    if (i >= length_) i = length_ - 1;
    return body_[(head_ - i + kMaxCells) % kMaxCells];
}

void SnakeGame::Reset(uint32_t seed) {
    rng_ = seed != 0 ? seed : 0x9E3779B9u;
    for (int i = 0; i < kMaxCells; i++) occupied_[i] = 0;
    // Horizontal, in the middle row, heading right; the tail on the left.
    const int y = cfg_.rows / 2;
    const int x0 = (cfg_.cols - cfg_.start_length) / 2;
    length_ = 0;
    head_ = -1;
    for (int i = 0; i < cfg_.start_length; i++) {
        head_ = (head_ + 1) % kMaxCells;
        body_[head_] = SnakeCell{static_cast<int8_t>(x0 + i), static_cast<int8_t>(y)};
        SetOccupied(x0 + i, y, true);
        length_++;
    }
    dir_ = SnakeDir::Right;
    queued_count_ = 0;
    score_ = 0;
    phase_ = SnakePhase::Ready;
    has_time_ = false;
    over_since_ = 0;
    ate_at_ms_ = 0;
    voice_ = false;
    PlaceApple();
}

void SnakeGame::PlaceApple() {
    const int free_cells = cfg_.cols * cfg_.rows - length_;
    if (free_cells <= 0) return;
    // Pick the k-th free cell: uniform, and it never loops forever.
    int k = static_cast<int>(Random() % static_cast<uint32_t>(free_cells));
    for (int y = 0; y < cfg_.rows; y++) {
        for (int x = 0; x < cfg_.cols; x++) {
            if (Occupied(x, y)) continue;
            if (k-- == 0) {
                apple_ = SnakeCell{static_cast<int8_t>(x), static_cast<int8_t>(y)};
                return;
            }
        }
    }
}

uint32_t SnakeGame::step_ms() const {
    const uint32_t faster = static_cast<uint32_t>(score_) * cfg_.speedup_ms;
    const uint32_t step =
        faster >= cfg_.start_step_ms - cfg_.min_step_ms ? cfg_.min_step_ms : cfg_.start_step_ms - faster;
    return voice_ && step < cfg_.voice_min_step_ms ? cfg_.voice_min_step_ms : step;
}

void SnakeGame::Steer(SnakeDir dir, uint32_t now) {
    if (phase_ == SnakePhase::Over) return;
    if (phase_ == SnakePhase::Ready) {
        // The first swipe starts the round. Starting backwards into the
        // body would be instant death: keep going right instead.
        dir_ = Opposite(dir, dir_) ? dir_ : dir;
        queued_count_ = 0;
        phase_ = SnakePhase::Playing;
        next_step_ms_ = now + step_ms();
        has_time_ = true;
        return;
    }
    const SnakeDir last = queued_count_ > 0 ? queued_[queued_count_ - 1] : dir_;
    if (dir == last || Opposite(dir, last)) return;
    if (queued_count_ < 2) {
        queued_[queued_count_++] = dir;
    } else {
        queued_[1] = dir;  // keep the newest intent
    }
}

void SnakeGame::Step(uint32_t* events, uint32_t now) {
    if (queued_count_ > 0) {
        dir_ = queued_[0];
        queued_[0] = queued_[1];
        queued_count_--;
    }
    const SnakeCell h = Segment(0);
    const int nx = h.x + Dx(dir_);
    const int ny = h.y + Dy(dir_);
    const bool eats = nx == apple_.x && ny == apple_.y;
    const SnakeCell tail = Segment(length_ - 1);

    const bool wall = nx < 0 || ny < 0 || nx >= cfg_.cols || ny >= cfg_.rows;
    // Moving into the cell the tail is leaving is fine (unless it grows).
    const bool into_tail = !eats && nx == tail.x && ny == tail.y;
    if (wall || (Occupied(nx, ny) && !into_tail)) {
        phase_ = SnakePhase::Over;
        over_since_ = now;
        if (score_ > best_) best_ = score_;
        *events |= kSnakeDied;
        return;
    }

    if (!eats) {
        SetOccupied(tail.x, tail.y, false);
        length_--;
    }
    head_ = (head_ + 1) % kMaxCells;
    body_[head_] = SnakeCell{static_cast<int8_t>(nx), static_cast<int8_t>(ny)};
    SetOccupied(nx, ny, true);
    length_++;

    if (eats) {
        score_++;
        ate_at_ms_ = now;
        *events |= kSnakeAte;
        if (length_ >= cfg_.cols * cfg_.rows) {
            phase_ = SnakePhase::Over;
            over_since_ = now;
            if (score_ > best_) best_ = score_;
            *events |= kSnakeWon;
            return;
        }
        PlaceApple();
    }
}

uint32_t SnakeGame::Tick(uint32_t now) {
    uint32_t events = 0;
    if (phase_ != SnakePhase::Playing || !has_time_) return events;
    // At most a few steps per call: a long stall (the task was busy) must
    // not teleport the snake across the board.
    for (int guard = 0; guard < 4 && phase_ == SnakePhase::Playing; guard++) {
        if (static_cast<int32_t>(now - next_step_ms_) < 0) break;
        Step(&events, now);
        next_step_ms_ += step_ms();
    }
    if (phase_ == SnakePhase::Playing && static_cast<int32_t>(now - next_step_ms_) > 0) {
        next_step_ms_ = now + step_ms();  // dropped the backlog
    }
    return events;
}

void SnakeGame::Render(uint32_t now, int screen_w, int screen_h, int dx, int dy, RectFn rect, TextFn text,
                       void* user) const {
    rect(user, 0, 0, screen_w, screen_h, 0, 0, 0, 255);  // black, like the face

    const int c = cfg_.cell;
    const int bx = cfg_.origin_x + dx;
    const int by = cfg_.origin_y + dy;
    const int bw = cfg_.cols * c;
    const int bh = cfg_.rows * c;

    // The board: a thin dark-coral frame.
    rect(user, bx - 4, by - 4, bw + 8, 2, kEdgeR, kEdgeG, kEdgeB, 255);
    rect(user, bx - 4, by + bh + 2, bw + 8, 2, kEdgeR, kEdgeG, kEdgeB, 255);
    rect(user, bx - 4, by - 2, 2, bh + 4, kEdgeR, kEdgeG, kEdgeB, 255);
    rect(user, bx + bw + 2, by - 2, 2, bh + 4, kEdgeR, kEdgeG, kEdgeB, 255);

    // The apple, with a leaf. It pulses a little.
    const int pulse = ((now / 300) % 2 == 0) ? 0 : 1;
    rect(user, bx + apple_.x * c + 4 - pulse, by + apple_.y * c + 6 - pulse, c - 8 + 2 * pulse,
         c - 8 + 2 * pulse, kAppleR, kAppleG, kAppleB, 255);
    rect(user, bx + apple_.x * c + c / 2, by + apple_.y * c + 2, 4, 4, kLeafR, kLeafG, kLeafB, 255);

    // The body, tail to head, with a 2 px gap between cells so it reads as
    // segments; the head is lighter and wider for a moment after eating.
    const bool flash = ate_at_ms_ != 0 && now - ate_at_ms_ < kAteFlashMs;
    for (int i = length_ - 1; i >= 0; i--) {
        const SnakeCell s = Segment(i);
        const int x = bx + s.x * c;
        const int y = by + s.y * c;
        if (i == 0) {
            const int grow = flash ? 1 : 0;
            rect(user, x + 1 - grow, y + 1 - grow, c - 2 + 2 * grow, c - 2 + 2 * grow, kHeadR, kHeadG, kHeadB,
                 255);
        } else {
            rect(user, x + 2, y + 2, c - 4, c - 4, kBodyR, kBodyG, kBodyB, 255);
        }
    }

    // Eyes on the head, looking where it goes (Clawd's square black eyes).
    {
        const SnakeCell h = Segment(0);
        const int x = bx + h.x * c;
        const int y = by + h.y * c;
        const int e = 4;
        const bool dead = phase_ == SnakePhase::Over && length_ < cfg_.cols * cfg_.rows;
        int ex1, ey1, ex2, ey2;
        switch (dir_) {
            case SnakeDir::Up:    ex1 = x + 5;         ey1 = y + 5;         ex2 = x + c - 5 - e; ey2 = y + 5; break;
            case SnakeDir::Down:  ex1 = x + 5;         ey1 = y + c - 5 - e; ex2 = x + c - 5 - e; ey2 = ey1; break;
            case SnakeDir::Left:  ex1 = x + 5;         ey1 = y + 5;         ex2 = x + 5;         ey2 = y + c - 5 - e; break;
            case SnakeDir::Right:
            default:              ex1 = x + c - 5 - e; ey1 = y + 5;         ex2 = ex1;           ey2 = y + c - 5 - e; break;
        }
        if (dead) {
            // Flat "- -" eyes.
            const bool horiz = dir_ == SnakeDir::Up || dir_ == SnakeDir::Down;
            rect(user, ex1 - (horiz ? 1 : 0), ey1 + (horiz ? 1 : 0), horiz ? e + 2 : 2, horiz ? 2 : e + 2, 0, 0, 0, 255);
            rect(user, ex2 - (horiz ? 1 : 0), ey2 + (horiz ? 1 : 0), horiz ? e + 2 : 2, horiz ? 2 : e + 2, 0, 0, 0, 255);
        } else {
            rect(user, ex1, ey1, e, e, 0, 0, 0, 255);
            rect(user, ex2, ey2, e, e, 0, 0, 0, 255);
        }
    }

    // Score above the board; messages below it (inside the circle).
    const int cx = screen_w / 2 + dx;
    char buf[24];
    std::snprintf(buf, sizeof(buf), "%d", score_);
    text(user, CenteredX(cx, buf, 3), by - 34, 3, kTextR, kTextG, kTextB, buf);

    const int msg_y = by + bh + 14;
    if (phase_ == SnakePhase::Ready) {
        const char* hint = "DESLIZA PARA ARRANCAR";
        text(user, CenteredX(cx, hint, 2), msg_y, 2, kTextR, kTextG, kTextB, hint);
    } else if (phase_ == SnakePhase::Over) {
        if (length_ >= cfg_.cols * cfg_.rows) {
            const char* won = "GANASTE!";
            text(user, CenteredX(cx, won, 2), msg_y, 2, kHeadR, kHeadG, kHeadB, won);
        } else {
            std::snprintf(buf, sizeof(buf), "RECORD %d", best_);
            text(user, CenteredX(cx, buf, 2), msg_y, 2, kTextR, kTextG, kTextB, buf);
        }
        // Centered over the board, with a dark box behind it.
        const char* over = "TOCA PARA OTRA";
        const int ow = 14 * 6 * 2;
        const int oy = by + bh / 2 - 7;
        rect(user, cx - ow / 2 - 8, oy - 8, ow + 16, 30, 0, 0, 0, 200);
        text(user, CenteredX(cx, over, 2), oy, 2, kTextR, kTextG, kTextB, over);
    }
}

// ---------------------------------------------------------------------------

SwipeTracker::Gesture SwipeTracker::Down(int x, int y) {
    down_ = true;
    swiped_ = false;
    anchor_x_ = start_x_ = x;
    anchor_y_ = start_y_ = y;
    return Gesture{};
}

SwipeTracker::Gesture SwipeTracker::Check(int x, int y) {
    const int ddx = x - anchor_x_;
    const int ddy = y - anchor_y_;
    const int ax = std::abs(ddx);
    const int ay = std::abs(ddy);
    if (ax < threshold_ && ay < threshold_) return Gesture{};
    Gesture g;
    g.kind = Kind::Swipe;
    if (ax >= ay) {
        g.dir = ddx > 0 ? SnakeDir::Right : SnakeDir::Left;
    } else {
        g.dir = ddy > 0 ? SnakeDir::Down : SnakeDir::Up;
    }
    anchor_x_ = x;
    anchor_y_ = y;
    swiped_ = true;
    return g;
}

SwipeTracker::Gesture SwipeTracker::Move(int x, int y) {
    if (!down_) return Down(x, y);
    return Check(x, y);
}

SwipeTracker::Gesture SwipeTracker::Up(int x, int y) {
    if (!down_) return Gesture{};
    down_ = false;
    Gesture g = Check(x, y);
    if (g.kind != Kind::None) return g;
    if (!swiped_ && std::abs(x - start_x_) <= slop_ && std::abs(y - start_y_) <= slop_) {
        g.kind = Kind::Tap;
    }
    return g;
}

}  // namespace clawdin
