// Renders FaceEngine frames to a PNG contact sheet on the PC (no hardware needed), with the
// round 466 px mask of the AMOLED. Handy to review gestures without flashing the board.
// Usage: face_snapshot <out.png> <style 0|1> <gesture> <ms> [<ms> ...]
//   e.g. face_snapshot risa.png 0 risa 0 100 300 800 1700 2400
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "clawdin_face.h"

namespace {

constexpr int kSize = 466;
constexpr int kPad = 8;

struct Canvas {
  int w, h;
  unsigned char* px;  // RGB888
};

struct Target {
  Canvas* cv;
  int ox, oy;
};

void blend(void* user, int x, int y, int w, int h, clawdin::Rgb c, uint8_t a) {
  Target* t = static_cast<Target*>(user);
  if (a == 0) return;
  const int x0 = x < 0 ? 0 : x, y0 = y < 0 ? 0 : y;
  const int x1 = x + w > kSize ? kSize : x + w, y1 = y + h > kSize ? kSize : y + h;
  for (int yy = y0; yy < y1; yy++) {
    unsigned char* row = t->cv->px + ((t->oy + yy) * t->cv->w + t->ox) * 3;
    for (int xx = x0; xx < x1; xx++) {
      unsigned char* p = row + xx * 3;
      p[0] = static_cast<unsigned char>((c.r * a + p[0] * (255 - a) + 127) / 255);
      p[1] = static_cast<unsigned char>((c.g * a + p[1] * (255 - a) + 127) / 255);
      p[2] = static_cast<unsigned char>((c.b * a + p[2] * (255 - a) + 127) / 255);
    }
  }
}

uint32_t crcTable[256];
void initCrc() {
  for (uint32_t n = 0; n < 256; n++) {
    uint32_t c = n;
    for (int k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320u ^ (c >> 1) : c >> 1;
    crcTable[n] = c;
  }
}
uint32_t crc(const unsigned char* b, size_t n, uint32_t c = 0xFFFFFFFFu) {
  for (size_t i = 0; i < n; i++) c = crcTable[(c ^ b[i]) & 0xFF] ^ (c >> 8);
  return c;
}
void put32(FILE* f, uint32_t v) {
  const unsigned char b[4] = {static_cast<unsigned char>(v >> 24), static_cast<unsigned char>(v >> 16),
                              static_cast<unsigned char>(v >> 8), static_cast<unsigned char>(v)};
  std::fwrite(b, 1, 4, f);
}
void chunk(FILE* f, const char* type, const unsigned char* data, uint32_t n) {
  put32(f, n);
  unsigned char* buf = static_cast<unsigned char*>(std::malloc(n + 4));
  std::memcpy(buf, type, 4);
  if (n) std::memcpy(buf + 4, data, n);
  std::fwrite(buf, 1, n + 4, f);
  put32(f, crc(buf, n + 4) ^ 0xFFFFFFFFu);
  std::free(buf);
}

// PNG con deflate "stored" (sin compresión): simple y suficiente para una vista previa.
bool writePng(const char* path, const Canvas& cv) {
  initCrc();
  const size_t raw = static_cast<size_t>(cv.h) * (1 + cv.w * 3);
  const size_t blocks = (raw + 65534) / 65535;
  const size_t zn = 2 + raw + blocks * 5 + 4;
  unsigned char* z = static_cast<unsigned char*>(std::malloc(zn));
  unsigned char* line = static_cast<unsigned char*>(std::malloc(raw));
  for (int y = 0; y < cv.h; y++) {
    line[y * (1 + cv.w * 3)] = 0;
    std::memcpy(line + y * (1 + cv.w * 3) + 1, cv.px + y * cv.w * 3, cv.w * 3);
  }
  size_t o = 0;
  z[o++] = 0x78;
  z[o++] = 0x01;
  uint32_t s1 = 1, s2 = 0;
  for (size_t i = 0; i < raw; i++) {
    s1 = (s1 + line[i]) % 65521;
    s2 = (s2 + s1) % 65521;
  }
  for (size_t done = 0; done < raw;) {
    const size_t n = raw - done > 65535 ? 65535 : raw - done;
    z[o++] = done + n == raw ? 1 : 0;
    z[o++] = static_cast<unsigned char>(n);
    z[o++] = static_cast<unsigned char>(n >> 8);
    z[o++] = static_cast<unsigned char>(~n);
    z[o++] = static_cast<unsigned char>(~n >> 8);
    std::memcpy(z + o, line + done, n);
    o += n;
    done += n;
  }
  const uint32_t ad = (s2 << 16) | s1;
  z[o++] = static_cast<unsigned char>(ad >> 24);
  z[o++] = static_cast<unsigned char>(ad >> 16);
  z[o++] = static_cast<unsigned char>(ad >> 8);
  z[o++] = static_cast<unsigned char>(ad);
  FILE* f = std::fopen(path, "wb");
  if (!f) return false;
  const unsigned char sig[8] = {0x89, 'P', 'N', 'G', 0x0D, 0x0A, 0x1A, 0x0A};
  std::fwrite(sig, 1, 8, f);
  unsigned char ihdr[13];
  const uint32_t W = static_cast<uint32_t>(cv.w), H = static_cast<uint32_t>(cv.h);
  ihdr[0] = W >> 24, ihdr[1] = W >> 16, ihdr[2] = W >> 8, ihdr[3] = W;
  ihdr[4] = H >> 24, ihdr[5] = H >> 16, ihdr[6] = H >> 8, ihdr[7] = H;
  ihdr[8] = 8, ihdr[9] = 2, ihdr[10] = 0, ihdr[11] = 0, ihdr[12] = 0;
  chunk(f, "IHDR", ihdr, 13);
  chunk(f, "IDAT", z, static_cast<uint32_t>(o));
  chunk(f, "IEND", nullptr, 0);
  std::fclose(f);
  std::free(z);
  std::free(line);
  return true;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc < 5) {
    std::fprintf(stderr, "uso: face_snapshot <out.png> <estilo 0|1> <gesto> <ms> [<ms> ...]\n");
    return 2;
  }
  const int style = std::atoi(argv[2]);
  const char* id = argv[3];
  const int n = argc - 4;
  Canvas cv{n * (kSize + kPad) + kPad, kSize + 2 * kPad, nullptr};
  cv.px = static_cast<unsigned char*>(std::calloc(static_cast<size_t>(cv.w) * cv.h * 3, 1));
  for (int i = 0; i < cv.w * cv.h * 3; i++) cv.px[i] = 0x1B;  // bisel gris como el mockup

  const uint32_t start = 100000;
  for (int k = 0; k < n; k++) {
    const uint32_t at = static_cast<uint32_t>(std::atoi(argv[4 + k]));
    clawdin::FaceEngine e;
    e.setStyle(style ? clawdin::Style::OrangeBody : clawdin::Style::FloatingEyes);
    e.setSeed(1);
    const bool ok = clawdin::FaceEngine::gestureIsOneShot(id) ? e.play(id, start) : e.setBase(id, start);
    if (!ok) {
      std::fprintf(stderr, "gesto desconocido: %s\n", id);
      return 1;
    }
    Target t{&cv, kPad + k * (kSize + kPad), kPad};
    // Avanza cuadro a cuadro (como en el equipo) hasta el instante pedido; se dibuja el último.
    for (uint32_t ms = 0; ms + 33 < at; ms += 33) e.render(start + ms, nullptr, nullptr);
    e.render(start + at, blend, &t);
    // Máscara redonda de la pantalla.
    for (int y = 0; y < kSize; y++)
      for (int x = 0; x < kSize; x++) {
        const double dx = x + 0.5 - kSize / 2.0, dy = y + 0.5 - kSize / 2.0;
        if (dx * dx + dy * dy > (kSize / 2.0) * (kSize / 2.0)) {
          unsigned char* p = cv.px + ((t.oy + y) * cv.w + t.ox + x) * 3;
          p[0] = p[1] = p[2] = 0x1B;
        }
      }
  }
  if (!writePng(argv[1], cv)) {
    std::fprintf(stderr, "no pude escribir %s\n", argv[1]);
    return 1;
  }
  std::printf("%s: %d cuadros de %s\n", argv[1], n, id);
  return 0;
}
