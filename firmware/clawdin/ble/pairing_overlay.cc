#include "pairing_overlay.h"

#include <cstdio>
#include <cstring>

#include "pixel_font.h"

namespace clawdin {

namespace {

// El naranja de Clawd (#D97757, el mismo del motor de caras) y el marfil de
// los carteles.
constexpr uint8_t kOrangeR = 217, kOrangeG = 119, kOrangeB = 87;
constexpr uint8_t kIvoryR = 0xF0, kIvoryG = 0xEE, kIvoryB = 0xE6;

int TextWidth(const char* text, int scale) {
    const int n = static_cast<int>(std::strlen(text));
    return n > 0 ? n * (font::kGlyphW + 1) * scale - scale : 0;
}

int ScaleFor(int base, int size) {
    const int s = base * size / 466;
    return s < 1 ? 1 : s;
}

}  // namespace

void FormatPasskey(uint32_t passkey, char* out, size_t out_size) {
    if (out == nullptr || out_size == 0) return;
    if (passkey > 999999u) {
        std::snprintf(out, out_size, "??? ???");
        return;
    }
    std::snprintf(out, out_size, "%03u %03u", static_cast<unsigned>(passkey / 1000u),
                  static_cast<unsigned>(passkey % 1000u));
}

PairingLayout ComputePairingLayout(int width, int height) {
    PairingLayout l;
    const int size = width < height ? width : height;
    const int cx = width / 2;
    const int cy = height / 2;
    l.digits_scale = ScaleFor(9, size);
    l.title_scale = ScaleFor(3, size);
    l.footer_scale = ScaleFor(2, size);
    const int gap = ScaleFor(20, size);

    const int digits_h = font::kGlyphH * l.digits_scale;
    const int title_h = font::kGlyphH * l.title_scale;
    const int footer_h = font::kGlyphH * l.footer_scale;

    l.digits_y = cy - digits_h / 2;
    l.digits_x = cx - TextWidth("000 000", l.digits_scale) / 2;
    l.title_y = l.digits_y - gap - title_h;
    l.title_x = cx - TextWidth(kPairingTitle, l.title_scale) / 2;
    l.footer_y = l.digits_y + digits_h + gap;
    l.footer_x = cx - TextWidth(kPairingFooter, l.footer_scale) / 2;

    const int pad = ScaleFor(16, size);
    l.panel_y = l.title_y - pad;
    l.panel_h = (l.footer_y + footer_h + pad) - l.panel_y;
    l.panel_x = l.digits_x - pad;
    l.panel_w = TextWidth("000 000", l.digits_scale) + 2 * pad;
    return l;
}

void AddPairingOverlay(FrameCompositor* comp, uint32_t passkey, int dx, int dy) {
    if (comp == nullptr) return;
    const PairingLayout l = ComputePairingLayout(comp->width(), comp->height());
    char digits[8];
    FormatPasskey(passkey, digits, sizeof(digits));

    // Panel casi opaco y dos filetes naranjas arriba y abajo.
    comp->AddRect(l.panel_x + dx, l.panel_y + dy, l.panel_w, l.panel_h, 0, 0, 0, 235);
    const int rule = l.title_scale;
    comp->AddRect(l.panel_x + dx, l.panel_y + dy, l.panel_w, rule, kOrangeR, kOrangeG, kOrangeB, 255);
    comp->AddRect(l.panel_x + dx, l.panel_y + l.panel_h - rule + dy, l.panel_w, rule, kOrangeR, kOrangeG,
                  kOrangeB, 255);

    comp->AddText(l.title_x + dx, l.title_y + dy, l.title_scale, kOrangeR, kOrangeG, kOrangeB, kPairingTitle);
    comp->AddText(l.digits_x + dx, l.digits_y + dy, l.digits_scale, kIvoryR, kIvoryG, kIvoryB, digits);
    comp->AddText(l.footer_x + dx, l.footer_y + dy, l.footer_scale, kIvoryR, kIvoryG, kIvoryB, kPairingFooter);
}

}  // namespace clawdin
