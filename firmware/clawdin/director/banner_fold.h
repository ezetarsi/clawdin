// How the banner font draws each Unicode code point: the one table shared by
// the font (render/pixel_font.cc, font::ToBannerAscii) and the rule of what
// the device may approve (prompt_banner.h, PromptFitsBanner). If the font
// learns a new character, the rule learns it in the same change; they cannot
// drift. tools/relay/clawdin_relay.py and tools/ble/buddy_proto.py keep a copy
// of the set of characters the rule accepts, checked against
// firmware/clawdin/tests/banner_vectors.json by fw-host, relay and ble.
//
// Header only and pure C++17 (no ESP-IDF, no font bitmaps).
#pragma once

#include <cstdint>

namespace clawdin {

// The ASCII the font draws for `cp`: uppercase for letters, ' ' for spaces
// and control characters, 0 for what is dropped ("¿", "¡") and '?' for any
// code point the font does not have.
inline char BannerFoldCodePoint(uint32_t cp) {
    if (cp < 0x20 || cp == 0x7F) return ' ';
    if (cp < 0x80) {
        char c = static_cast<char>(cp);
        if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
        return c;
    }
    switch (cp) {
        case 0xA0: case 0x3000: return ' ';
        case 0xBF: case 0xA1: return 0;  // ¿ ¡
        case 0xAB: case 0xBB: case 0x201C: case 0x201D: return '"';
        case 0x2018: case 0x2019: case 0xB4: return '\'';
        case 0x2013: case 0x2014: return '-';
        case 0xBA: case 0xB0: return 'O';
        case 0xAA: return 'A';
        case 0x3001: return ',';
        case 0x3002: return '.';
        case 0x2022: case 0xB7: return '*';
        default: break;
    }
    if ((cp >= 0xC0 && cp <= 0xC5) || (cp >= 0xE0 && cp <= 0xE5)) return 'A';
    if (cp == 0xC7 || cp == 0xE7) return 'C';
    if ((cp >= 0xC8 && cp <= 0xCB) || (cp >= 0xE8 && cp <= 0xEB)) return 'E';
    if ((cp >= 0xCC && cp <= 0xCF) || (cp >= 0xEC && cp <= 0xEF)) return 'I';
    if (cp == 0xD1 || cp == 0xF1) return 'N';
    if ((cp >= 0xD2 && cp <= 0xD6) || (cp >= 0xF2 && cp <= 0xF6) || cp == 0xD8 || cp == 0xF8) return 'O';
    if ((cp >= 0xD9 && cp <= 0xDC) || (cp >= 0xF9 && cp <= 0xFC)) return 'U';
    if (cp == 0xDD || cp == 0xFD || cp == 0xFF) return 'Y';
    if (cp >= 0xFF01 && cp <= 0xFF5E) return BannerFoldCodePoint(cp - 0xFF01 + 0x21);  // full width
    return '?';
}

// True if the banner shows `cp` as a glyph of its own: any printable ASCII,
// and beyond ASCII only what the font folds to a letter, digit or sign. Not
// the spaces it would merge (NBSP, U+3000: a shell does not split there), not
// what it drops (¿ ¡) and not what comes out as '?' (CJK, emoji, invisible
// and bidi format characters, Cyrillic look-alikes...): approving a '?' is
// approving something you did not see. Control characters are not shown.
inline bool BannerShowsCodePoint(uint32_t cp) {
    if (cp < 0x20 || cp == 0x7F) return false;
    if (cp < 0x80) return true;
    const char c = BannerFoldCodePoint(cp);
    return c != 0 && c != ' ' && c != '?';
}

}  // namespace clawdin
