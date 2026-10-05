// The one rule for a permission prompt that does not fit on the banner, the
// same for every path that brings prompts to the director (BLE with Claude
// Desktop and the MQTT relay): the device approves, at most, what it shows
// WHOLE. The director prints the prompt as "<tool>: <hint>" on ONE banner
// line (GestureDirector::UpdateBanner, drawn by ClawdinFaceDisplay with
// BannerStyle defaults); what does not fit would be cut with "..", and what
// the user cannot see is not approved on the device: the ring answers
// needs_pc ("En la compu"), swipe/BOOT still deny.
//
// PromptNeedsPc() (gesture_director.cc) applies it to every prompt; the relay
// adapter also flags it up front (pc_destructive). tools/relay/clawdin_relay.py
// (fits_banner, BANNER_MAX_CHARS) keeps the PC from sending what would fail
// here, and tools/ble/buddy_proto.py tells the simulator the same. The three
// run the cases of firmware/clawdin/tests/banner_vectors.json (fw-host, relay,
// ble), which also pins the characters beyond ASCII the font draws.
//
// Header only and pure C++17 (no ESP-IDF, no font bitmaps: banner_fold.h is
// the font's table of characters): the director, the BLE core and the relay
// adapter include it without new sources in any build.
#pragma once

#include <cstddef>
#include <cstdint>

#include "banner_fold.h"

namespace clawdin {

// Characters of "<tool>: <hint>" that fit in the director's one-line banner
// (ClawdinFaceDisplay: BannerStyle defaults, scale 2, y_top 248) with the
// pixel orbit moving it up to 2 px: 35 at y_top 250. test_relay.cc checks it
// against AddBanner, and tools/relay/clawdin_relay.py (BANNER_MAX_CHARS)
// against this line.
constexpr size_t kBannerMaxChars = 35;

namespace banner_detail {

// Adds the code points of `s` to *count and tells whether one of them is a
// visible glyph (not a space). False for what the banner cannot show as it
// is: malformed UTF-8 (each bad byte is a '?' the count would miss), control
// characters (C0, DEL, C1: a newline would hide a second command) and every
// code point the font does not draw as a glyph of its own
// (BannerShowsCodePoint: '?', invisible and bidi format characters, odd
// spaces, "¿" and "¡").
inline bool CountShowable(const char* s, size_t* count, bool* has_glyph) {
    if (s == nullptr) return true;
    const unsigned char* p = reinterpret_cast<const unsigned char*>(s);
    while (*p != 0) {
        const unsigned char c = *p;
        size_t len;
        uint32_t cp;
        if (c < 0x80) {
            len = 1;
            cp = c;
        } else if ((c & 0xE0) == 0xC0) {
            len = 2;
            cp = c & 0x1F;
        } else if ((c & 0xF0) == 0xE0) {
            len = 3;
            cp = c & 0x0F;
        } else if ((c & 0xF8) == 0xF0) {
            len = 4;
            cp = c & 0x07;
        } else {
            return false;  // a continuation byte where a character starts, or 0xF8..0xFF
        }
        for (size_t i = 1; i < len; i++) {
            if ((p[i] & 0xC0) != 0x80) return false;  // cut sequence (also the final NUL)
            cp = (cp << 6) | (p[i] & 0x3F);
        }
        // Overlong forms, surrogates and beyond U+10FFFF are not text either.
        static const uint32_t kMin[5] = {0, 0, 0x80, 0x800, 0x10000};
        if (cp < kMin[len] || (cp >= 0xD800 && cp <= 0xDFFF) || cp > 0x10FFFF) return false;
        if (cp != ' ' && !BannerShowsCodePoint(cp)) return false;
        if (cp != ' ') *has_glyph = true;
        (*count)++;
        p += len;
    }
    return true;
}

}  // namespace banner_detail

// True if the banner shows the prompt whole: a tool and a hint, each with at
// least one visible character (approving you do not know what tool runs, or
// with what, is not "seeing it"; the font swallows a tool of only spaces),
// valid UTF-8 with nothing the font cannot draw as it is (banner_fold.h), and
// "<tool>: <hint>" in at most kBannerMaxChars characters. Characters are
// counted in code points: the font folds each accepted one to exactly one
// glyph ("ñ" -> "N", "–" -> "-") and joins runs of ASCII spaces, so the count
// is never short.
inline bool PromptFitsBanner(const char* tool, const char* hint) {
    size_t n = 0;
    bool tool_glyph = false;
    bool hint_glyph = false;
    if (!banner_detail::CountShowable(tool, &n, &tool_glyph) || !tool_glyph) return false;
    if (!banner_detail::CountShowable(hint, &n, &hint_glyph) || !hint_glyph) return false;
    n += 2;  // GestureDirector::UpdateBanner: "<tool>: <hint>"
    return n <= kBannerMaxChars;
}

}  // namespace clawdin
