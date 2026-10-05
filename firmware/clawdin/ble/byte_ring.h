// ByteRing: cola de bytes de un productor y un consumidor, sin locks.
//
// En el aparato, el productor es la tarea de NimBLE (cada escritura de la PC
// a la característica RX) y el consumidor la tarea clawdin_ble, que arma las
// líneas. El buffer lo pone quien la usa (en PSRAM). Una escritura entra
// entera o no entra (se cuenta): un pedazo perdido rompe esa línea, y el
// LineAssembler se recupera en el próximo '\n'.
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
    }

    // Productor. Devuelve false (y no escribe nada) si no entra entero.
    bool Write(const uint8_t* data, size_t n) {
        if (n == 0) return true;
        const uint32_t head = head_.load(std::memory_order_relaxed);
        const uint32_t tail = tail_.load(std::memory_order_acquire);
        if (cap_ == 0 || n > cap_ - (head - tail)) {
            dropped_bytes_.fetch_add(static_cast<uint32_t>(n), std::memory_order_relaxed);
            return false;
        }
        for (size_t i = 0; i < n; i++) buf_[(head + static_cast<uint32_t>(i)) & (cap_ - 1)] = data[i];
        head_.store(head + static_cast<uint32_t>(n), std::memory_order_release);
        return true;
    }

    // Consumidor. Devuelve cuántos bytes copió en `out`.
    size_t Read(uint8_t* out, size_t max) {
        const uint32_t tail = tail_.load(std::memory_order_relaxed);
        const uint32_t head = head_.load(std::memory_order_acquire);
        size_t n = head - tail;
        if (n > max) n = max;
        for (size_t i = 0; i < n; i++) out[i] = buf_[(tail + static_cast<uint32_t>(i)) & (cap_ - 1)];
        tail_.store(tail + static_cast<uint32_t>(n), std::memory_order_release);
        return n;
    }

    // Consumidor: tira lo que haya.
    void Clear() { tail_.store(head_.load(std::memory_order_acquire), std::memory_order_release); }

    size_t size() const {
        return head_.load(std::memory_order_acquire) - tail_.load(std::memory_order_acquire);
    }
    uint32_t capacity() const { return cap_; }
    uint32_t dropped_bytes() const { return dropped_bytes_.load(std::memory_order_relaxed); }

private:
    uint8_t* buf_ = nullptr;
    uint32_t cap_ = 0;
    std::atomic<uint32_t> head_{0};  // contadores que dan la vuelta solos
    std::atomic<uint32_t> tail_{0};
    std::atomic<uint32_t> dropped_bytes_{0};
};

}  // namespace clawdin
