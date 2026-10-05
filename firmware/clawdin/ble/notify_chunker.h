// NotifyChunker: manda una línea a la PC en pedazos de MTU - 3 bytes (cada
// notificación de TX lleva uno) sin dejarla nunca pegada a la siguiente.
//
// La PC junta bytes hasta el '\n'. Si una línea queda a medias (se mandaron
// algunos pedazos y después NimBLE no pudo más), lo próximo que mandemos se
// pegaría a esa basura y la PC tiraría las dos: por ejemplo, la decisión de
// un permiso, que el aparato daría por mandada. Por eso, después de una línea
// cortada, lo primero que sale es un "\n" suelto: la PC descarta el pedazo
// como una línea inválida y la siguiente llega limpia. Si ni el "\n" sale, la
// línea nueva tampoco (Send devuelve false y se reintenta la próxima vez).
//
// C++17 puro, header-only, sin ESP-IDF; probado en la PC (test_ble_parts.cc).
#pragma once

#include <cstddef>
#include <cstdint>

namespace clawdin {

class NotifyChunker {
public:
    // Manda un pedazo; true si salió.
    using ChunkFn = bool (*)(void* user, const char* data, size_t n);

    // Manda `line` (con su '\n' final) en pedazos de hasta `max_chunk`
    // bytes. Devuelve true sólo si salió entera.
    bool Send(const char* line, size_t len, size_t max_chunk, ChunkFn fn, void* user) {
        if (fn == nullptr || max_chunk == 0) return false;
        if (broken_) {
            if (!fn(user, "\n", 1)) return false;  // sigue rota: no mandamos nada encima
            broken_ = false;
            resyncs_++;
        }
        size_t offset = 0;
        while (offset < len) {
            const size_t n = len - offset < max_chunk ? len - offset : max_chunk;
            if (!fn(user, line + offset, n)) {
                if (offset > 0) broken_ = true;  // quedó media línea del otro lado
                return false;
            }
            offset += n;
        }
        return true;
    }

    // Conexión nueva: la PC empieza de cero.
    void Reset() { broken_ = false; }

    bool broken() const { return broken_; }
    uint32_t resyncs() const { return resyncs_; }

private:
    bool broken_ = false;
    uint32_t resyncs_ = 0;
};

}  // namespace clawdin
