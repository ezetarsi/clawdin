// Host tests for FrameCompositor, the pixel font and the banner layout.
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <new>
#include <string>
#include <vector>

#include "frame_compositor.h"
#include "mini_test.h"
#include "pixel_font.h"

using namespace clawdin;

namespace {
std::atomic<long> g_heap_allocs{0};
}  // namespace

void* operator new(std::size_t n) {
    g_heap_allocs++;
    if (void* p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void* operator new[](std::size_t n) {
    g_heap_allocs++;
    if (void* p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

namespace {

constexpr int kSize = 466;

struct Op {
    int x, y, w, h;
    uint8_t r, g, b, a;
};

// Reference: straightforward full-frame source-over in RGB565.
std::vector<uint16_t> Reference(const std::vector<Op>& ops) {
    std::vector<uint16_t> fb(kSize * kSize, 0);
    for (const Op& op : ops) {
        for (int y = op.y; y < op.y + op.h; y++) {
            for (int x = op.x; x < op.x + op.w; x++) {
                if (x < 0 || y < 0 || x >= kSize || y >= kSize) continue;
                fb[y * kSize + x] = FrameCompositor::Blend565(fb[y * kSize + x], op.r, op.g, op.b, op.a);
            }
        }
    }
    return fb;
}

void Record(FrameCompositor& c, const std::vector<Op>& ops) {
    c.BeginFrame();
    for (const Op& op : ops) c.AddRect(op.x, op.y, op.w, op.h, op.r, op.g, op.b, op.a);
    c.EndFrame();
}

// A face-like frame: background, two eyes, optional dim overlay.
std::vector<Op> Face(float bob_px, int eye_h, uint8_t dim_alpha = 0) {
    std::vector<Op> ops;
    ops.push_back({0, 0, kSize, kSize, 0, 0, 0, 255});
    const int cell = kSize / 24;
    const int y = static_cast<int>(8 * cell + bob_px);
    ops.push_back({7 * cell, y, 2 * cell, eye_h, 0xD9, 0x77, 0x57, 255});
    ops.push_back({15 * cell, y, 2 * cell, eye_h, 0xD9, 0x77, 0x57, 255});
    if (dim_alpha) ops.push_back({0, 0, kSize, kSize, 0, 0, 0, dim_alpha});
    return ops;
}

}  // namespace

TEST(compositor_color_math) {
    CHECK_EQ(FrameCompositor::Pack565(255, 255, 255), static_cast<uint16_t>(0xFFFF));
    CHECK_EQ(FrameCompositor::Pack565(0xD9, 0x77, 0x57), static_cast<uint16_t>(0xDBAA));
    uint8_t r, g, b;
    FrameCompositor::Unpack565(0xFFFF, &r, &g, &b);
    CHECK(r == 255 && g == 255 && b == 255);
    // 50% black over white
    uint16_t half = FrameCompositor::Blend565(0xFFFF, 0, 0, 0, 128);
    FrameCompositor::Unpack565(half, &r, &g, &b);
    CHECK(r >= 120 && r <= 132);
    CHECK(g >= 120 && g <= 132);
    CHECK_EQ(FrameCompositor::Blend565(0x1234, 9, 9, 9, 0), static_cast<uint16_t>(0x1234));
}

TEST(compositor_first_frame_full_then_nothing) {
    FrameCompositor c;
    Record(c, Face(0, 78));
    CHECK(c.last_frame_full());
    CHECK_EQ(c.DirtyBandCount(), c.band_count());
    Record(c, Face(0, 78));
    CHECK_EQ(c.DirtyBandCount(), 0);
    CHECK_EQ(static_cast<int>(c.DirtyPixelCount()), 0);
}

TEST(compositor_moving_eyes_dirty_only_where_needed) {
    FrameCompositor c;
    Record(c, Face(0, 78));
    Record(c, Face(-6, 78));  // bob up 6 px
    const int cell = kSize / 24;
    int dirty = 0;
    for (int band = 0; band < c.band_count(); band++) {
        int x0, x1, y0, y1;
        if (!c.BandDirty(band, &x0, &x1, &y0, &y1)) continue;
        dirty++;
        CHECK(x0 % 2 == 0);
        CHECK(x1 % 2 == 0);
        CHECK(y0 % 2 == 0);
        CHECK((y1 - y0) % 2 == 0);
        CHECK(x0 <= 7 * cell);
        CHECK(x1 >= 17 * cell);
        CHECK(y1 > 8 * cell - 6 && y0 < 8 * cell + 78);
    }
    CHECK(dirty > 0);
    CHECK(dirty <= 7);
    const double ratio = static_cast<double>(c.DirtyPixelCount()) / (kSize * kSize);
    CHECK(ratio < 0.15);
    std::printf("    bob de 6 px: %d bandas, %.1f%% del cuadro\n", dirty, ratio * 100.0);
}

TEST(compositor_background_or_overlay_change_redraws_everything) {
    FrameCompositor c;
    Record(c, Face(0, 78));
    std::vector<Op> orange = Face(0, 78);
    orange[0] = {0, 0, kSize, kSize, 0xD9, 0x77, 0x57, 255};
    Record(c, orange);
    CHECK(c.last_frame_full());
    Record(c, Face(0, 78, 100));
    CHECK(c.last_frame_full());
    Record(c, Face(0, 78, 100));
    CHECK_EQ(c.DirtyBandCount(), 0);
    c.ForceFullRedraw();
    Record(c, Face(0, 78, 100));
    CHECK_EQ(c.DirtyBandCount(), c.band_count());
}

TEST(compositor_matches_reference_rasterizer) {
    std::vector<Op> ops = {
        {0, 0, kSize, kSize, 0, 0, 0, 255},
        {100, 90, 60, 120, 0xD9, 0x77, 0x57, 255},
        {130, 100, 80, 40, 0xF0, 0xEE, 0xE6, 140},
        {-20, 440, 80, 60, 0x6A, 0x9B, 0xCC, 200},  // partially off screen
        {300, 3, 7, 9, 0xE5, 0x48, 0x4D, 255},       // odd sizes
        {0, 0, kSize, kSize, 0, 0, 0, 77},           // dim overlay
    };
    FrameCompositor c;
    Record(c, ops);
    std::vector<uint16_t> got(kSize * kSize);
    c.RasterizeFull(got.data(), false);
    std::vector<uint16_t> want = Reference(ops);
    int diff = 0;
    for (size_t i = 0; i < got.size(); i++) diff += got[i] != want[i] ? 1 : 0;
    CHECK_EQ(diff, 0);

    // Band crop equals the same region of the full frame, byte-swapped.
    int x0 = 98, x1 = 212;
    std::vector<uint16_t> band(static_cast<size_t>(x1 - x0) * c.band_rows());
    c.RasterizeBand(6, x0, x1, band.data(), true);
    int bad = 0;
    for (int yy = 0; yy < c.band_rows(); yy++) {
        for (int xx = x0; xx < x1; xx++) {
            uint16_t v = want[(6 * c.band_rows() + yy) * kSize + xx];
            uint16_t swapped = static_cast<uint16_t>((v >> 8) | (v << 8));
            bad += band[yy * (x1 - x0) + (xx - x0)] != swapped ? 1 : 0;
        }
    }
    CHECK_EQ(bad, 0);
}

TEST(compositor_last_band_is_even_height) {
    FrameCompositor c(466, 466, 16);
    int x0, x1, y0, y1;
    Record(c, Face(0, 78));
    CHECK(c.BandDirty(c.band_count() - 1, &x0, &x1, &y0, &y1));
    CHECK_EQ(y1, 466);
    CHECK((y1 - y0) % 2 == 0);
}

TEST(compositor_text_rendering) {
    FrameCompositor c;
    c.BeginFrame();
    c.AddRect(0, 0, kSize, kSize, 0, 0, 0, 255);
    c.AddText(100, 200, 2, 255, 255, 255, "A");
    c.EndFrame();
    std::vector<uint16_t> fb(kSize * kSize);
    c.RasterizeFull(fb.data(), false);
    // 'A' row 0 = 01110: pixel column 0 off, columns 1..3 on (scale 2)
    CHECK_EQ(fb[200 * kSize + 100], static_cast<uint16_t>(0));
    CHECK_EQ(fb[200 * kSize + 102], static_cast<uint16_t>(0xFFFF));
    CHECK_EQ(fb[201 * kSize + 107], static_cast<uint16_t>(0xFFFF));
    CHECK_EQ(fb[200 * kSize + 108], static_cast<uint16_t>(0));
    // row 4 = 11111
    CHECK_EQ(fb[208 * kSize + 100], static_cast<uint16_t>(0xFFFF));
    CHECK_EQ(fb[209 * kSize + 109], static_cast<uint16_t>(0xFFFF));
}

TEST(font_to_banner_ascii) {
    char out[128];
    font::ToBannerAscii(u8"Conectar teléfono al punto de acceso Xiaozhi-AB12，acceder", out,
                        sizeof(out));
    CHECK_STR(out, "CONECTAR TELEFONO AL PUNTO DE ACCESO XIAOZHI-AB12,ACCEDER");
    font::ToBannerAscii(u8"¿Qué onda, Ñandú?", out, sizeof(out));
    CHECK_STR(out, "QUE ONDA, NANDU?");
    font::ToBannerAscii(u8"你好 mundo", out, sizeof(out));
    CHECK_STR(out, "? MUNDO");
    font::ToBannerAscii("  hola\n\tchau  ", out, sizeof(out));
    CHECK_STR(out, "HOLA CHAU");
    char tiny[6];
    font::ToBannerAscii("abcdefghij", tiny, sizeof(tiny));
    CHECK_STR(tiny, "ABCDE");
    CHECK(font::Glyph('a') == font::Glyph('A'));
    CHECK(font::Glyph('\x01') == font::Glyph('?'));
}

TEST(banner_wraps_inside_the_circle) {
    FrameCompositor c;
    c.BeginFrame();
    BannerStyle style;
    style.y_top = 262;
    style.max_lines = 7;
    char text[256];
    font::ToBannerAscii(
        u8"Conectar teléfono al punto de acceso Xiaozhi-AB12，acceder mediante navegador "
        u8"http://192.168.4.1",
        text, sizeof(text));
    int lines = AddBanner(&c, text, style);
    c.EndFrame();
    CHECK(lines >= 3 && lines <= 7);
    CHECK_EQ(static_cast<int>(c.text_count()), lines);
    // Every glyph pixel must be inside the round screen.
    std::vector<uint16_t> fb(kSize * kSize);
    c.RasterizeFull(fb.data(), false);
    int outside = 0;
    const uint16_t ivory = FrameCompositor::Pack565(0xF0, 0xEE, 0xE6);
    for (int y = 0; y < kSize; y++) {
        for (int x = 0; x < kSize; x++) {
            if (fb[y * kSize + x] != ivory) continue;
            const float dx = x + 0.5f - 233.0f, dy = y + 0.5f - 233.0f;
            if (std::sqrt(dx * dx + dy * dy) > 233.0f) outside++;
        }
    }
    CHECK_EQ(outside, 0);
}

TEST(banner_ellipsis_when_text_does_not_fit) {
    FrameCompositor c;
    c.BeginFrame();
    BannerStyle style;  // one line at y=248
    int lines = AddBanner(&c, "BASH: NPM RUN TEST -- --WATCH=FALSE --COVERAGE --REPORTERS=DEFAULT",
                          style);
    c.EndFrame();
    CHECK_EQ(lines, 1);
    // The run ends with ".." and fits the chord (about 36 characters at scale 2).
    std::vector<uint16_t> fb(kSize * kSize);
    c.RasterizeFull(fb.data(), false);
    bool left_edge_clear = true;
    for (int y = 248; y < 262; y++) {
        for (int x = 0; x < 12; x++) left_edge_clear &= fb[y * kSize + x] == 0;
    }
    CHECK(left_edge_clear);
}

TEST(compositor_overflow_is_reported) {
    FrameCompositor c(466, 466, 16, 8);
    c.BeginFrame();
    for (int i = 0; i < 20; i++) c.AddRect(i * 10, 10, 5, 5, 255, 255, 255, 255);
    c.EndFrame();
    CHECK(c.overflowed());
    CHECK_EQ(static_cast<int>(c.rect_count()), 8);
}

TEST(compositor_bandwidth_estimate) {
    // Worst common case: the approval ring (24 dots around radius 9.4 cells)
    // with a comet that moves every frame, plus bobbing eyes.
    FrameCompositor c;
    const float cell = kSize / 24.0f;
    double worst = 0, total = 0;
    const int frames = 90;
    for (int f = 0; f < frames; f++) {
        c.BeginFrame();
        c.AddRect(0, 0, kSize, kSize, 0, 0, 0, 255);
        const int bob = (f % 2) ? 4 : -4;
        c.AddRect(static_cast<int>(6.75f * cell), static_cast<int>(7.5f * cell) + bob,
                  static_cast<int>(2.5f * cell), static_cast<int>(5 * cell), 0xD9, 0x77, 0x57, 255);
        c.AddRect(static_cast<int>(14.75f * cell), static_cast<int>(7.5f * cell) + bob,
                  static_cast<int>(2.5f * cell), static_cast<int>(5 * cell), 0xD9, 0x77, 0x57, 255);
        const int head = (f / 4) % 24;
        for (int i = 0; i < 24; i++) {
            const int dd = (head - i + 24) % 24;
            const uint8_t a = dd < 4 ? static_cast<uint8_t>(153 * (1.0f - dd / 4.0f)) : 20;
            const float an = -3.14159265f / 2 + i * 2 * 3.14159265f / 24;
            c.AddRect(static_cast<int>((12 + 9.4f * std::cos(an) - 0.45f) * cell),
                      static_cast<int>((12 + 9.4f * std::sin(an) - 0.45f) * cell),
                      static_cast<int>(0.9f * cell), static_cast<int>(0.9f * cell), 0xD9, 0x77, 0x57,
                      a);
        }
        c.EndFrame();
        if (f == 0) continue;
        const double px = static_cast<double>(c.DirtyPixelCount());
        total += px;
        if (px > worst) worst = px;
    }
    const double avg = total / (frames - 1);
    // 40 MHz QSPI, 4 lines, 2 bytes per pixel -> 10 Mpx/s.
    const double avg_ms = avg / 10000.0;
    const double worst_ms = worst / 10000.0;
    std::printf("    anillo + ojos: promedio %.0f px (%.1f ms), peor %.0f px (%.1f ms); cuadro completo 21.7 ms\n",
                avg, avg_ms, worst, worst_ms);
    CHECK(avg_ms < 21.7);
    CHECK(worst <= static_cast<double>(kSize) * kSize);
}


// ---------------------------------------------------------------------------
// AddBanner without heap allocations, same layout as before

namespace {

// The previous std::string implementation, kept as the reference layout.
int ReferenceBanner(FrameCompositor* comp, const char* ascii, const BannerStyle& style) {
    if (comp == nullptr || ascii == nullptr || ascii[0] == '\0' || style.max_lines <= 0) return 0;
    const int size = comp->width() < comp->height() ? comp->width() : comp->height();
    const float radius = size / 2.0f;
    const int glyph_h = font::kGlyphH * style.scale;
    const int adv = (font::kGlyphW + 1) * style.scale;
    const int line_step = glyph_h + style.line_gap;
    std::string text(ascii);
    size_t pos = 0;
    int lines = 0;
    while (pos < text.size() && lines < style.max_lines) {
        while (pos < text.size() && text[pos] == ' ') pos++;
        if (pos >= text.size()) break;
        const int y = style.y_top + lines * line_step;
        const float d = std::fmax(std::fabs(y - radius), std::fabs(y + glyph_h - radius));
        if (d >= radius) break;
        const float half = std::sqrt(radius * radius - d * d) - style.margin;
        int max_chars = static_cast<int>((2.0f * half + style.scale) / adv);
        if (max_chars > 47) max_chars = 47;
        if (max_chars <= 0) break;
        const bool last_line = lines == style.max_lines - 1;
        std::string line;
        size_t remaining = text.size() - pos;
        if (static_cast<int>(remaining) <= max_chars) {
            line = text.substr(pos);
            pos = text.size();
        } else {
            size_t cut = pos + static_cast<size_t>(max_chars);
            size_t space = text.rfind(' ', cut);
            if (space != std::string::npos && space > pos) cut = space;
            line = text.substr(pos, cut - pos);
            pos = cut;
            if (last_line) {
                if (static_cast<int>(line.size()) + 2 > max_chars) {
                    line.resize(static_cast<size_t>(max_chars > 2 ? max_chars - 2 : 0));
                }
                while (!line.empty() && line.back() == ' ') line.pop_back();
                line += "..";
            }
        }
        while (!line.empty() && line.back() == ' ') line.pop_back();
        if (line.empty()) break;
        const int width_px = static_cast<int>(line.size()) * adv - style.scale;
        const int x = (comp->width() - width_px) / 2 + style.x_shift;
        if (style.box_alpha > 0) {
            comp->AddRect(x - style.box_pad, y - style.box_pad, width_px + 2 * style.box_pad,
                          glyph_h + 2 * style.box_pad, style.box_r, style.box_g, style.box_b,
                          style.box_alpha);
        }
        comp->AddText(x, y, style.scale, style.r, style.g, style.b, line.c_str());
        lines++;
    }
    return lines;
}

}  // namespace

TEST(banner_fixed_buffers_match_the_reference_layout) {
    const char* words[] = {"BASH:", "NPM", "RUN", "TEST", "--", "--WATCH=FALSE", "A", "",
                           "SUPERCALIFRAGILISTICOESPIALIDOSO-Y-MAS-LARGO-QUE-UNA-LINEA-ENTERA",
                           "HTTP://192.168.4.1", "XIAOZHI-AB12", "..", "TE ESPERAN EN LA COMPU"};
    uint32_t rng = 12345;
    auto next = [&rng]() { return rng = rng * 1103515245u + 12345u; };
    int mismatches = 0;
    std::vector<uint16_t> fa(kSize * kSize), fb(kSize * kSize);
    for (int iter = 0; iter < 300; iter++) {
        std::string text;
        const int n = 1 + static_cast<int>(next() % 14);
        for (int i = 0; i < n; i++) {
            if (!text.empty()) text += (next() % 5 == 0) ? "  " : " ";
            text += words[next() % (sizeof(words) / sizeof(words[0]))];
        }
        if (next() % 4 == 0) text = "   " + text + "   ";
        BannerStyle style;
        style.y_top = 20 + static_cast<int>(next() % 420);
        style.max_lines = 1 + static_cast<int>(next() % 7);
        style.scale = 1 + static_cast<int>(next() % 3);
        style.box_alpha = (next() % 3 == 0) ? 0 : 200;
        style.x_shift = static_cast<int>(next() % 5) - 2;
        FrameCompositor a, b;
        a.BeginFrame();
        b.BeginFrame();
        const int la = AddBanner(&a, text.c_str(), style);
        const int lb = ReferenceBanner(&b, text.c_str(), style);
        a.EndFrame();
        b.EndFrame();
        a.RasterizeFull(fa.data(), false);
        b.RasterizeFull(fb.data(), false);
        if (la != lb || a.text_count() != b.text_count() || fa != fb) {
            if (mismatches++ < 3) std::printf("    distinto: '%s' (y=%d, lineas=%d)\n", text.c_str(), style.y_top, style.max_lines);
        }
    }
    CHECK_EQ(mismatches, 0);
}

TEST(banner_frame_does_not_allocate) {
    FrameCompositor c;
    char text[256];
    font::ToBannerAscii(u8"Bash: cd /proyecto && npm run test -- --watch=false --coverage --reporters=default",
                        text, sizeof(text));
    BannerStyle multi;
    multi.y_top = 262;
    multi.max_lines = 7;
    BannerStyle notice;
    notice.y_top = 376;
    notice.max_lines = 2;
    auto frame = [&]() {
        c.BeginFrame();
        c.AddRect(0, 0, kSize, kSize, 0, 0, 0, 255);
        c.AddRect(100, 120, 40, 90, 0xD9, 0x77, 0x57, 255);
        AddBanner(&c, text, BannerStyle());
        AddBanner(&c, text, multi);
        AddBanner(&c, "TE ESPERAN EN LA COMPU", notice);
        c.EndFrame();
    };
    frame();  // warm-up
    const long before = g_heap_allocs.load();
    for (int i = 0; i < 10; i++) frame();
    CHECK_EQ(g_heap_allocs.load() - before, 0L);
    // The counter does count (the old std::string version allocated here).
    const long probe = g_heap_allocs.load();
    {
        std::string big(200, 'x');
        CHECK(!big.empty());
    }
    CHECK(g_heap_allocs.load() > probe);
}

TEST(banner_x_shift_moves_the_text) {
    FrameCompositor a, b;
    BannerStyle style;
    a.BeginFrame();
    AddBanner(&a, "HOLA", style);
    a.EndFrame();
    style.x_shift = 2;
    b.BeginFrame();
    AddBanner(&b, "HOLA", style);
    b.EndFrame();
    std::vector<uint16_t> fa(kSize * kSize), fb(kSize * kSize);
    a.RasterizeFull(fa.data(), false);
    b.RasterizeFull(fb.data(), false);
    int moved = 0;
    for (int y = 0; y < kSize; y++) {
        for (int x = 2; x < kSize; x++) moved += fb[y * kSize + x] == fa[y * kSize + x - 2] ? 0 : 1;
    }
    CHECK_EQ(moved, 0);
    CHECK(fa != fb);
}

TEST(pixel_orbit_walks_a_small_even_grid) {
    const uint32_t step = 180000;
    int seen[5][5] = {};
    int prev_dx = 0, prev_dy = 0;
    PixelOrbitOffset(0, step, &prev_dx, &prev_dy);
    CHECK(prev_dx == 0 && prev_dy == 0);
    for (uint32_t k = 0; k < 18; k++) {
        int dx = 99, dy = 99;
        PixelOrbitOffset(k * step + step / 2, step, &dx, &dy);
        CHECK(dx % 2 == 0 && dy % 2 == 0);
        CHECK(dx >= -2 && dx <= 2 && dy >= -2 && dy <= 2);
        CHECK(std::abs(dx - prev_dx) <= 2 && std::abs(dy - prev_dy) <= 2);  // small hops
        seen[dx + 2][dy + 2]++;
        prev_dx = dx;
        prev_dy = dy;
    }
    int cells = 0;
    for (int i = 0; i < 5; i += 2)
        for (int j = 0; j < 5; j += 2) cells += seen[i][j] > 0 ? 1 : 0;
    CHECK_EQ(cells, 9);
    int dx = 1, dy = 1;
    PixelOrbitOffset(123456, 0, &dx, &dy);  // step 0: off
    CHECK(dx == 0 && dy == 0);
}
