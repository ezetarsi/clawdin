// Reference SHA-256 and HMAC-SHA256 (FIPS 180-4, RFC 2104) for the host tests
// of the relay. On the device the HMAC comes from PSA crypto (relay_esp.cc).
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace sha256ref {

struct Ctx {
    uint32_t h[8];
    uint8_t buf[64];
    size_t buf_len;
    uint64_t total;
};

inline uint32_t Rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

inline void Block(Ctx* c, const uint8_t* p) {
    static const uint32_t k[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t w[64];
    for (int i = 0; i < 16; i++) {
        w[i] = (uint32_t(p[4 * i]) << 24) | (uint32_t(p[4 * i + 1]) << 16) | (uint32_t(p[4 * i + 2]) << 8) |
               uint32_t(p[4 * i + 3]);
    }
    for (int i = 16; i < 64; i++) {
        const uint32_t s0 = Rotr(w[i - 15], 7) ^ Rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
        const uint32_t s1 = Rotr(w[i - 2], 17) ^ Rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = c->h[0], b = c->h[1], cc = c->h[2], d = c->h[3];
    uint32_t e = c->h[4], f = c->h[5], g = c->h[6], h = c->h[7];
    for (int i = 0; i < 64; i++) {
        const uint32_t s1 = Rotr(e, 6) ^ Rotr(e, 11) ^ Rotr(e, 25);
        const uint32_t ch = (e & f) ^ (~e & g);
        const uint32_t t1 = h + s1 + ch + k[i] + w[i];
        const uint32_t s0 = Rotr(a, 2) ^ Rotr(a, 13) ^ Rotr(a, 22);
        const uint32_t maj = (a & b) ^ (a & cc) ^ (b & cc);
        const uint32_t t2 = s0 + maj;
        h = g;
        g = f;
        f = e;
        e = d + t1;
        d = cc;
        cc = b;
        b = a;
        a = t1 + t2;
    }
    c->h[0] += a; c->h[1] += b; c->h[2] += cc; c->h[3] += d;
    c->h[4] += e; c->h[5] += f; c->h[6] += g; c->h[7] += h;
}

inline void Init(Ctx* c) {
    static const uint32_t iv[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::memcpy(c->h, iv, sizeof(iv));
    c->buf_len = 0;
    c->total = 0;
}

inline void Update(Ctx* c, const uint8_t* data, size_t len) {
    c->total += len;
    while (len > 0) {
        const size_t take = (64 - c->buf_len) < len ? (64 - c->buf_len) : len;
        std::memcpy(c->buf + c->buf_len, data, take);
        c->buf_len += take;
        data += take;
        len -= take;
        if (c->buf_len == 64) {
            Block(c, c->buf);
            c->buf_len = 0;
        }
    }
}

inline void Final(Ctx* c, uint8_t out[32]) {
    const uint64_t bits = c->total * 8;
    const uint8_t pad = 0x80;
    const uint8_t zero = 0;
    Update(c, &pad, 1);
    while (c->buf_len != 56) Update(c, &zero, 1);
    uint8_t len_be[8];
    for (int i = 0; i < 8; i++) len_be[i] = uint8_t(bits >> (56 - 8 * i));
    Update(c, len_be, 8);
    for (int i = 0; i < 8; i++) {
        out[4 * i] = uint8_t(c->h[i] >> 24);
        out[4 * i + 1] = uint8_t(c->h[i] >> 16);
        out[4 * i + 2] = uint8_t(c->h[i] >> 8);
        out[4 * i + 3] = uint8_t(c->h[i]);
    }
}

inline void Hash(const uint8_t* data, size_t len, uint8_t out[32]) {
    Ctx c;
    Init(&c);
    Update(&c, data, len);
    Final(&c, out);
}

inline bool Hmac(const uint8_t* key, size_t key_len, const uint8_t* data, size_t len, uint8_t out[32]) {
    uint8_t k[64] = {};
    if (key_len > 64) {
        Hash(key, key_len, k);
    } else {
        std::memcpy(k, key, key_len);
    }
    uint8_t ipad[64], opad[64];
    for (int i = 0; i < 64; i++) {
        ipad[i] = uint8_t(k[i] ^ 0x36);
        opad[i] = uint8_t(k[i] ^ 0x5c);
    }
    uint8_t inner[32];
    Ctx c;
    Init(&c);
    Update(&c, ipad, 64);
    Update(&c, data, len);
    Final(&c, inner);
    Init(&c);
    Update(&c, opad, 64);
    Update(&c, inner, 32);
    Final(&c, out);
    return true;
}

}  // namespace sha256ref
