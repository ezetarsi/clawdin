// ByteRing: cola de bytes de un productor y un consumidor, sin locks.
//
// En el aparato, el productor es la tarea de NimBLE (cada escritura de la PC
// a la característica RX) y el consumidor la tarea clawdin_ble, que arma las
// líneas. El buffer lo pone quien la usa (en PSRAM).
//
// Un pedazo perdido no se puede tapar: si se pegara lo de antes con lo de
// después, podría quedar otra línea que también es JSON válido (por ejemplo,
// un "hint" sin la parte destructiva). Por eso, cuando una escritura no entra
// (o el productor avisa que perdió bytes con MarkLost), la cola marca un
// HUECO en esa posición y tira todo lo que llegue después hasta que el
// consumidor lo vea: Read() entrega hasta el hueco y avisa (at_gap); el
// consumidor descarta la línea a medias (LineAssembler::DiscardCurrentLine)
// y recién ahí llama a ClearGap() para que se vuelva a escribir.
//
// C++17 puro (std::atomic), sin ESP-IDF; probada en la PC.
#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace clawdin {

class ByteRing {
public:
    ByteRing() = default;
    ByteRing(uint8_t* buffer, uint32_t capacity) { Init(buffer, capacity); }

    // La capacidad se redondea para abajo a una potencia de 2: así los
    // contadores pueden dar la vuelta (2^32) sin desalinear el índice.
    void Init(uint8_t* buffer, uint32_t capacity) {
        uint32_t cap = 0;
        if (buffer != nullptr && capacity > 0) {
            cap = 1;
            while (cap <= capacity / 2) cap <<= 1;
        }
        buf_ = buffer;
        cap_ = cap;
        head_.store(0, std::memory_order_relaxed);
        tail_.store(0, std::memory_order_relaxed);
        gap_at_.store(0, std::memory_order_relaxed);
        gap_.store(false, std::memory_order_relaxed);
    }

    // Productor. Devuelve false (y no escribe nada) si no entra entero o si
    // hay un hueco que el consumidor todavía no vio; en los dos casos los
    // bytes se cuentan como perdidos y queda (o sigue) el hueco.
    bool Write(const uint8_t* data, size_t n) {
        if (n == 0) return true;
        if (gap_.load(std::memory_order_acquire)) {
            dropped_bytes_.fetch_add(static_cast<uint32_t>(n), std::memory_order_relaxed);
            return false;
        }
        const uint32_t head = head_.load(std::memory_order_relaxed);
        const uint32_t tail = tail_.load(std::memory_order_acquire);
        if (cap_ == 0 || n > cap_ - (head - tail)) {
            MarkLost(n);
            return false;
        }
        for (size_t i = 0; i < n; i++) buf_[(head + static_cast<uint32_t>(i)) & (cap_ - 1)] = data[i];
        head_.store(head + static_cast<uint32_t>(n), std::memory_order_release);
        return true;
    }

    // Productor: se perdieron `n` bytes antes de llegar a la cola (por
    // ejemplo, no se pudo copiar el mbuf). Deja el hueco igual que Write.
    void MarkLost(size_t n) {
        if (!gap_.load(std::memory_order_acquire)) {
            gap_at_.store(head_.load(std::memory_order_relaxed), std::memory_order_relaxed);
            gap_.store(true, std::memory_order_release);
            gaps_.fetch_add(1, std::memory_order_relaxed);
        }
        dropped_bytes_.fetch_add(static_cast<uint32_t>(n), std::memory_order_relaxed);
    }

    // Consumidor. Devuelve cuántos bytes copió en `out`, nunca más allá de un
    // hueco. *at_gap queda en true cuando lo que sigue es el hueco: el
    // consumidor tiene que descartar la línea en curso y llamar a ClearGap().
    size_t Read(uint8_t* out, size_t max, bool* at_gap = nullptr) {
        const uint32_t tail = tail_.load(std::memory_order_relaxed);
        const uint32_t head = head_.load(std::memory_order_acquire);
        const bool gap = gap_.load(std::memory_order_acquire);
        // Con el hueco marcado, el productor ya no escribe: head == gap_at_.
        const uint32_t end = gap ? gap_at_.load(std::memory_order_relaxed) : head;
        size_t n = (head - tail) < (end - tail) ? head - tail : end - tail;
        if (n > max) n = max;
        for (size_t i = 0; i < n; i++) out[i] = buf_[(tail + static_cast<uint32_t>(i)) & (cap_ - 1)];
        tail_.store(tail + static_cast<uint32_t>(n), std::memory_order_release);
        if (at_gap != nullptr) *at_gap = gap && tail + static_cast<uint32_t>(n) == end;
        return n;
    }

    // Consumidor: ya descartó la línea cortada; se puede volver a escribir.
    void ClearGap() { gap_.store(false, std::memory_order_release); }

    // Consumidor: tira lo que haya (y el hueco, si había).
    void Clear() {
        tail_.store(head_.load(std::memory_order_acquire), std::memory_order_release);
        gap_.store(false, std::memory_order_release);
    }

    size_t size() const {
        return head_.load(std::memory_order_acquire) - tail_.load(std::memory_order_acquire);
    }
    uint32_t capacity() const { return cap_; }
    bool has_gap() const { return gap_.load(std::memory_order_acquire); }
    uint32_t dropped_bytes() const { return dropped_bytes_.load(std::memory_order_relaxed); }
    uint32_t gaps() const { return gaps_.load(std::memory_order_relaxed); }

private:
    uint8_t* buf_ = nullptr;
    uint32_t cap_ = 0;
    std::atomic<uint32_t> head_{0};  // contadores que dan la vuelta solos
    std::atomic<uint32_t> tail_{0};
    std::atomic<uint32_t> gap_at_{0};
    std::atomic<bool> gap_{false};
    std::atomic<uint32_t> dropped_bytes_{0};
    std::atomic<uint32_t> gaps_{0};
};

}  // namespace clawdin
