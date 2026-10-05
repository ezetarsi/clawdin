// FrameCompositor: rasterizes the face engine's rectangles into RGB565 bands
// and works out which bands changed since the previous frame.
//
// Why bands instead of a framebuffer: a full 466x466 RGB565 frame is 434 KB.
// Over the CO5300 QSPI link (40 MHz x 4 lines = 20 MB/s) that is >= 22 ms per
// frame, and it would need PSRAM plus an internal bounce buffer for DMA. The
// face is made of a few dozen axis-aligned solid rectangles over a solid
// background, so each frame is recorded as a rect list, hashed per band of
// rows, and only the bands whose content changed are rasterized (into a small
// internal DMA buffer) and pushed, cropped to the columns that changed.
//
// Pure C++, no ESP-IDF; covered by the host tests.
#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

namespace clawdin {

struct RectOp {
    int16_t x, y, w, h;
    uint8_t r, g, b, a;
};

struct TextRun {
    int16_t x, y;
    uint8_t scale;
    uint8_t r, g, b;
    uint8_t len;
    char text[48];
};

class FrameCompositor {
public:
    FrameCompositor(int width = 466, int height = 466, int band_rows = 16, size_t max_rects = 1024,
                    size_t max_text_runs = 12);

    // ---- Recording ---------------------------------------------------------
    void BeginFrame();
    void AddRect(int x, int y, int w, int h, uint8_t r, uint8_t g, uint8_t b, uint8_t a);
    // `ascii` must already be uppercase ASCII (see font::ToBannerAscii).
    bool AddText(int x, int y, int scale, uint8_t r, uint8_t g, uint8_t b, const char* ascii);
    void EndFrame();

    // Adapter usable as a C callback: user = FrameCompositor*.
    static void AddRectThunk(void* user, int x, int y, int w, int h, uint8_t r, uint8_t g,
                             uint8_t b, uint8_t a);

    // ---- Dirty bands -------------------------------------------------------
    void ForceFullRedraw() { force_full_ = true; }
    int width() const { return width_; }
    int height() const { return height_; }
    int band_rows() const { return band_rows_; }
    int band_count() const { return band_count_; }
    // Columns [x0, x1) and rows [y0, y1) of a dirty band (all even-aligned, as
    // the CO5300 requires). Returns false for a clean band.
    bool BandDirty(int band, int* x0, int* x1, int* y0, int* y1) const;
    int DirtyBandCount() const;
    size_t DirtyPixelCount() const;
    bool last_frame_full() const { return last_full_; }

    // ---- Rasterization -----------------------------------------------------
    // Writes (x1-x0) * rows pixels, row-major, into `out`. With swap_bytes the
    // pixels are big-endian (what the CO5300 expects over QSPI).
    void RasterizeBand(int band, int x0, int x1, uint16_t* out, bool swap_bytes) const;
    // Convenience for tests: renders the whole current frame.
    void RasterizeFull(uint16_t* out, bool swap_bytes) const;

    size_t rect_count() const { return rects_.size(); }
    size_t text_count() const { return texts_.size(); }
    bool overflowed() const { return overflowed_; }
    uint16_t background565() const { return bg565_; }

    static uint16_t Pack565(uint8_t r, uint8_t g, uint8_t b);
    static void Unpack565(uint16_t c, uint8_t* r, uint8_t* g, uint8_t* b);
    static uint16_t Blend565(uint16_t dst, uint8_t r, uint8_t g, uint8_t b, uint8_t a);

private:
    void TextBounds(const TextRun& t, int* x0, int* y0, int* x1, int* y1) const;

    int width_;
    int height_;
    int band_rows_;
    int band_count_;
    size_t max_rects_;
    size_t max_text_;

    std::vector<RectOp> rects_;
    std::vector<uint8_t> rect_kind_;  // 0 content, 1 background, 2 full-screen overlay
    std::vector<TextRun> texts_;
    bool overflowed_ = false;
    uint16_t bg565_ = 0;

    // per band: current and previous hashes / content spans
    std::vector<uint32_t> hash_, prev_hash_;
    std::vector<int16_t> span0_, span1_, prev_span0_, prev_span1_;
    std::vector<int16_t> dirty0_, dirty1_;
    uint32_t global_sig_ = 0;
    uint32_t prev_global_sig_ = 0;
    bool first_frame_ = true;
    bool force_full_ = false;
    bool last_full_ = false;
};

// Text banner laid out inside the round screen: centered, word-wrapped to the
// width of the circle at each line, with a translucent box behind each line.
struct BannerStyle {
    int y_top = 248;
    int max_lines = 1;
    int scale = 2;
    int line_gap = 4;
    int margin = 16;
    uint8_t r = 0xF0, g = 0xEE, b = 0xE6;  // ivory
    uint8_t box_r = 0, box_g = 0, box_b = 0;
    uint8_t box_alpha = 200;
    int box_pad = 4;
    int x_shift = 0;  // added to the centered x (pixel orbit)
};

// `ascii` must be uppercase ASCII. Returns the number of lines drawn. Does not
// allocate: it runs every frame while a banner is visible.
int AddBanner(FrameCompositor* comp, const char* ascii, const BannerStyle& style);

// AMOLED burn-in protection: the whole picture walks around a 3 x 3 grid of
// offsets (-2, 0, +2 px), one step every `step_ms`, so static content (the
// docked clock, a banner) never sits on the same pixels for hours. Offsets
// are even so the CO5300's even-aligned windows stay aligned.
void PixelOrbitOffset(uint32_t now_ms, uint32_t step_ms, int* dx, int* dy);

}  // namespace clawdin
