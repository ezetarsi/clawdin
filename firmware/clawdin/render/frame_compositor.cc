#include "frame_compositor.h"

#include <cmath>
#include <cstring>

#include "pixel_font.h"

namespace clawdin {

namespace {

constexpr uint32_t kFnvOffset = 2166136261u;
constexpr uint32_t kFnvPrime = 16777619u;
constexpr uint8_t kKindContent = 0;
constexpr uint8_t kKindBackground = 1;
constexpr uint8_t kKindOverlay = 2;

inline uint32_t HashByte(uint32_t h, uint8_t v) { return (h ^ v) * kFnvPrime; }

inline uint32_t Hash16(uint32_t h, int v) {
    h = HashByte(h, static_cast<uint8_t>(v & 0xFF));
    return HashByte(h, static_cast<uint8_t>((v >> 8) & 0xFF));
}

inline int Min(int a, int b) { return a < b ? a : b; }
inline int Max(int a, int b) { return a > b ? a : b; }

inline uint16_t Swap16(uint16_t v) { return static_cast<uint16_t>((v >> 8) | (v << 8)); }

}  // namespace

FrameCompositor::FrameCompositor(int width, int height, int band_rows, size_t max_rects,
                                 size_t max_text_runs)
    : width_(width),
      height_(height),
      band_rows_(band_rows < 2 ? 2 : (band_rows & ~1)),
      max_rects_(max_rects),
      max_text_(max_text_runs) {
    band_count_ = (height_ + band_rows_ - 1) / band_rows_;
    rects_.reserve(max_rects_);
    rect_kind_.reserve(max_rects_);
    texts_.reserve(max_text_);
    hash_.assign(band_count_, 0);
    prev_hash_.assign(band_count_, 0);
    span0_.assign(band_count_, 0);
    span1_.assign(band_count_, 0);
    prev_span0_.assign(band_count_, 0);
    prev_span1_.assign(band_count_, 0);
    dirty0_.assign(band_count_, 0);
    dirty1_.assign(band_count_, 0);
}

uint16_t FrameCompositor::Pack565(uint8_t r, uint8_t g, uint8_t b) {
    return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

void FrameCompositor::Unpack565(uint16_t c, uint8_t* r, uint8_t* g, uint8_t* b) {
    const uint8_t r5 = (c >> 11) & 0x1F;
    const uint8_t g6 = (c >> 5) & 0x3F;
    const uint8_t b5 = c & 0x1F;
    *r = static_cast<uint8_t>((r5 << 3) | (r5 >> 2));
    *g = static_cast<uint8_t>((g6 << 2) | (g6 >> 4));
    *b = static_cast<uint8_t>((b5 << 3) | (b5 >> 2));
}

uint16_t FrameCompositor::Blend565(uint16_t dst, uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
    if (a == 255) return Pack565(r, g, b);
    if (a == 0) return dst;
    uint8_t dr, dg, db;
    Unpack565(dst, &dr, &dg, &db);
    const unsigned ia = 255u - a;
    const uint8_t or_ = static_cast<uint8_t>((r * a + dr * ia + 127u) / 255u);
    const uint8_t og = static_cast<uint8_t>((g * a + dg * ia + 127u) / 255u);
    const uint8_t ob = static_cast<uint8_t>((b * a + db * ia + 127u) / 255u);
    return Pack565(or_, og, ob);
}

void FrameCompositor::BeginFrame() {
    rects_.clear();
    rect_kind_.clear();
    texts_.clear();
    overflowed_ = false;
}

void FrameCompositor::AddRect(int x, int y, int w, int h, uint8_t r, uint8_t g, uint8_t b,
                              uint8_t a) {
    if (w <= 0 || h <= 0 || a == 0) {
        return;
    }
    if (rects_.size() >= max_rects_) {
        overflowed_ = true;
        return;
    }
    // Clip to the screen right away (keeps int16 safe and the hashes stable).
    int x0 = Max(x, 0);
    int y0 = Max(y, 0);
    int x1 = Min(x + w, width_);
    int y1 = Min(y + h, height_);
    if (x1 <= x0 || y1 <= y0) {
        return;
    }
    RectOp op;
    op.x = static_cast<int16_t>(x0);
    op.y = static_cast<int16_t>(y0);
    op.w = static_cast<int16_t>(x1 - x0);
    op.h = static_cast<int16_t>(y1 - y0);
    op.r = r;
    op.g = g;
    op.b = b;
    op.a = a;
    rects_.push_back(op);
    rect_kind_.push_back(kKindContent);
}

void FrameCompositor::AddRectThunk(void* user, int x, int y, int w, int h, uint8_t r, uint8_t g,
                                   uint8_t b, uint8_t a) {
    static_cast<FrameCompositor*>(user)->AddRect(x, y, w, h, r, g, b, a);
}

bool FrameCompositor::AddText(int x, int y, int scale, uint8_t r, uint8_t g, uint8_t b,
                              const char* ascii) {
    if (ascii == nullptr || ascii[0] == '\0' || scale <= 0) {
        return false;
    }
    if (texts_.size() >= max_text_) {
        overflowed_ = true;
        return false;
    }
    TextRun t;
    std::memset(&t, 0, sizeof(t));
    t.x = static_cast<int16_t>(x);
    t.y = static_cast<int16_t>(y);
    t.scale = static_cast<uint8_t>(scale);
    t.r = r;
    t.g = g;
    t.b = b;
    size_t n = std::strlen(ascii);
    if (n > sizeof(t.text) - 1) n = sizeof(t.text) - 1;
    std::memcpy(t.text, ascii, n);
    t.len = static_cast<uint8_t>(n);
    texts_.push_back(t);
    return true;
}

void FrameCompositor::TextBounds(const TextRun& t, int* x0, int* y0, int* x1, int* y1) const {
    const int adv = (font::kGlyphW + 1) * t.scale;
    *x0 = Max(t.x, 0);
    *y0 = Max(t.y, 0);
    *x1 = Min(t.x + t.len * adv - t.scale, width_);
    *y1 = Min(t.y + font::kGlyphH * t.scale, height_);
}

void FrameCompositor::EndFrame() {
    // Classify full-screen rects.
    bg565_ = 0;
    uint32_t global = kFnvOffset;
    for (size_t i = 0; i < rects_.size(); i++) {
        const RectOp& op = rects_[i];
        const bool full = op.x == 0 && op.y == 0 && op.w == width_ && op.h == height_;
        if (!full) {
            continue;
        }
        if (i == 0 && op.a == 255) {
            rect_kind_[i] = kKindBackground;
            bg565_ = Pack565(op.r, op.g, op.b);
        } else {
            rect_kind_[i] = kKindOverlay;
            global = HashByte(global, 0xEE);
            global = HashByte(global, op.r);
            global = HashByte(global, op.g);
            global = HashByte(global, op.b);
            global = HashByte(global, op.a);
        }
    }
    global = Hash16(global, bg565_);
    global_sig_ = global;

    // Per band content hashes and spans.
    for (int band = 0; band < band_count_; band++) {
        hash_[band] = kFnvOffset;
        span0_[band] = static_cast<int16_t>(width_);
        span1_[band] = 0;
    }
    for (size_t i = 0; i < rects_.size(); i++) {
        if (rect_kind_[i] != kKindContent) continue;
        const RectOp& op = rects_[i];
        const int y0 = op.y;
        const int y1 = op.y + op.h;
        const int first = y0 / band_rows_;
        const int last = (y1 - 1) / band_rows_;
        for (int band = first; band <= last && band < band_count_; band++) {
            const int by0 = Max(y0, band * band_rows_);
            const int by1 = Min(y1, (band + 1) * band_rows_);
            uint32_t h = hash_[band];
            h = HashByte(h, 0x5A);
            h = Hash16(h, op.x);
            h = Hash16(h, by0);
            h = Hash16(h, op.w);
            h = Hash16(h, by1 - by0);
            h = HashByte(h, op.r);
            h = HashByte(h, op.g);
            h = HashByte(h, op.b);
            h = HashByte(h, op.a);
            hash_[band] = h;
            span0_[band] = static_cast<int16_t>(Min(span0_[band], op.x));
            span1_[band] = static_cast<int16_t>(Max(span1_[band], op.x + op.w));
        }
    }
    for (const TextRun& t : texts_) {
        int x0, y0, x1, y1;
        TextBounds(t, &x0, &y0, &x1, &y1);
        if (x1 <= x0 || y1 <= y0) continue;
        const int first = y0 / band_rows_;
        const int last = (y1 - 1) / band_rows_;
        for (int band = first; band <= last && band < band_count_; band++) {
            uint32_t h = hash_[band];
            h = HashByte(h, 0x7E);
            h = Hash16(h, t.x);
            h = Hash16(h, t.y);
            h = HashByte(h, t.scale);
            h = HashByte(h, t.r);
            h = HashByte(h, t.g);
            h = HashByte(h, t.b);
            for (int k = 0; k < t.len; k++) h = HashByte(h, static_cast<uint8_t>(t.text[k]));
            hash_[band] = h;
            span0_[band] = static_cast<int16_t>(Min(span0_[band], x0));
            span1_[band] = static_cast<int16_t>(Max(span1_[band], x1));
        }
    }

    const bool full = first_frame_ || force_full_ || global_sig_ != prev_global_sig_;
    last_full_ = full;
    for (int band = 0; band < band_count_; band++) {
        int d0 = 0;
        int d1 = 0;
        if (full) {
            d0 = 0;
            d1 = width_;
        } else if (hash_[band] != prev_hash_[band]) {
            d0 = width_;
            d1 = 0;
            if (span1_[band] > span0_[band]) {
                d0 = Min(d0, span0_[band]);
                d1 = Max(d1, span1_[band]);
            }
            if (prev_span1_[band] > prev_span0_[band]) {
                d0 = Min(d0, prev_span0_[band]);
                d1 = Max(d1, prev_span1_[band]);
            }
            if (d1 <= d0) {
                d0 = d1 = 0;
            } else {
                d0 &= ~1;                    // even start
                d1 = Min((d1 + 1) & ~1, width_);  // even end (exclusive)
            }
        }
        dirty0_[band] = static_cast<int16_t>(d0);
        dirty1_[band] = static_cast<int16_t>(d1);
    }

    prev_hash_ = hash_;
    prev_span0_ = span0_;
    prev_span1_ = span1_;
    prev_global_sig_ = global_sig_;
    first_frame_ = false;
    force_full_ = false;
}

bool FrameCompositor::BandDirty(int band, int* x0, int* x1, int* y0, int* y1) const {
    if (band < 0 || band >= band_count_) return false;
    if (dirty1_[band] <= dirty0_[band]) return false;
    if (x0) *x0 = dirty0_[band];
    if (x1) *x1 = dirty1_[band];
    if (y0) *y0 = band * band_rows_;
    if (y1) *y1 = Min((band + 1) * band_rows_, height_);
    return true;
}

int FrameCompositor::DirtyBandCount() const {
    int n = 0;
    for (int band = 0; band < band_count_; band++) {
        if (dirty1_[band] > dirty0_[band]) n++;
    }
    return n;
}

size_t FrameCompositor::DirtyPixelCount() const {
    size_t n = 0;
    for (int band = 0; band < band_count_; band++) {
        int x0, x1, y0, y1;
        if (BandDirty(band, &x0, &x1, &y0, &y1)) {
            n += static_cast<size_t>(x1 - x0) * static_cast<size_t>(y1 - y0);
        }
    }
    return n;
}

void FrameCompositor::RasterizeBand(int band, int x0, int x1, uint16_t* out, bool swap_bytes) const {
    const int y0 = band * band_rows_;
    const int y1 = Min(y0 + band_rows_, height_);
    const int w = x1 - x0;
    const int rows = y1 - y0;
    if (w <= 0 || rows <= 0 || out == nullptr) return;

    const size_t total = static_cast<size_t>(w) * static_cast<size_t>(rows);
    for (size_t i = 0; i < total; i++) out[i] = bg565_;

    for (size_t i = 0; i < rects_.size(); i++) {
        if (rect_kind_[i] == kKindBackground) continue;
        const RectOp& op = rects_[i];
        const int cx0 = Max(op.x, x0);
        const int cx1 = Min(op.x + op.w, x1);
        const int cy0 = Max(op.y, y0);
        const int cy1 = Min(op.y + op.h, y1);
        if (cx1 <= cx0 || cy1 <= cy0) continue;
        if (op.a == 255) {
            const uint16_t c = Pack565(op.r, op.g, op.b);
            for (int yy = cy0; yy < cy1; yy++) {
                uint16_t* row = out + static_cast<size_t>(yy - y0) * w;
                for (int xx = cx0; xx < cx1; xx++) row[xx - x0] = c;
            }
        } else {
            for (int yy = cy0; yy < cy1; yy++) {
                uint16_t* row = out + static_cast<size_t>(yy - y0) * w;
                for (int xx = cx0; xx < cx1; xx++) {
                    row[xx - x0] = Blend565(row[xx - x0], op.r, op.g, op.b, op.a);
                }
            }
        }
    }

    for (const TextRun& t : texts_) {
        const int s = t.scale;
        if (t.y >= y1 || t.y + font::kGlyphH * s <= y0) continue;
        const uint16_t c = Pack565(t.r, t.g, t.b);
        const int adv = (font::kGlyphW + 1) * s;
        for (int k = 0; k < t.len; k++) {
            const int gx = t.x + k * adv;
            if (gx >= x1 || gx + font::kGlyphW * s <= x0) continue;
            const uint8_t* glyph = font::Glyph(t.text[k]);
            for (int gr = 0; gr < font::kGlyphH; gr++) {
                const int py0 = Max(t.y + gr * s, y0);
                const int py1 = Min(t.y + (gr + 1) * s, y1);
                if (py1 <= py0) continue;
                for (int gc = 0; gc < font::kGlyphW; gc++) {
                    if (!(glyph[gr] & (0x10 >> gc))) continue;
                    const int px0 = Max(gx + gc * s, x0);
                    const int px1 = Min(gx + (gc + 1) * s, x1);
                    for (int yy = py0; yy < py1; yy++) {
                        uint16_t* row = out + static_cast<size_t>(yy - y0) * w;
                        for (int xx = px0; xx < px1; xx++) row[xx - x0] = c;
                    }
                }
            }
        }
    }

    if (swap_bytes) {
        for (size_t i = 0; i < total; i++) out[i] = Swap16(out[i]);
    }
}

void FrameCompositor::RasterizeFull(uint16_t* out, bool swap_bytes) const {
    for (int band = 0; band < band_count_; band++) {
        const int y0 = band * band_rows_;
        RasterizeBand(band, 0, width_, out + static_cast<size_t>(y0) * width_, swap_bytes);
    }
}

// ---------------------------------------------------------------------------

int AddBanner(FrameCompositor* comp, const char* ascii, const BannerStyle& style) {
    if (comp == nullptr || ascii == nullptr || ascii[0] == '\0' || style.max_lines <= 0) {
        return 0;
    }
    // Fixed buffers only: this runs every frame while a banner is visible.
    constexpr int kMaxLineChars = static_cast<int>(sizeof(TextRun::text)) - 1;  // 47
    const int size = comp->width() < comp->height() ? comp->width() : comp->height();
    const float radius = size / 2.0f;
    const int glyph_h = font::kGlyphH * style.scale;
    const int adv = (font::kGlyphW + 1) * style.scale;
    const int line_step = glyph_h + style.line_gap;

    const size_t len = std::strlen(ascii);
    size_t pos = 0;
    int lines = 0;
    char line[kMaxLineChars + 1];
    while (pos < len && lines < style.max_lines) {
        while (pos < len && ascii[pos] == ' ') pos++;
        if (pos >= len) break;

        const int y = style.y_top + lines * line_step;
        // Usable chord at the edge of the line that is farthest from the center.
        const float d = std::fmax(std::fabs(y - radius), std::fabs(y + glyph_h - radius));
        if (d >= radius) break;
        const float half = std::sqrt(radius * radius - d * d) - style.margin;
        int max_chars = static_cast<int>((2.0f * half + style.scale) / adv);
        if (max_chars > kMaxLineChars) max_chars = kMaxLineChars;
        if (max_chars <= 0) break;

        const bool last_line = lines == style.max_lines - 1;
        size_t n = 0;
        const size_t remaining = len - pos;
        if (static_cast<int>(remaining) <= max_chars) {
            n = remaining;
            std::memcpy(line, ascii + pos, n);
            pos = len;
        } else {
            // Break at the last space that fits; hard-break long words.
            size_t cut = pos + static_cast<size_t>(max_chars);
            for (size_t i = cut; i > pos; i--) {
                if (ascii[i] == ' ') {
                    cut = i;
                    break;
                }
            }
            n = cut - pos;
            std::memcpy(line, ascii + pos, n);
            pos = cut;
            if (last_line) {
                // Ellipsis: there is more text than lines.
                if (static_cast<int>(n) + 2 > max_chars) {
                    n = static_cast<size_t>(max_chars > 2 ? max_chars - 2 : 0);
                }
                while (n > 0 && line[n - 1] == ' ') n--;
                line[n++] = '.';
                line[n++] = '.';
            }
        }
        while (n > 0 && line[n - 1] == ' ') n--;
        if (n == 0) break;
        line[n] = '\0';

        const int width_px = static_cast<int>(n) * adv - style.scale;
        const int x = (comp->width() - width_px) / 2 + style.x_shift;
        if (style.box_alpha > 0) {
            comp->AddRect(x - style.box_pad, y - style.box_pad, width_px + 2 * style.box_pad,
                          glyph_h + 2 * style.box_pad, style.box_r, style.box_g, style.box_b,
                          style.box_alpha);
        }
        comp->AddText(x, y, style.scale, style.r, style.g, style.b, line);
        lines++;
    }
    return lines;
}

void PixelOrbitOffset(uint32_t now_ms, uint32_t step_ms, int* dx, int* dy) {
    // Center first, then around the square; each step moves at most 2 px.
    static const int8_t kOrbit[9][2] = {{0, 0},  {2, 0},   {2, 2},  {0, 2}, {-2, 2},
                                        {-2, 0}, {-2, -2}, {0, -2}, {2, -2}};
    const uint32_t k = step_ms == 0 ? 0 : (now_ms / step_ms) % 9;
    if (dx != nullptr) *dx = kOrbit[k][0];
    if (dy != nullptr) *dy = kOrbit[k][1];
}

}  // namespace clawdin
