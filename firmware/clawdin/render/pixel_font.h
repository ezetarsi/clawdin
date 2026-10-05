// Tiny 5x7 pixel font for Clawdin's text banners (WiFi setup, activation,
// permission prompt hint). Uppercase only: lowercase is folded, and common
// Spanish / full-width characters are folded to ASCII by ToBannerAscii().
// Pure C++, no ESP-IDF.
#pragma once

#include <cstddef>
#include <cstdint>

namespace clawdin {
namespace font {

constexpr int kGlyphW = 5;
constexpr int kGlyphH = 7;

// Returns 7 row bitmasks (bit 4 = leftmost column) for an ASCII character.
// Unknown characters return the glyph for '?'.
const uint8_t* Glyph(char c);

// Converts UTF-8 to the uppercase ASCII subset the font can draw:
// á->A, ñ->N, ¿/¡ dropped, full-width punctuation (U+FF01..FF5E) -> ASCII,
// smart quotes -> ' or ", control chars -> space, runs of whitespace -> one
// space, any other code point -> '?' (runs collapsed). Always NUL-terminates.
// Returns the output length.
size_t ToBannerAscii(const char* utf8, char* out, size_t out_size);

}  // namespace font
}  // namespace clawdin
