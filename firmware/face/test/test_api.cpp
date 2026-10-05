// API behaviour tests for FaceEngine (host build, no hardware).
// Build: python -m ziglang c++ -std=c++17 -O2 -w -ffp-contract=off -Iinclude src/clawdin_face.cpp test/test_api.cpp
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>

#include "clawdin_face.h"

using clawdin::FaceEngine;
using clawdin::Rgb;
using clawdin::Style;

// ---- Contador de reservas de memoria dinámica (para verificar que render() no reserva) ----
static long g_allocs = 0;
void* operator new(std::size_t n) {
  ++g_allocs;
  void* p = std::malloc(n ? n : 1);
  if (!p) std::abort();
  return p;
}
void* operator new[](std::size_t n) {
  ++g_allocs;
  void* p = std::malloc(n ? n : 1);
  if (!p) std::abort();
  return p;
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

// ---- Mini framework ----
static int g_checks = 0, g_failed = 0;
#define CHECK(cond)                                                          \
  do {                                                                       \
    ++g_checks;                                                              \
    if (!(cond)) {                                                           \
      ++g_failed;                                                            \
      std::printf("  FALLÓ %s:%d: %s\n", __FILE__, __LINE__, #cond);         \
    }                                                                        \
  } while (0)
#define CHECK_STR(a, b) CHECK((a) && (b) && std::strcmp((a), (b)) == 0)

struct Rect {
  int x, y, w, h;
  Rgb c;
  uint8_t a;
};
struct Frame {
  Rect r[4096];
  int n = 0;
  bool has(int x, int y) const {
    for (int i = 0; i < n; i++)
      if (r[i].x == x && r[i].y == y) return true;
    return false;
  }
  uint64_t hash() const {
    uint64_t h = 1469598103934665603ull;
    auto mix = [&](int v) {
      h ^= static_cast<uint32_t>(v);
      h *= 1099511628211ull;
    };
    mix(n);
    for (int i = 0; i < n; i++) {
      mix(r[i].x), mix(r[i].y), mix(r[i].w), mix(r[i].h);
      mix(r[i].c.r << 16 | r[i].c.g << 8 | r[i].c.b), mix(r[i].a);
    }
    return h;
  }
};
static void collect(void* user, int x, int y, int w, int h, Rgb c, uint8_t a) {
  Frame* f = static_cast<Frame*>(user);
  if (f->n < 4096) f->r[f->n++] = Rect{x, y, w, h, c, a};
}
static Frame g_frame;
static const Frame& renderTo(FaceEngine& e, uint32_t now) {
  g_frame.n = 0;
  e.render(now, collect, &g_frame);
  return g_frame;
}
static int px(double cells) {  // celda -> píxel a 466 px (Math.round de JS)
  const double v = cells * (466.0 / 24);
  double r = std::ceil(v);
  if (r - 0.5 > v) r -= 1;
  return static_cast<int>(r);
}

static void testGestureTable() {
  std::printf("tabla de gestos\n");
  CHECK(FaceEngine::gestureCount() == 40);
  CHECK_STR(FaceEngine::gestureId(0), "reposo");
  CHECK(FaceEngine::gestureId(-1) == nullptr);
  CHECK(FaceEngine::gestureId(40) == nullptr);
  int oneShots = 0;
  for (int i = 0; i < FaceEngine::gestureCount(); i++) {
    const char* id = FaceEngine::gestureId(i);
    CHECK(id != nullptr);
    for (int j = 0; j < i; j++) CHECK(std::strcmp(id, FaceEngine::gestureId(j)) != 0);
    if (FaceEngine::gestureIsOneShot(id)) oneShots++;
  }
  CHECK(oneShots == 20);
  CHECK(FaceEngine::gestureIsOneShot("risa"));
  CHECK(std::fabs(FaceEngine::gestureDuration("risa") - 2.5f) < 1e-6f);
  CHECK_STR(FaceEngine::gestureCategory("risa"), "conversacion");
  CHECK(!FaceEngine::gestureIsOneShot("reposo"));
  CHECK(!FaceEngine::gestureIsOneShot("no_existe"));
  CHECK(!FaceEngine::gestureIsOneShot(nullptr));
  CHECK(FaceEngine::gestureCategory("no_existe") == nullptr);
}

static void testUnknownIds() {
  std::printf("ids desconocidos\n");
  FaceEngine e;
  CHECK_STR(e.baseId(), "reposo");
  CHECK_STR(e.activeId(), "reposo");
  CHECK(!e.isOneShotPlaying());
  CHECK(!e.setBase("no_existe", 100));
  CHECK(!e.setBase(nullptr, 100));
  CHECK(!e.setBase("", 100));
  CHECK(!e.play("no_existe", 100));
  CHECK(!e.play(nullptr, 100));
  CHECK(!e.play("Reposo", 100));  // distingue mayúsculas
  CHECK_STR(e.baseId(), "reposo");
  CHECK(!e.isOneShotPlaying());
  // setBase no acepta gestos de una sola vez.
  CHECK(!e.setBase("aprobado", 100));
  CHECK_STR(e.baseId(), "reposo");
  CHECK(!e.isOneShotPlaying());
  // play con un persistente se comporta como setBase (igual que el mockup).
  CHECK(e.play("pensando", 200));
  CHECK_STR(e.baseId(), "pensando");
  CHECK(!e.isOneShotPlaying());
  // ...pero, como play() del mockup, corta el gesto de una sola vez en curso y no aplica su
  // 'after' (setBase() lo deja terminar).
  CHECK(e.play("aprobado", 300));
  CHECK(e.isOneShotPlaying());
  CHECK(e.play("hablando", 400));
  CHECK(!e.isOneShotPlaying());
  CHECK_STR(e.baseId(), "hablando");
  e.render(3000, nullptr, nullptr);  // mucho después del final de 'aprobado' (after: trabajando)
  CHECK_STR(e.baseId(), "hablando");
  // setBase durante un gesto de una sola vez no lo corta.
  CHECK(e.play("aprobado", 3100));
  CHECK(e.setBase("pensando", 3200));
  CHECK(e.isOneShotPlaying());
}

static void testOneShotReturn() {
  std::printf("gestos de una sola vez: vuelta a la base y 'after'\n");
  FaceEngine e;
  CHECK(e.setBase("pensando", 1000));
  CHECK(e.play("toque", 2000));
  CHECK(e.isOneShotPlaying());
  CHECK_STR(e.activeId(), "toque");
  renderTo(e, 2100);
  CHECK_STR(e.activeId(), "toque");
  renderTo(e, 2249);
  CHECK_STR(e.activeId(), "toque");
  renderTo(e, 2250);  // dur 0,25 s cumplida
  CHECK(!e.isOneShotPlaying());
  CHECK_STR(e.activeId(), "pensando");
  CHECK_STR(e.baseId(), "pensando");

  // Sin 'after': vuelve a la base que había.
  CHECK(e.setBase("escuchando", 3000));
  CHECK(e.play("sorprendido", 3100));
  renderTo(e, 4599);
  CHECK_STR(e.activeId(), "sorprendido");
  renderTo(e, 4600);
  CHECK_STR(e.activeId(), "escuchando");

  // Con 'after': aprobado pasa a trabajando.
  CHECK(e.play("aprobado", 5000));
  renderTo(e, 6599);
  CHECK_STR(e.activeId(), "aprobado");
  CHECK_STR(e.baseId(), "escuchando");
  renderTo(e, 6600);
  CHECK_STR(e.baseId(), "trabajando");
  CHECK_STR(e.activeId(), "trabajando");

  // risa (nuevo) vuelve a reposo por su 'after'.
  CHECK(e.setBase("hablando", 7000));
  CHECK(e.play("risa", 7000));
  renderTo(e, 9499);
  CHECK_STR(e.activeId(), "risa");
  renderTo(e, 9500);
  CHECK_STR(e.activeId(), "reposo");

  // Un gesto de una sola vez reemplaza al anterior (y su 'after' se pierde).
  CHECK(e.setBase("pensando", 10000));
  CHECK(e.play("aprobado", 10000));
  CHECK(e.play("mareado", 10500));
  CHECK_STR(e.activeId(), "mareado");
  renderTo(e, 13499);
  CHECK_STR(e.activeId(), "mareado");
  renderTo(e, 13500);
  CHECK_STR(e.activeId(), "pensando");

  // setBase durante un gesto de una sola vez no lo corta, y gana sobre el 'after'.
  CHECK(e.play("denegado", 14000));  // after: reposo
  CHECK(e.setBase("escuchando", 14200));
  CHECK_STR(e.activeId(), "denegado");
  CHECK_STR(e.baseId(), "escuchando");
  renderTo(e, 14300);
  CHECK_STR(e.activeId(), "denegado");
  renderTo(e, 15400);
  CHECK_STR(e.activeId(), "escuchando");
  // ...pero un play() posterior vuelve a respetar su 'after'.
  CHECK(e.play("tarea_lista", 16000));
  renderTo(e, 18400);
  CHECK_STR(e.baseId(), "reposo");
}

static void testTaps() {
  std::printf("toques: ojo izquierdo, ojo derecho y fuera de los ojos\n");
  // Ojo izquierdo: aprieta el ojo izquierdo (forma '>' en (7,9),(8,10),(7,11)).
  {
    FaceEngine e;
    e.setBase("reposo", 0);
    e.tap(8, 10, 1000);
    CHECK_STR(e.activeId(), "ay");
    const Frame& f = renderTo(e, 1100);
    CHECK(f.has(px(7), px(9)) && f.has(px(8), px(10)) && f.has(px(7), px(11)));
    CHECK(!f.has(px(16), px(9)));
  }
  // Ojo derecho: forma '<' en (16,9),(15,10),(16,11).
  {
    FaceEngine e;
    e.tap(16, 9, 1000);
    CHECK_STR(e.activeId(), "ay");
    const Frame& f = renderTo(e, 1100);
    CHECK(f.has(px(16), px(9)) && f.has(px(15), px(10)) && f.has(px(16), px(11)));
    CHECK(!f.has(px(7), px(9)));
  }
  // Fuera de los ojos y bordes (las desigualdades son estrictas, como en el mockup).
  {
    FaceEngine e;
    e.tap(12, 18, 1000);
    CHECK_STR(e.activeId(), "toque");
    renderTo(e, 1300);
    CHECK_STR(e.activeId(), "reposo");
    e.tap(6.5f, 10, 2000);
    CHECK_STR(e.activeId(), "toque");
    renderTo(e, 2300);
    e.tap(17.5f, 12.5f, 3000);
    CHECK_STR(e.activeId(), "toque");
    // Durante 'toque' un toque en el ojo pasa a 'ay'.
    e.tap(8, 10, 3100);
    CHECK_STR(e.activeId(), "ay");
  }
  // Se ignora durante otro gesto de una sola vez.
  {
    FaceEngine e;
    e.play("sorprendido", 1000);
    e.tap(8, 10, 1100);
    CHECK_STR(e.activeId(), "sorprendido");
    e.tap(12, 18, 1200);
    CHECK_STR(e.activeId(), "sorprendido");
  }
}

static void testFrameStructure() {
  std::printf("estructura del cuadro: fondo, tamaño, estilos y velo\n");
  FaceEngine e;
  const Frame& f = renderTo(e, 1000);
  CHECK(f.n > 1);
  CHECK(f.r[0].x == 0 && f.r[0].y == 0 && f.r[0].w == 466 && f.r[0].h == 466 && f.r[0].a == 255);
  CHECK(f.r[0].c.r == 0 && f.r[0].c.g == 0 && f.r[0].c.b == 0);
  CHECK(f.r[1].c.r == 0xD9 && f.r[1].c.g == 0x77 && f.r[1].c.b == 0x57);  // ojos naranjas
  e.setStyle(Style::OrangeBody);
  CHECK(e.style() == Style::OrangeBody);
  const Frame& g = renderTo(e, 1016);
  CHECK(g.r[0].c.r == 0xD9 && g.r[0].c.g == 0x77 && g.r[0].c.b == 0x57);  // cuerpo naranja
  CHECK(g.r[1].c.r == 0x14 && g.r[1].c.g == 0x14 && g.r[1].c.b == 0x13);

  FaceEngine small(240);
  const Frame& s = renderTo(small, 1000);
  CHECK(s.r[0].w == 240 && s.r[0].h == 240);
  for (int i = 1; i < s.n; i++) CHECK(s.r[i].x >= 0 && s.r[i].x + s.r[i].w <= 240);

  // Velo de atenuación: foco usa DIM 0,6 -> último rectángulo negro con alfa 0,4.
  FaceEngine fo;
  fo.setBase("foco", 0);
  const Frame& d = renderTo(fo, 2000);
  const Rect& last = d.r[d.n - 1];
  CHECK(last.w == 466 && last.h == 466 && last.c.r == 0 && last.a == 102);
  // Sin velo en reposo.
  FaceEngine re;
  const Frame& r = renderTo(re, 2000);
  CHECK(!(r.r[r.n - 1].w == 466 && r.n > 1));

  // render con fill nulo solo avanza el estado.
  FaceEngine nf;
  nf.play("toque", 0);
  nf.render(100, nullptr, nullptr);
  nf.render(300, nullptr, nullptr);
  CHECK(!nf.isOneShotPlaying());
}

static uint64_t runHash(uint32_t seed, const char* base, uint32_t start, int frames) {
  FaceEngine e;
  e.setSeed(seed);
  e.setBase(base, start);
  uint64_t h = 0;
  for (int k = 0; k < frames; k++) h = h * 31 + renderTo(e, start + static_cast<uint32_t>(k) * 16u).hash();
  return h;
}

static void testDeterminism() {
  std::printf("semilla determinística y desborde de uint32\n");
  CHECK(runHash(42, "pensando", 1000, 700) == runHash(42, "pensando", 1000, 700));
  CHECK(runHash(42, "pensando", 1000, 700) != runHash(43, "pensando", 1000, 700));
  // 'pensando' depende solo del tiempo del gesto y del parpadeo: tiene que dar lo mismo
  // arrancando justo antes del desborde de uint32 que arrancando en 1000.
  CHECK(runHash(7, "pensando", 0xFFFFF000u, 700) == runHash(7, "pensando", 1000, 700));
  FaceEngine e;
  e.setBase("reposo", 0xFFFFFF00u);
  e.play("toque", 0xFFFFFFF0u);
  renderTo(e, 0xFFFFFFFFu);
  CHECK_STR(e.activeId(), "toque");
  renderTo(e, 0x00000100u);  // 0x110 ms después: ya terminó
  CHECK_STR(e.activeId(), "reposo");
}

static int countColor(const Frame& f, uint8_t a) {
  int n = 0;
  for (int i = 0; i < f.n; i++) n += f.r[i].a == a;
  return n;
}

static void testRealInputs() {
  std::printf("niveles de audio reales, hora local y extensiones\n");
  // Micrófono: alto total de las 5 barras de 'escuchando'.
  auto barsHeight = [](float level) {
    FaceEngine e;
    if (level > -2) e.setMicLevel(level);
    e.setBase("escuchando", 0);
    const Frame& f = renderTo(e, 2000);
    int h = 0;
    for (int i = 0; i < f.n; i++)
      if (f.r[i].y + f.r[i].h == px(18.5) || f.r[i].y + f.r[i].h == px(18.5) + 1) h += f.r[i].h;
    return h;
  };
  const int quiet = barsHeight(0), loud = barsHeight(1);
  CHECK(quiet > 0 && loud > quiet * 2);
  CHECK(barsHeight(-1) == barsHeight(-5));  // negativo = sintético, igual que nunca haberlo llamado

  // Voz: con nivel 0 la boca es chica (ancho 3 celdas), con nivel 1 alta (ancho 2 celdas).
  auto mouthWidth = [](float level) {
    FaceEngine e;
    e.setSpeakLevel(level);
    e.setBase("hablando", 0);
    const Frame& f = renderTo(e, 3000);
    return f.r[1].w;  // la boca es lo primero que dibuja
  };
  CHECK(mouthWidth(0) == px(13.5) - px(10.5));
  CHECK(mouthWidth(1) == px(13) - px(11));

  // Reloj: el punto de la hora (alfa 0,8 = 204) cambia de lugar con setLocalTime.
  FaceEngine a, b;
  a.setLocalTime(3, 0, 0);
  b.setLocalTime(9, 0, 0);
  a.setBase("reloj", 0);
  b.setBase("reloj", 0);
  int ax = -1, bx = -1;
  {
    const Frame& f = renderTo(a, 1000);
    for (int i = 0; i < f.n; i++)
      if (f.r[i].a == 204) ax = f.r[i].x;
    CHECK(countColor(f, 204) == 1);
  }
  {
    const Frame& f = renderTo(b, 1000);
    for (int i = 0; i < f.n; i++)
      if (f.r[i].a == 204) bx = f.r[i].x;
  }
  CHECK(ax > 233 && bx < 233);  // las 3 a la derecha, las 9 a la izquierda

  // Extensiones: nivel, código y herramienta cambian el dibujo; valores inválidos se ignoran.
  auto hashOf = [](FaceEngine& e, const char* id, uint32_t at) {
    e.play(id, 0);
    if (!FaceEngine::gestureIsOneShot(id)) e.setBase(id, 0);
    return renderTo(e, at).hash();
  };
  FaceEngine d1, d2, d3;
  d2.setLevel(7);
  CHECK(hashOf(d1, "subir_nivel", 1500) != hashOf(d2, "subir_nivel", 1500));
  d3.setPairingCode("12345");  // 5 dígitos: se ignora
  FaceEngine d4;
  CHECK(hashOf(d3, "codigo", 2000) == hashOf(d4, "codigo", 2000));
  FaceEngine d5;
  d5.setPairingCode("123456");
  FaceEngine d6;
  CHECK(hashOf(d5, "codigo", 2000) != hashOf(d6, "codigo", 2000));
  FaceEngine t0, t2;
  t0.setApprovalTool(0);
  t2.setApprovalTool(2);
  CHECK(hashOf(t0, "esperando", 500) != hashOf(t2, "esperando", 500));
}

static void testNoHeap() {
  std::printf("sin memoria dinámica\n");
  FaceEngine e;  // en la pila
  const long before = g_allocs;
  for (int i = 0; i < FaceEngine::gestureCount(); i++) {
    const char* id = FaceEngine::gestureId(i);
    if (FaceEngine::gestureIsOneShot(id))
      e.play(id, static_cast<uint32_t>(i) * 5000u);
    else
      e.setBase(id, static_cast<uint32_t>(i) * 5000u);
    for (int k = 0; k < 300; k++) renderTo(e, static_cast<uint32_t>(i) * 5000u + static_cast<uint32_t>(k) * 16u);
  }
  e.setMicLevel(0.5f);
  e.setSpeakLevel(0.5f);
  e.setPointer(3, 4, true, 300000);
  e.tap(8, 10, 300001);
  e.setLevel(3);
  e.setGlance(4, "250K");
  e.setUpdateProgress(0.5f);
  e.setFocusRemaining(0.25f);
  e.setVolume(0.3f);
  renderTo(e, 300100);
  CHECK(g_allocs == before);
}

int main() {
  testGestureTable();
  testUnknownIds();
  testOneShotReturn();
  testTaps();
  testFrameStructure();
  testDeterminism();
  testRealInputs();
  testNoHeap();
  std::printf("%d verificaciones, %d fallidas\n", g_checks, g_failed);
  std::printf(g_failed ? "FALLÓ\n" : "OK\n");
  return g_failed ? 1 : 0;
}
