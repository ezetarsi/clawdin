// LineAssembler: arma líneas terminadas en '\n' con los pedazos que llegan por
// BLE (cada escritura de Claude Desktop trae como mucho MTU - 3 bytes, y una
// línea puede venir partida en muchas).
//
// C++17 puro, sin ESP-IDF ni memoria dinámica: el buffer lo pone quien lo
// usa (en el aparato, en PSRAM). Reglas:
//   - '\n' y '\r' terminan la línea; las líneas vacías no se entregan.
//   - Una línea que no entra en el buffer se descarta entera (se cuenta) y
//     se sigue descartando hasta el próximo '\n': nunca se entrega cortada.
//   - Si una línea quedó a medias más de `stale_ms` sin que llegue nada
//     (por ejemplo, la conexión anterior se cortó en el medio), lo que había
//     se tira antes de seguir.
//   - DiscardCurrentLine(): se perdió un pedazo en el camino (ByteRing con
//     hueco). Lo que había se tira y se sigue tirando hasta el próximo '\n':
//     pegar lo de antes con lo de después podría armar otra línea válida.
#pragma once

#include <cstddef>
#include <cstdint>

namespace clawdin {

class LineAssembler {
public:
    using LineFn = void (*)(void* user, const char* line, size_t len);

    // `capacity` incluye el lugar del cero final: la línea más larga que se
    // entrega es capacity - 1 bytes.
    LineAssembler(char* buffer, size_t capacity, uint32_t stale_ms = 10000);

    // Entrega cada línea completa a `fn` (terminada en cero, sin el '\n').
    void Feed(const uint8_t* data, size_t n, uint32_t now_ms, LineFn fn, void* user);
    void Reset();
    void DiscardCurrentLine();

    size_t pending() const { return len_; }
    bool discarding() const { return discarding_; }
    size_t max_line() const { return cap_ > 0 ? cap_ - 1 : 0; }
    uint32_t lines_delivered() const { return delivered_; }
    uint32_t lines_dropped_too_long() const { return dropped_long_; }
    uint32_t partial_lines_dropped_stale() const { return dropped_stale_; }
    uint32_t lines_dropped_gap() const { return dropped_gap_; }

private:
    char* buf_;
    size_t cap_;
    uint32_t stale_ms_;
    size_t len_ = 0;
    bool discarding_ = false;
    bool has_last_ = false;
    uint32_t last_byte_ms_ = 0;
    uint32_t delivered_ = 0;
    uint32_t dropped_long_ = 0;
    uint32_t dropped_stale_ = 0;
    uint32_t dropped_gap_ = 0;
};

}  // namespace clawdin
