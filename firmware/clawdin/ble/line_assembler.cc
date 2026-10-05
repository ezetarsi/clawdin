#include "line_assembler.h"

namespace clawdin {

LineAssembler::LineAssembler(char* buffer, size_t capacity, uint32_t stale_ms)
    : buf_(buffer), cap_(buffer != nullptr ? capacity : 0), stale_ms_(stale_ms) {
    if (cap_ > 0) buf_[0] = '\0';
}

void LineAssembler::Reset() {
    len_ = 0;
    discarding_ = false;
    has_last_ = false;
    if (cap_ > 0) buf_[0] = '\0';
}

void LineAssembler::DiscardCurrentLine() {
    dropped_gap_++;
    len_ = 0;
    discarding_ = true;
    if (cap_ > 0) buf_[0] = '\0';
}

void LineAssembler::Feed(const uint8_t* data, size_t n, uint32_t now_ms, LineFn fn, void* user) {
    if (data == nullptr || n == 0) return;
    // Un pedazo viejo a medias no se pega con lo nuevo.
    if (has_last_ && (len_ > 0 || discarding_) && stale_ms_ > 0 &&
        static_cast<uint32_t>(now_ms - last_byte_ms_) > stale_ms_) {
        if (len_ > 0) dropped_stale_++;
        len_ = 0;
        discarding_ = false;
    }
    has_last_ = true;
    last_byte_ms_ = now_ms;

    for (size_t i = 0; i < n; i++) {
        const char c = static_cast<char>(data[i]);
        if (c == '\n' || c == '\r') {
            if (discarding_) {
                discarding_ = false;  // fin de la línea demasiado larga
            } else if (len_ > 0) {
                buf_[len_] = '\0';
                delivered_++;
                if (fn != nullptr) fn(user, buf_, len_);
            }
            len_ = 0;
            continue;
        }
        if (discarding_) continue;
        if (len_ + 1 >= cap_) {
            // No entra: se descarta la línea entera, también lo que falta.
            dropped_long_++;
            discarding_ = true;
            len_ = 0;
            continue;
        }
        buf_[len_++] = c;
    }
}

}  // namespace clawdin
