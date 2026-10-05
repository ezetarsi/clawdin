// Clawdin face engine. Port 1:1 de design/mockup/clawd_face_v2.widget.html.
//
// Reglas del port (el test de paridad las verifica cuadro por cuadro):
// - Todo en double y con el mismo orden de operaciones que el JS, para que IEEE 754 dé
//   exactamente los mismos números. No compilar con -ffast-math ni con contracción de FMA
//   (usar -ffp-contract=off en clang/gcc de escritorio).
// - Math.round con la semántica de JS (empates hacia +infinito), % de JS = fmod (conserva el
//   signo), Math.max(1, x1 - x0) para los tamaños y alfa recortado a [0, 1].
// - Sin memoria dinámica: tablas constantes y estado dentro de FaceEngine.
#include "clawdin_face.h"

#include <cmath>
#include <cstring>
#include <initializer_list>

namespace clawdin {
namespace {

constexpr double kPi = 3.141592653589793;  // Math.PI
constexpr int kGrid = 24;                  // N en el mockup

// ---------------------------------------------------------------------------------------------
// Paleta
// ---------------------------------------------------------------------------------------------
enum Pc : uint8_t { FG = 0, BG, HI, AL, RU, AG, kPcCount };

struct Palette {
  Rgb c[kPcCount];
};

// pal() del mockup. Estilo 0: fondo negro y ojos naranjas. Estilo 1: cuerpo naranja.
const Palette kPalettes[2] = {
    {{{217, 119, 87},     // fg  #D97757
      {0, 0, 0},          // bg  #000
      {240, 238, 230},    // hi  #F0EEE6
      {229, 72, 77},      // al  #E5484D
      {242, 160, 138},    // ru  #F2A08A
      {106, 155, 204}}},  // ag  #6A9BCC
    {{{20, 20, 19},       // fg  #141413
      {217, 119, 87},     // bg  #D97757
      {240, 238, 230},    // hi  #F0EEE6
      {20, 20, 19},       // al  #141413
      {184, 69, 42},      // ru  #B8452A
      {240, 238, 230}}},  // ag  #F0EEE6
};

const Rgb kBlack = {0, 0, 0};

// ---------------------------------------------------------------------------------------------
// Helpers con semántica de JS
// ---------------------------------------------------------------------------------------------
// Math.round: redondea al entero más cercano y los empates van hacia +infinito.
// Equivale a floor(x + 0.5) salvo en los bordes donde x + 0.5 se redondea mal en double.
inline double jsRound(double x) {
  double r = std::ceil(x);
  if (r - 0.5 > x) r -= 1.0;
  return r;
}

// Math.max / Math.min de dos números (sin NaN en este código).
inline double jmax(double a, double b) { return a > b ? a : b; }
inline double jmin(double a, double b) { return a < b ? a : b; }

// cl(v) = Math.max(0, Math.min(1, v)). NaN pasa de largo igual que en JS.
inline double cl(double v) { return v < 0 ? 0.0 : (v > 1 ? 1.0 : v); }

// Easings del mockup.
inline double eo(double k) { return 1 - (1 - k) * (1 - k); }
inline double ob(double k) {
  const double a = 1.70158;
  return 1 + (a + 1) * std::pow(k - 1, 3) + a * std::pow(k - 1, 2);
}

// hsh(n): ruido determinístico del mockup.
inline double hsh(double n) {
  const double s = std::sin(n * 91.7 + 3.1) * 4375.85;
  return s - std::floor(s);
}

// Math.hypot de V8 (suma de Kahan sobre los cuadrados normalizados por el máximo).
inline double jsHypot(double a, double b) {
  a = std::fabs(a);
  b = std::fabs(b);
  const double mx = a > b ? a : b;
  if (mx == 0) return 0;
  if (std::isinf(mx)) return mx;
  double sum = 0, comp = 0;
  for (double v : {a, b}) {
    const double n = v / mx;
    const double summand = n * n - comp;
    const double prelim = sum + summand;
    comp = (prelim - sum) - summand;
    sum = prelim;
  }
  return std::sqrt(sum) * mx;
}

inline uint8_t alpha8(double al) {
  if (al != al) return 255;  // canvas ignora un globalAlpha NaN y queda en 1
  const double v = std::floor(al * 255.0 + 0.5);
  return static_cast<uint8_t>(v < 0 ? 0 : (v > 255 ? 255 : v));
}

// ---------------------------------------------------------------------------------------------
// Glifos (mismos dibujos que el mockup)
// ---------------------------------------------------------------------------------------------
struct Glyph {
  const char* const* rows;
  int n;
};

template <int N>
constexpr Glyph mk(const char* const (&rows)[N]) {
  return Glyph{rows, N};
}

const char* const kHeartRows[] = {".#.#.", "#####", "#####", ".###.", "..#.."};
const char* const kHsRows[] = {"#.#", "###", ".#."};
const char* const kQmRows[] = {"###", "..#", ".##", "...", ".#."};
const char* const kZzRows[] = {"####", "..#.", ".#..", "####"};
const char* const kBoltRows[] = {".##", ".#.", "###", ".#.", "#.."};
const char* const kGlobeRows[] = {".###.", "#.#.#", "#####", "#.#.#", ".###."};
const char* const kTickRows[] = {"....#", "...#.", "#.#..", ".#..."};
const char* const kClawOpenRows[] = {"#.#", "#.#", "###"};
const char* const kClawClosedRows[] = {".#.", "###", "###"};

const Glyph HEART = mk(kHeartRows);
const Glyph HS = mk(kHsRows);
const Glyph QM = mk(kQmRows);
const Glyph ZZ = mk(kZzRows);
const Glyph BOLT = mk(kBoltRows);
const Glyph GLOBE = mk(kGlobeRows);
const Glyph TICKG = mk(kTickRows);
const Glyph CLAW_OPEN = mk(kClawOpenRows);
const Glyph CLAW_CLOSED = mk(kClawClosedRows);

const char* const kDigitRows[11][5] = {
    {"###", "#.#", "#.#", "#.#", "###"},  // 0
    {".#.", "##.", ".#.", ".#.", "###"},  // 1
    {"###", "..#", "###", "#..", "###"},  // 2
    {"###", "..#", "###", "..#", "###"},  // 3
    {"#.#", "#.#", "###", "..#", "..#"},  // 4
    {"###", "#..", "###", "..#", "###"},  // 5
    {"###", "#..", "###", "#.#", "###"},  // 6
    {"###", "..#", ".#.", ".#.", ".#."},  // 7
    {"###", "#.#", "###", "#.#", "###"},  // 8
    {"###", "#.#", "###", "..#", "###"},  // 9
    {"#.#", "##.", "#..", "##.", "#.#"},  // K
};

const Glyph* digitGlyph(char ch) {
  static const Glyph kDigits[11] = {
      mk(kDigitRows[0]), mk(kDigitRows[1]), mk(kDigitRows[2]), mk(kDigitRows[3]),
      mk(kDigitRows[4]), mk(kDigitRows[5]), mk(kDigitRows[6]), mk(kDigitRows[7]),
      mk(kDigitRows[8]), mk(kDigitRows[9]), mk(kDigitRows[10]),
  };
  if (ch >= '0' && ch <= '9') return &kDigits[ch - '0'];
  if (ch == 'K') return &kDigits[10];
  return nullptr;
}

// Confeti de 'subir_nivel' (CF en el mockup).
struct Confetti {
  double a, v, dx;
  int c;
  bool w;
};

struct ConfettiTable {
  Confetti items[14];
};

ConfettiTable makeConfetti() {
  ConfettiTable t{};
  for (int i = 0; i < 14; i++) {
    t.items[i].a = (-150 + 120 * hsh(i * 3 + 1)) * kPi / 180;
    t.items[i].v = 10 + 6 * hsh(i * 3 + 2);
    t.items[i].dx = -1 + 2 * hsh(i * 3 + 3);
    t.items[i].c = i % 3;
    t.items[i].w = hsh(i * 7) > 0.5;
  }
  return t;
}

const ConfettiTable& confetti() {
  static const ConfettiTable kTable = makeConfetti();
  return kTable;
}

// ---------------------------------------------------------------------------------------------
// Contexto de dibujo de un cuadro (las variables globales del mockup)
// ---------------------------------------------------------------------------------------------
struct Ctx {
  FillRectFn fill = nullptr;
  void* user = nullptr;
  double S = 466.0 / kGrid;
  const Palette* P = &kPalettes[0];
  double Fx = 0, Fy = 0;    // F: desplazamiento de la cara
  double LKx = 0, LKy = 0;  // LK: mirada (solo gestos con look)
  double DIM = 1;
  bool blk = false;
  int poke = 0;

  // Entradas reales.
  float mic = -1, speak = -1;
  bool nod = false;
  int hour = 12, minute = 0, second = 0;

  // Datos de las extensiones (por defecto, los del mockup).
  const char* level_text = "12";
  const char* sessions_text = "2";
  const char* tokens_text = "12K";
  const char* code = "482913";
  double volume_cells = 16;
  bool update_real = false;
  double update_progress = 0;
  bool update_done = false;
  double update_done_lt = 0;
  int focus_cells = 7;
  bool focus_real = false;
  int tool = -1;

  void emit(int x, int y, int w, int h, Rgb col, uint8_t a) const {
    if (fill) fill(user, x, y, w, h, col, a);
  }

  // d(c, r, w, h, col, a, ox, oy) del mockup.
  void d(double c, double r, double w, double h, Pc col, double a, double ox, double oy) const {
    if (!(w > 0 && h > 0)) return;
    const double al = cl(a);
    if (al <= 0) return;
    const double x0 = jsRound((c + ox) * S), y0 = jsRound((r + oy) * S);
    const double x1 = jsRound((c + ox + w) * S), y1 = jsRound((r + oy + h) * S);
    const double ww = jmax(1, x1 - x0), hh = jmax(1, y1 - y0);
    emit(static_cast<int>(x0), static_cast<int>(y0), static_cast<int>(ww), static_cast<int>(hh),
         P->c[col], alpha8(al));
  }

  // p: rectángulo que se mueve con la cara. q: rectángulo fijo.
  void p(double c, double r, double w, double h, Pc col = FG, double a = 1) const {
    d(c, r, w, h, col, a, Fx, Fy);
  }
  void q(double c, double r, double w, double h, Pc col = FG, double a = 1) const {
    d(c, r, w, h, col, a, 0, 0);
  }

  void g(const Glyph& gl, double ox, double oy, double u, Pc col, double a, bool fixed) const {
    for (int j = 0; j < gl.n; j++) {
      const char* row = gl.rows[j];
      for (int i = 0; row[i]; i++) {
        if (row[i] != '#') continue;
        if (fixed)
          q(ox + i * u, oy + j * u, u, u, col, a);
        else
          p(ox + i * u, oy + j * u, u, u, col, a);
      }
    }
  }

  void txt(const char* s, double cx, double cy, double u, Pc col, double a) const {
    const int len = static_cast<int>(std::strlen(s));
    double x0 = cx - (len * 4 * u - u) / 2;
    for (int i = 0; i < len; i++) {
      const Glyph* gl = digitGlyph(s[i]);
      if (gl) g(*gl, x0, cy, u, col, a, true);
      x0 += 4 * u;
    }
  }

  void eye(double cx, double cy, double w, double h, Pc col = FG, double a = 1) const {
    p(cx - w / 2 + LKx, cy - h / 2 + LKy, w, h, col, a);
  }

  void eyes(double w, double h, double gx = 0, double gy = 0, Pc col = FG, double a = 1) const {
    eye(8 + gx, 10 + gy, w, h, col, a);
    eye(16 + gx, 10 + gy, w, h, col, a);
  }

  void chev(double dy, Pc col = FG, double a = 1) const {
    for (double c : {6.5, 14.5}) {
      p(c, 10 + dy, 1, 1, col, a);
      p(c + 1, 9 + dy, 1, 1, col, a);
      p(c + 2, 10 + dy, 1, 1, col, a);
    }
  }

  void claw(double cx, double cy, bool open, Pc col = FG, double a = 1) const {
    g(open ? CLAW_OPEN : CLAW_CLOSED, cx - 1.5, cy - 1.5, 1, col, a, false);
  }

  template <class Fa>
  void ring(int n, Fa fa, Pc col = FG, double r = 9.4) const {
    for (int i = 0; i < n; i++) {
      const double an = -kPi / 2 + i * 2 * kPi / n, al = fa(i);
      if (al > 0) q(12 + r * std::cos(an) - 0.45, 12 + r * std::sin(an) - 0.45, 0.9, 0.9, col, al);
    }
  }

  void excl(double xx, double y, Pc col = FG, double a = 1) const {
    q(xx, y, 1, 2.2, col, a);
    q(xx, y + 2.6, 1, 0.8, col, a);
  }

  void spark(double cx, double cy, Pc col = FG, double a = 1) const {
    q(cx - 0.5, cy - 0.5, 1, 1, col, a);
    q(cx - 1.1, cy - 0.25, 0.5, 0.5, col, a);
    q(cx + 0.6, cy - 0.25, 0.5, 0.5, col, a);
    q(cx - 0.25, cy - 1.1, 0.5, 0.5, col, a);
    q(cx - 0.25, cy + 0.6, 0.5, 0.5, col, a);
  }

  void tick(double n, Pc col = FG, double a = 1) const {
    static const double T[5][2] = {{9.5, 16.5}, {10.5, 17.5}, {11.5, 16.5}, {12.5, 15.5}, {13.5, 14.5}};
    for (int i = 0; i < jmin(5, n); i++) q(T[i][0], T[i][1], 1, 1, col, a);
  }
};

// ---------------------------------------------------------------------------------------------
// Gestos. Cada función es la f(lt, t) del mockup: lt = segundos desde que empezó el gesto,
// t = segundos del reloj global.
// ---------------------------------------------------------------------------------------------
using GestureFn = void (*)(Ctx& c, double lt, double t);

void g_reposo(Ctx& c, double, double t) {
  c.Fy = std::sin(t * 1.8) * 0.2;
  const double ph = std::fmod(t, 7.5), dir = std::fmod(std::floor(t / 7.5), 2) != 0 ? 1 : -1;
  const double gx = ph > 6 && ph < 6.9 ? dir * std::sin(kPi * (ph - 6) / 0.9) : 0;
  c.eyes(2, c.blk ? 0.6 : 4, gx, 0);
}

void g_escuchando(Ctx& c, double lt, double t) {
  c.Fy = std::sin(t * 1.8) * 0.15;
  if (lt < 1.2) {
    static const double kTrail[3] = {1, 0.5, 0.25};
    const double th = lt * 2 * kPi / 0.9;
    for (int k = 2; k >= 0; k--) {
      const double tt = th - k * 0.42;
      c.q(12 + 7 * std::cos(tt) - 0.4, 11 + 7 * std::sin(tt) - 0.4, 0.8, 0.8, HI, kTrail[k]);
    }
    c.eyes(2, 4 + ob(cl(lt / 0.15)), 0.6 * std::cos(th), 0.4 * std::sin(th));
    return;
  }
  c.eyes(2, c.blk ? 0.6 : 5);
  static const double kBarWeight[5] = {0.55, 0.8, 1, 0.8, 0.55};
  for (int i = 0; i < 5; i++) {
    double lv;
    if (c.mic < 0) {
      lv = std::fabs(std::sin(t * 6.3 + i * 1.7) * std::sin(t * 2.1 + i)) * 0.9 + 0.1;
    } else {
      // Nivel real: barras más altas al centro con un temblor leve para que se vea vivo.
      const double wob = 0.85 + 0.15 * std::sin(t * 9 + i * 1.3);
      lv = 0.1 + 0.9 * cl(c.mic * kBarWeight[i] * wob);
    }
    const double h = 0.5 + 3 * lv;
    c.q(12 + 1.5 * (i - 2) - 0.4, 18.5 - h, 0.8, h);
  }
}

void g_pensando(Ctx& c, double lt, double) {
  const double cy = std::fmod(lt, 4);
  double gx = 1;
  if (cy > 3.4) gx = 1 - 2 * std::sin(kPi * (cy - 3.4) / 0.6);
  const bool lng = lt > 5;
  c.eye(8 + gx, 9, 2, c.blk ? 0.6 : 4);
  c.eye(16 + gx, 9, 2, c.blk ? 0.6 : (lng ? 3 : 4));
  const double per = lng ? 0.4 : 0.25;
  for (int i = 0; i < 3; i++) {
    const bool act = std::fmod(std::floor(lt / per), 3) == i;
    c.q(9.5 + 2 * i, act ? 14.6 : 15, 1, 1, FG, act ? 1 : 0.3);
  }
  if (lng && std::fmod(lt, 3) < 0.6) c.claw(6, 7.6 + 0.3 * std::sin(2 * kPi * 6 * lt), true);
}

void g_hablando(Ctx& c, double, double t) {
  const double cc = std::fmod(t, 2.2);
  double env;
  if (c.speak < 0) {
    if (cc < 0.12) c.Fy = 0.3;
    env = cc < 1.9 ? std::fabs(std::sin(t * 11) * 0.6 + std::sin(t * 7.3) * 0.5) * (0.6 + 0.4 * std::sin(t * 1.3)) : 0;
  } else {
    if (c.nod) c.Fy = 0.3;  // asiente al empezar cada frase
    env = c.speak;
  }
  const double hm = 0.4 + 2.2 * jmin(1, env);
  if (hm > 2)
    c.p(11, 15 - hm / 2, 2, hm);
  else
    c.p(10.5, 15 - hm / 2, 3, hm);
  c.eyes(2, c.blk ? 0.6 : 4);
}

void g_contento(Ctx& c, double lt, double t) {
  const double cc = std::fmod(lt, 4);
  c.Fy = cc < 1.5 ? -std::fabs(std::sin(2 * kPi * cc / 0.5)) * 0.8 : -0.3 * std::fabs(std::sin(t * 1.5));
  c.chev(0);
}

void g_sorprendido(Ctx& c, double lt, double) {
  if (lt < 0.5) {
    c.Fy = -1.5 * eo(cl(lt / 0.06));
    if (lt > 0.06) c.Fx = 0.2 * std::sin(2 * kPi * 9 * lt);
    c.eyes(3, 6);
    if ((lt > 0.1 && lt < 0.2) || (lt > 0.3 && lt < 0.4)) c.excl(11.5, 2.6, HI);
  } else if (lt < 0.9) {
    const double k = (lt - 0.5) / 0.4;
    c.Fy = -1.5 * (1 - k);
    c.eyes(2, (k > 0.2 && k < 0.35) || (k > 0.55 && k < 0.7) ? 0.6 : 4);
  } else {
    const double k = (lt - 0.9) / 0.6;
    c.eyes(2, 4, k < 0.33 ? -1.2 : k < 0.66 ? 1.2 : 0, 0);
  }
}

void g_triste(Ctx& c, double lt, double t) {
  c.Fy = 0.5 + 0.15 * std::sin(2 * kPi * t / 4.5);
  const double gy = 0.75;
  if (c.blk) {
    c.p(6.5, 11 + gy, 3, 0.6);
    c.p(14.5, 11 + gy, 3, 0.6);
  } else {
    c.p(7, 11 + gy, 1, 2);
    c.p(8, 10 + gy, 1, 3);
    c.p(15, 10 + gy, 1, 3);
    c.p(16, 11 + gy, 1, 2);
  }
  const double cc = std::fmod(lt, 3);
  if (cc < 1.6) {
    const double k = cc / 1.6;
    const bool sd = std::fmod(std::floor(lt / 3), 2) != 0;
    c.p(sd ? 16.6 : 6.8, 13 + gy + 4 * k * k, 0.6, 0.9, AG, k > 0.7 ? (1 - k) / 0.3 : 1);
  }
}

void g_enojado(Ctx& c, double lt, double) {
  if (lt < 0.6) {
    c.Fx = 0.3 * std::sin(2 * kPi * 9 * lt);
    const double k = lt / 0.6;
    for (double xx : {5.5, 17.8}) c.p(xx, 6.5 - 1.2 * k, 0.7, 0.7, HI, 1 - k);
  }
  c.p(7, 8, 1, 4);
  c.p(8, 9, 1, 3);
  c.p(15, 9, 1, 3);
  c.p(16, 8, 1, 4);
  c.p(6, 6, 1.5, 1);
  c.p(7.5, 6.7, 1.5, 1);
  c.p(15, 6.7, 1.5, 1);
  c.p(16.5, 6, 1.5, 1);
}

void g_confundido(Ctx& c, double lt, double) {
  const bool sw = std::fmod(std::floor(lt / 1.2), 2) != 0;
  const double k = cl(std::fmod(lt, 1.2) / 0.2), a = sw ? k : 1 - k, hL = 3 + 2 * a, hR = 5 - 2 * a;
  const double gl = std::fmod(lt, 2.4) > 2 ? 1 : 0;
  c.eye(8 + gl, 10.5 - gl, 2, hL);
  c.eye(16 + gl, 9.5 - gl, 2, hR);
  if (std::fmod(lt, 2.4) < 2.25) c.g(QM, 10.65 + 0.4 * std::sin(2 * kPi * lt / 1.2), 2.4, 0.9, FG, 1, true);
}

void g_enamorado(Ctx& c, double lt, double) {
  const double cc = std::fmod(lt, 0.9);
  const double s = 1 + ((cc < 0.1 || (cc > 0.18 && cc < 0.28)) ? 0.12 : 0), u = 0.8 * s;
  for (double cx : {8.0, 16.0}) c.g(HEART, cx - 2.5 * u, 10 - 2.5 * u, u, FG, 1, false);
  c.p(4.5, 12.5, 2, 1, RU, 0.6);
  c.p(17.5, 12.5, 2, 1, RU, 0.6);
  for (int k = 0; k < 2; k++) {
    const double ph = std::fmod(lt + k * 0.7, 1.4);
    if (ph < 1.2) {
      const double kk = ph / 1.2;
      c.g(HS, (k ? 16.5 : 5.5) - 0.75, 16 - 3 * kk, 0.5, RU, kk > 0.6 ? (1 - kk) / 0.4 : 1, false);
    }
  }
}

void g_no_entendi(Ctx& c, double lt, double) {
  if (lt < 0.6) {
    c.eyes(2, 4, -1 + 2 * (lt / 0.6), 0);
    return;
  }
  if (lt < 1.4) {
    const double k = (lt - 0.6) / 0.8, y = 15 - 1.2 * std::sin(kPi * cl(k * 1.4));
    c.claw(5, y, true);
    c.claw(19, y, true);
    c.eye(8, 10, 2, 4);
    c.eye(16, 10.5, 2, 2.5);
    c.g(QM, 11.25, 3.2, 0.5, HI, 1, true);
    return;
  }
  c.eyes(2, lt > 1.5 && lt < 1.62 ? 0.6 : 4);
}

void g_ups(Ctx& c, double lt, double) {
  if (lt < 0.12) {
    const double hm = 1.6 * (1 - lt / 0.12);
    c.p(10.5, 15 - hm / 2, 3, jmax(0.2, hm));
    c.eyes(2, 4);
  } else if (lt < 0.3) {
    c.eyes(2, 0.6);
  } else {
    if (lt < 0.6) c.Fy = -0.3 * std::sin(kPi * (lt - 0.3) / 0.3);
    c.eyes(2, 5);
  }
}

void g_risa(Ctx& c, double lt, double) {
  if (lt < 1.6) {
    c.Fx = 0.3 * std::sin(2 * kPi * 8 * lt);
    c.Fy = -0.4 * std::fabs(std::sin(2 * kPi * 4 * lt));
    c.p(7, 9, 1, 1);
    c.p(8, 10, 1, 1);
    c.p(7, 11, 1, 1);
    c.p(16, 9, 1, 1);
    c.p(15, 10, 1, 1);
    c.p(16, 11, 1, 1);
    const double hm = 1.2 + 0.8 * std::fabs(std::sin(2 * kPi * 4 * lt));
    c.p(10, 14.5 - hm / 2, 4, hm);
    const double k = std::fmod(lt, 0.8) / 0.8, a = k > 0.7 ? (1 - k) / 0.3 : 1;
    c.p(5.6 - 1.2 * k, 10.6 + 1.6 * k, 0.6, 0.9, AG, a);
    c.p(17.8 + 1.2 * k, 10.6 + 1.6 * k, 0.6, 0.9, AG, a);
  } else {
    c.Fy = -0.2 * std::fabs(std::sin(2 * kPi * 2 * lt));
    c.chev(0);
  }
}

void g_trabajando(Ctx& c, double lt, double) {
  const double r = std::fmod(lt, 2.55), gx = r < 2.4 ? -0.5 + r / 2.4 : 0.5 - (r - 2.4) / 0.15;
  c.eye(8 + gx, 11, 2, c.blk ? 0.6 : 3);
  c.eye(16 + gx, 11, 2, c.blk ? 0.6 : 3);
  const bool burst = std::fmod(lt, 8) < 3;
  const double st = std::floor(lt / 0.18), w = burst ? std::floor(hsh(st) * 3) : 0;
  c.claw(9, 17.5 + (w == 1 ? 0.5 : 0), false);
  c.claw(15, 17.5 + (w == 2 ? 0.5 : 0), false);
  c.q(7, 19.4, 10, 0.4, FG, 0.3);
}

void g_esperando(Ctx& c, double lt, double t) {
  c.Fx = std::fmod(std::floor(t * 5), 2) != 0 ? 0.25 : -0.25;
  if (lt < 0.4) c.Fy = -std::sin(kPi * lt / 0.4);
  c.eye(8, 10, 2.5, c.blk ? 0.6 : 5);
  c.eye(16, 10, 2.5, c.blk ? 0.6 : 5);
  if (std::fmod(std::floor(t * 2.5), 2) == 0) c.excl(16, 3.8, AL);
  if (std::fmod(std::floor(t * 2.5 + 0.5), 2) == 0) c.excl(14.5, 3.8, AL);
  // Herramienta: 0 Bash (>_), 1 edición (lápiz), 2 web (globo). Sin dato real rota cada 3 s.
  const double tl = c.tool >= 0 ? c.tool : std::fmod(std::floor(lt / 3), 3);
  if (tl == 0) {
    c.q(9.5, 14.5, 1, 1);
    c.q(10.5, 15.5, 1, 1);
    c.q(9.5, 16.5, 1, 1);
    c.q(11.5, 17.5, 3, 1);
  } else if (tl == 1) {
    c.q(13.5, 14.5, 1, 1);
    c.q(12.5, 15.5, 1, 1);
    c.q(11.5, 16.5, 1, 1);
    c.q(10.5, 17.5, 1, 1);
    c.q(9.5, 18.5, 1, 0.6, FG, 0.5);
  } else {
    c.g(GLOBE, 10, 14.5, 0.8, FG, 1, true);
  }
  const double hd = std::fmod(std::floor(lt * 8), 24);
  c.ring(24, [&](int i) {
    const double dd = std::fmod(hd - i + 24, 24);
    return dd < 4 ? (1 - dd / 4) * 0.6 : 0.08;
  });
}

void g_aprobado(Ctx& c, double lt, double) {
  if (lt < 0.3) c.ring(24, [&](int) { return 1 - lt / 0.3; }, HI);
  c.tick(std::floor(lt / 0.06));
  c.Fy = lt > 0.4 && lt < 1.2 ? jmax(0, std::sin(2 * kPi * (lt - 0.4) / 0.4)) * 0.8 : 0;
  c.chev(0);
}

void g_denegado(Ctx& c, double lt, double) {
  if (lt < 0.6) c.Fx = std::sin(2 * kPi * lt / 0.25) * (1 - lt / 0.6);
  if (lt < 0.9) {
    c.p(7, 9.5, 1, 2.5);
    c.p(8, 10, 1, 2);
    c.p(15, 10, 1, 2);
    c.p(16, 9.5, 1, 2.5);
  } else {
    c.eyes(2, lt > 1.05 && lt < 1.2 ? 0.6 : 4);
  }
  double cs[10][2];
  for (int i = 0; i < 5; i++) {
    cs[i][0] = 9.5 + i;
    cs[i][1] = 14.5 + i;
  }
  for (int i = 0; i < 5; i++) {
    cs[5 + i][0] = 13.5 - i;
    cs[5 + i][1] = 14.5 + i;
  }
  const double n = jmin(10, std::floor(lt / 0.04)), a = lt < 0.9 ? 1 : 1 - (lt - 0.9) / 0.3;
  for (int i = 0; i < n; i++) c.q(cs[i][0], cs[i][1], 1, 1, AL, a);
}

void g_tarea_lista(Ctx& c, double lt, double) {
  if (lt < 0.25) {
    c.eyes(2, 3 + lt * 4, 0, 0.5 * (1 - lt / 0.25));
    return;
  }
  if (lt < 0.85) {
    const double k = (lt - 0.25) / 0.6;
    c.Fy = -0.6 - 0.6 * std::fabs(std::sin(2 * kPi * k)) * (1 - k);
    c.claw(5, 12.5, true);
    c.claw(19, 12.5, true);
    c.chev(0);
    return;
  }
  if (lt < 1.15) {
    const double k = (lt - 0.85) / 0.3;
    c.claw(5, 12.5 + 3.5 * k, false, FG, 1 - k);
    c.claw(19, 12.5 + 3.5 * k, false, FG, 1 - k);
    c.chev(0);
    return;
  }
  const double u = lt < 1.45 ? ob(cl((lt - 1.15) / 0.3)) : 1;
  if (u > 0) c.g(TICKG, 12 - 2.5 * u, 16.5 - 2 * u, u, FG, 1, true);
  if (lt < 2.1) {
    c.chev(0);
    if (lt > 1.45) {
      static const double S3[3][2] = {{6.5, 5.5}, {17.5, 5.5}, {12, 3.5}};
      const int i = static_cast<int>(std::fmod(std::floor((lt - 1.45) / 0.12), 3));
      c.spark(S3[i][0], S3[i][1], HI);
    }
  } else {
    c.eyes(2, 4 - 3.4 * std::sin(kPi * cl((lt - 2.1) / 0.3)));
  }
}

void g_subir_nivel(Ctx& c, double lt, double) {
  if (lt < 1.8) c.Fy = -2 * std::sin(kPi * std::fmod(lt, 0.6) / 0.6);
  c.chev(0);
  const Pc cols[3] = {FG, HI, AG};
  const ConfettiTable& cf = confetti();
  for (int i = 0; i < 14; i++) {
    const Confetti& o = cf.items[i];
    if (lt > 1.6) continue;
    const double px = 12 + o.dx + o.v * std::cos(o.a) * lt, py = 11 + o.v * std::sin(o.a) * lt + 11 * lt * lt;
    if (jsHypot(px - 12, py - 12) > 9.5) continue;
    const bool fl = (std::fmod(std::floor(lt / 0.1 + i), 2) == 0) == o.w;
    c.q(px, py, fl ? 0.6 : 1, fl ? 1 : 0.5, cols[o.c], lt > 1.2 ? (1.6 - lt) / 0.4 : 1);
  }
  if (lt > 0.6) {
    const double k = cl((lt - 0.6) / 0.4);
    c.txt(c.level_text, 12, 17 - 2.5 * eo(k), 0.8, HI, lt > 2.6 ? (3 - lt) / 0.4 : k);
  }
}

void g_mirada(Ctx& c, double lt, double) {
  c.p(8.6, 4.6, 1.4, 2);
  c.p(14, 4.6, 1.4, 2);
  c.ring(12, [&](int i) { return i < 7 ? 0.6 * cl(lt / 0.15) : 0.1; });
  c.txt(c.sessions_text, 12, 7.6, 1.4, FG, cl((lt - 0.15) / 0.15));
  c.txt(c.tokens_text, 12, 15.2, 0.65, FG, cl((lt - 0.3) / 0.15));
}

void g_mimos(Ctx& c, double lt, double t) {
  c.Fx = 0.15 * std::sin(2 * kPi * 10 * t);
  c.chev(0.2);
  const double ra = 0.4 + 0.2 * std::sin(2 * kPi * t / 1.2);
  c.p(4.5, 12.5, 2, 1, RU, ra);
  c.p(17.5, 12.5, 2, 1, RU, ra);
  for (int k = 0; k < 2; k++) {
    const double ph = std::fmod(lt + k * 0.9, 1.8);
    if (ph < 1.5) {
      const double kk = ph / 1.5;
      c.g(HS, 12 + (k ? 1.5 : -1.5) + 0.4 * std::sin(2 * kPi * ph / 0.7) - 0.75, 6.5 - 3 * kk, 0.5, RU,
          kk > 0.6 ? (1 - kk) / 0.4 : 1, true);
    }
  }
}

void g_toque(Ctx& c, double lt, double) {
  c.Fy = -0.8 * std::sin(kPi * cl(lt / 0.25));
  c.eyes(2, lt < 0.12 ? 4 - 3.4 * std::sin(kPi * lt / 0.12) : 4);
}

void g_ay(Ctx& c, double lt, double) {
  const int s = c.poke;
  const double oc = s ? 8 : 16;
  if (lt < 0.5) {
    if (s) {
      c.p(16, 9, 1, 1);
      c.p(15, 10, 1, 1);
      c.p(16, 11, 1, 1);
    } else {
      c.p(7, 9, 1, 1);
      c.p(8, 10, 1, 1);
      c.p(7, 11, 1, 1);
    }
    c.eye(oc + (lt < 0.3 ? 0.2 * std::sin(2 * kPi * 9 * lt) : 0), 10, 2, 5);
    return;
  }
  const double h = lt < 0.6 ? 2 : (lt > 0.95 && lt < 1.1 ? 0.6 : 4), gx = lt > 0.7 ? (s ? 1 : -1) : 0;
  c.eye(8 + gx, 10, 2, h);
  c.eye(16 + gx, 10, 2, h);
}

void g_mareado(Ctx& c, double lt, double) {
  c.Fx = 1.2 * std::sin(2 * kPi * lt / 1.1) * (1 - 0.2 * lt);
  c.Fy = 0.4 * std::sin(2 * kPi * lt / 0.55);
  static const int R8[8][2] = {{0, 0}, {1, 0}, {2, 0}, {2, 1}, {2, 2}, {1, 2}, {0, 2}, {0, 1}};
  static const double EY[2][3] = {{6.5, 8.5, 1}, {14.5, 8.5, -1}};
  const double st = std::floor(lt * 10);
  for (const auto& e : EY) {
    const double ox = e[0], oy = e[1], dr = e[2];
    for (int k = 0; k < 8; k++) {
      const int kk = dr > 0 ? k : (8 - k) % 8;
      c.p(ox + R8[k][0], oy + R8[k][1], 1, 1, FG, (std::fmod(std::fmod(kk - st, 8) + 8, 8) + 1) / 8);
    }
    c.p(ox + 1, oy + 1, 1, 1);
  }
  for (int i = 0; i < 2; i++) {
    const double an = 2 * kPi * lt / 0.9 + i * kPi;
    c.q(12 + 3 * std::cos(an) - 0.5, 5.5 + std::sin(an) - 0.5, 1, 1, HI);
  }
}

void g_siesta(Ctx& c, double lt, double) {
  if (lt < 0.9) {
    const double k = cl((lt - 0.3) / 0.3);
    c.eyes(2, 4 - 3.4 * k, 0, 1.5);
    if (lt > 0.3) c.g(ZZ, 17, 6 - 1.5 * (lt - 0.3), 0.3, FG, 1 - (lt - 0.3) / 0.6, true);
    return;
  }
  if (lt < 1.3) {
    const double k = (lt - 0.9) / 0.4, w = jmax(0.6, 3 * (1 - k));
    c.p(8 + 4 * k - w / 2, 10.2, w, 0.6, FG, 1 - k * 0.6);
    c.p(16 - 4 * k - w / 2, 10.2, w, 0.6, FG, 1 - k * 0.6);
    return;
  }
  if (lt < 2.6) return;
  const double k = lt - 2.6, hl = k < 0.25 ? 0.6 + 4 * ob(k / 0.25) : 4,
               hr = k < 0.25 ? 0.6 : k < 0.5 ? 0.6 + 4 * ob((k - 0.25) / 0.25) : 4;
  c.eye(8, 10, 2, jmin(4.6, hl));
  c.eye(16, 10, 2, jmin(4.6, hr));
}

void g_upa(Ctx& c, double lt, double) {
  if (lt < 0.6) {
    c.Fy = -1.5 * eo(cl(lt / 0.08));
    c.eyes(2, 6);
    const double ph = std::fmod(std::floor(lt * 16), 2);
    c.claw(6, 15.5 + (ph != 0 ? 0.5 : -0.5), ph == 0);
    c.claw(18, 15.5 + (ph != 0 ? -0.5 : 0.5), ph == 1);
    if ((lt > 0.1 && lt < 0.2) || (lt > 0.3 && lt < 0.4)) c.excl(11.5, 2.6, HI);
    return;
  }
  if (lt < 1) {
    c.Fy = -1.5 * (1 - (lt - 0.6) / 0.4);
    c.eyes(2, 5, 0, 1.2);
    return;
  }
  c.eyes(2, lt > 1.1 && lt < 1.22 ? 0.6 : 4);
}

void g_en_casa(Ctx& c, double lt, double) {
  if (lt < 0.4) {
    c.eyes(2, 4, 0, 1);
    return;
  }
  if (lt < 0.9) {
    const double k = (lt - 0.4) / 0.5;
    c.Fy = k < 0.4 ? 0.6 * (k / 0.4) : k < 0.7 ? 0.6 - 0.9 * ((k - 0.4) / 0.3) : -0.3 * (1 - (k - 0.7) / 0.3);
    c.chev(0);
    return;
  }
  if (lt < 1.6) {
    const double k = eo(cl((lt - 0.9) / 0.4));
    c.chev(0);
    c.claw(5 + 2.5 * k, 15.5, k < 0.9, FG, 1);
    c.claw(19 - 2.5 * k, 15.5, k < 0.9, FG, 1);
    return;
  }
  const double k = (lt - 1.6) / 0.6;
  c.claw(7.5 - 2.5 * k, 15.5, false, FG, 1 - k);
  c.claw(16.5 + 2.5 * k, 15.5, false, FG, 1 - k);
  c.chev(0);
  c.g(BOLT, 10.5, 15, 1, FG, std::fmod(std::floor(lt / 0.15), 2) != 0 ? 0.4 : 1, true);
}

void g_hambre(Ctx& c, double lt, double t) {
  const double gy = std::fmod(lt, 6) > 5 ? 1 : 0;
  c.eye(8, 10.5 + gy, 2, c.blk ? 0.6 : 3);
  c.eye(16, 10.5 + gy, 2, c.blk ? 0.6 : 3);
  const double a = std::fmod(t, 1) < 0.6 ? 1 : 0.25;
  c.q(9.5, 16.5, 5, 0.6, FG, a);
  c.q(9.5, 18.4, 5, 0.6, FG, a);
  c.q(9.5, 16.5, 0.6, 2.5, FG, a);
  c.q(13.9, 16.5, 0.6, 2.5, FG, a);
  c.q(14.5, 17.2, 0.6, 1.1, FG, a);
  c.q(10.3, 17.3, 0.6, 0.9, AL, a);
}

void g_chau(Ctx& c, double lt, double) {
  if (lt < 0.3) {
    c.eyes(2, 5);
    return;
  }
  if (lt < 1.1) {
    c.chev(0);
    c.claw(18 + 0.7 * std::sin(2 * kPi * lt / 0.25), 15.5, std::fmod(std::floor(lt / 0.125), 2) == 0);
    return;
  }
  if (lt < 1.5) {
    c.eyes(3, jmax(1, 4 - 3 * (lt - 1.1) / 0.4));
    return;
  }
  if (lt < 2) {
    const double k = (lt - 1.5) / 0.5;
    if (k < 0.5) {
      const double m = k / 0.5;
      c.q(8 + 4 * m - 1.5, 9.7, 3, 0.6);
      c.q(16 - 4 * m - 1.5, 9.7, 3, 0.6);
    } else {
      const double m = (k - 0.5) / 0.5, w = jmax(0.5, 3 * (1 - m));
      c.q(12 - w / 2, 9.7, w, 0.6, FG, 1 - m * 0.8);
    }
  }
}

void g_actualizando(Ctx& c, double lt, double t) {
  double cc, pr, blinkPhase;
  if (!c.update_real) {
    cc = std::fmod(lt, 8);
    pr = cc / 6;
    blinkPhase = std::fmod(cc, 3);
  } else if (!c.update_done) {
    cc = 0;  // cualquier valor < 6: rama de progreso
    pr = c.update_progress;
    blinkPhase = std::fmod(lt, 3);
  } else {
    cc = 6 + jmin(c.update_done_lt, 1.9);
    pr = 1;
    blinkPhase = 0;
  }
  if (cc < 6) {
    const double n = std::floor(24 * pr), an = -kPi / 2 + n * 2 * kPi / 24;
    c.ring(24, [&](int i) { return i < n ? 1 : i == n ? 0.3 + 0.7 * (0.5 + 0.5 * std::sin(2 * kPi * 4 * t)) : 0.15; });
    c.Fy = 0.2 * std::fabs(std::sin(2 * kPi * t / 0.4));
    c.eyes(2, blinkPhase < 0.2 ? 3.5 : 4, 1.2 * std::cos(an), 1.2 * std::sin(an));
  } else {
    if (cc < 6.3) c.ring(24, [&](int) { return 1 - (cc - 6) / 0.3; }, HI);
    c.tick(5);
    c.chev(0);
  }
}

void g_sin_senal(Ctx& c, double lt, double) {
  const double gx = lt < 0.4 ? -1.5 : lt < 0.8 ? 1.5 : 0, gy = lt > 0.8 && lt < 1.1 ? -1 : 0;
  c.eyes(2, lt > 1.1 ? 3.6 : 4, gx, gy);
  if (lt > 0.8) {
    c.q(11.6, 7, 0.8, 0.8);
    static const double W[6][3] = {{10.6, 5.8, 0.8}, {11.4, 5.4, 1.2}, {12.6, 5.8, 0.8},
                                   {9.4, 4.8, 0.8},  {10.2, 4.2, 3.6}, {13.8, 4.8, 0.8}};
    for (const auto& w : W) c.q(w[0], w[1], w[2], 0.6, FG, 0.5);
    const bool on = (lt > 1.2 && lt < 1.5) || (lt > 1.8 && lt < 2.1);
    if (on) {
      static const int X[5][2] = {{0, 0}, {2, 0}, {1, 1}, {0, 2}, {2, 2}};
      for (const auto& xy : X) c.q(13.2 + xy[0] * 0.6, 6.2 + xy[1] * 0.6, 0.6, 0.6, AL);
    }
  }
}

void g_codigo(Ctx& c, double lt, double) {
  c.p(10.25, 2.6, 1, c.blk ? 0.4 : 1.5);
  c.p(12.75, 2.6, 1, c.blk ? 0.4 : 1.5);
  static const double XS[3] = {6.5, 10.5, 14.5};
  const double n = jmin(6, std::floor(lt / 0.075));
  for (int i = 0; i < n; i++) {
    const Glyph* gl = digitGlyph(c.code[i]);
    if (gl) c.g(*gl, XS[i % 3], i < 3 ? 5.5 : 12.5, 1, FG, 1, true);
  }
}

void g_mic_off(Ctx& c, double lt, double) {
  if (lt < 1.2) {
    const double k = lt < 0.3 ? eo(lt / 0.3) : lt > 0.9 ? 1 - (lt - 0.9) / 0.3 : 1;
    c.claw(4.5 + 1.5 * k, 10, false, FG, k);
    c.claw(19.5 - 1.5 * k, 10, false, FG, k);
    c.chev(0);
    return;
  }
  c.eyes(2, c.blk ? 0.6 : 4);
  const double a = 0.85;
  c.q(11.2, 13.8, 1.6, 2.8, FG, a);
  c.q(10.2, 15.6, 0.6, 1.6, FG, a);
  c.q(13.2, 15.6, 0.6, 1.6, FG, a);
  c.q(10.2, 17.2, 3.6, 0.6, FG, a);
  c.q(11.7, 17.8, 0.6, 0.8, FG, a);
  c.q(10.8, 18.6, 2.4, 0.5, FG, a);
  for (int i = 0; i < 7; i++) c.q(14.05 - 0.75 * i, 13.55 + 0.85 * i, 1.2, 1.2, BG);
  for (int i = 0; i < 7; i++) c.q(14.3 - 0.75 * i, 13.8 + 0.85 * i, 0.7, 0.7, HI);
}

void g_volumen(Ctx& c, double lt, double) {
  const double a = lt > 1.3 ? (1.6 - lt) / 0.3 : 1, n = jmin(c.volume_cells, std::floor(lt / 0.03));
  c.ring(24, [&](int i) { return (i < n ? 1 : 0.15) * a; });
  c.eyes(2, 4);
  c.q(10.6, 16.4, 1, 1.4, FG, a);
  c.q(11.6, 15.8, 0.6, 2.6, FG, a);
  c.q(12.8, 16.2, 0.4, 1.8, FG, 0.7 * a);
  c.q(13.6, 15.6, 0.4, 3, FG, 0.5 * a);
}

void g_acalorado(Ctx& c, double lt, double t) {
  c.DIM = 0.7;
  c.Fy = 0.15 * std::sin(2 * kPi * 1.5 * t);
  c.eye(8, 10.75, 2, c.blk ? 0.6 : 2.5);
  c.eye(16, 10.75, 2, c.blk ? 0.6 : 2.5);
  const double cc = std::fmod(lt, 2);
  if (cc < 1.2) {
    const double k = cc / 1.2;
    c.p(18.3, 7 + 3 * k, 0.6, 0.9, AG, 1 - k);
  }
  for (int w = 0; w < 3; w++) {
    const double bx = 8.5 + 3.5 * w, o = 0.3 * std::sin(t * 6 + w);
    c.q(bx, 4.4 + o, 0.8, 0.6, HI, 0.5);
    c.q(bx + 0.8, 3.8 + o, 0.8, 0.6, HI, 0.5);
    c.q(bx + 1.6, 4.4 + o, 0.8, 0.6, HI, 0.5);
  }
}

void g_nacimiento(Ctx& c, double lt, double) {
  if (lt < 1) {
    const double s = 0.6 + 0.6 * std::fabs(std::sin(2 * kPi * lt / 0.5));
    c.q(12 - s / 2, 10.5 - s / 2, s, s, HI);
    return;
  }
  if (lt < 1.6) {
    const double k = (lt - 1) / 0.6, w = 1 + 2 * k;
    c.q(12 - 4 * k - w / 2, 10.6, w, 0.8);
    c.q(12 + 4 * k - w / 2, 10.6, w, 0.8);
    return;
  }
  if (lt < 2.2) {
    const double k = lt - 1.6, hl = k < 0.25 ? 0.8 + 3.2 * ob(k / 0.25) : 4,
                 hr = k < 0.3 ? 0.8 : k < 0.55 ? 0.8 + 3.2 * ob((k - 0.3) / 0.25) : 4;
    c.eye(8, 10.6 - hl / 2 + 0.4, 2, hl);
    c.eye(16, 10.6 - hr / 2 + 0.4, 2, hr);
    return;
  }
  if (lt < 3.2) {
    const double k = lt - 2.2;
    c.eyes(2, k > 0.8 && k < 0.92 ? 0.6 : 4, k < 0.33 ? -1.2 : k < 0.66 ? 1.2 : 0, 0);
    return;
  }
  c.chev(0);
  const double wv = 0.5 * std::sin(2 * kPi * (lt - 3.2) / 0.3);
  c.claw(5 + wv, 15, true);
  c.claw(19 - wv, 15, true);
}

void g_durmiendo(Ctx& c, double lt, double t) {
  if (lt < 2.2) {
    double h = 4, fy = 0;
    if (lt < 0.4)
      h = 4 - 2 * (lt / 0.4);
    else if (lt < 1.2)
      h = 2;
    else if (lt < 1.7) {
      h = 2;
      fy = (lt - 1.2) / 0.5;
    } else if (lt < 1.85)
      h = 4;
    else
      h = jmax(0.6, 4 - 3.4 * (lt - 1.85) / 0.35);
    c.Fy = fy;
    c.eye(8, 12 - h / 2, 2, h);
    c.eye(16, 12 - h / 2, 2, h);
    return;
  }
  const double w = 3 + 0.4 * (0.5 + 0.5 * std::sin(2 * kPi * t / 4));
  c.Fy = 0.15 * std::sin(2 * kPi * t / 4);
  c.p(8 - w / 2, 11, w, 1, FG, 0.5);
  c.p(16 - w / 2, 11, w, 1, FG, 0.5);
  for (int k = 0; k < 2; k++) {
    const double ag = std::fmod((lt - 2.2) + k * 1.8, 3.6);
    if (ag < 3) {
      const double m = ag / 3, s = 0.3 + 0.15 * m;
      c.g(ZZ, 14.8 + 0.8 * m + 0.25 * std::sin(2 * kPi * t), 7.6 - 2.8 * m, s, FG, 0.5 * (1 - m), true);
    }
  }
}

void g_reloj(Ctx& c, double lt, double t) {
  const int h = c.hour % 12;
  const double m = c.minute + c.second / 60.0, an = -kPi / 2 + 2 * kPi * m / 60;
  c.ring(12, [&](int i) { return i == h ? 0.8 : 0.08; });
  c.q(12 + 8 * std::cos(an) - 0.45, 12 + 8 * std::sin(an) - 0.45, 0.9, 0.9, HI);
  c.Fy = std::sin(t * 1.8) * 0.2;
  const bool lk = lt < 0.8 || std::fmod(t, 60) < 0.8;
  c.eyes(2, c.blk ? 0.6 : 4, lk ? 0.5 * std::cos(an) : 0, lk ? 0.5 * std::sin(an) : 0);
}

void g_te_vi(Ctx& c, double lt, double) {
  const double h = lt < 0.12 ? 4 + 1.5 * ob(lt / 0.12) : lt < 1.3 ? 5.5 : 4;
  const bool bl = (lt > 0.4 && lt < 0.5) || (lt > 0.58 && lt < 0.68);
  c.eyes(2, bl ? 0.6 : h);
  if (lt > 0.7 && lt < 1.3)
    c.claw(18 + 0.5 * std::sin(2 * kPi * (lt - 0.7) / 0.3), 15.5, std::fmod(std::floor(lt / 0.15), 2) == 0);
}

void g_foco(Ctx& c, double lt, double t) {
  c.DIM = 0.6;
  const double h = lt < 0.5 ? 4 - 1.8 * eo(lt / 0.5) : 2.2;
  const bool bl = std::fmod(t, 8) < 0.13;
  c.eye(8, 10.9, 2, bl ? 0.5 : h);
  c.eye(16, 10.9, 2, bl ? 0.5 : h);
  const int n = c.focus_cells;
  if (lt < 0.6) {
    c.ring(12, [&](int i) { return i < std::floor(12 * lt / 0.6) && (!c.focus_real || i < n) ? 0.35 : 0; });
  } else {
    c.ring(12, [&](int i) { return i < n ? 0.35 : i == n ? 0.1 + 0.4 * (0.5 + 0.5 * std::sin(2 * kPi * t / 4)) : 0; });
  }
}

// ---------------------------------------------------------------------------------------------
// Tabla de gestos, en el mismo orden que GL en el mockup.
// ---------------------------------------------------------------------------------------------
struct GestureDef {
  const char* id;
  const char* cat;
  double dur;         // segundos; 0 = persistente
  const char* after;  // gesto al que pasa al terminar (solo de una sola vez)
  bool look;          // sigue el dedo con la mirada
  GestureFn f;
};

constexpr GestureDef kGestures[] = {
    {"reposo", "conversacion", 0, nullptr, true, g_reposo},
    {"escuchando", "conversacion", 0, nullptr, true, g_escuchando},
    {"pensando", "conversacion", 0, nullptr, false, g_pensando},
    {"hablando", "conversacion", 0, nullptr, true, g_hablando},
    {"contento", "conversacion", 0, nullptr, false, g_contento},
    {"sorprendido", "conversacion", 1.5, nullptr, false, g_sorprendido},
    {"triste", "conversacion", 0, nullptr, false, g_triste},
    {"enojado", "conversacion", 0, nullptr, false, g_enojado},
    {"confundido", "conversacion", 0, nullptr, false, g_confundido},
    {"enamorado", "conversacion", 0, nullptr, false, g_enamorado},
    {"no_entendi", "conversacion", 1.8, nullptr, false, g_no_entendi},
    {"ups", "conversacion", 1, nullptr, false, g_ups},
    {"risa", "conversacion", 2.5, "reposo", false, g_risa},
    {"trabajando", "claude", 0, nullptr, false, g_trabajando},
    {"esperando", "claude", 0, nullptr, false, g_esperando},
    {"aprobado", "claude", 1.6, "trabajando", false, g_aprobado},
    {"denegado", "claude", 1.4, "reposo", false, g_denegado},
    {"tarea_lista", "claude", 2.4, "reposo", false, g_tarea_lista},
    {"subir_nivel", "claude", 3, nullptr, false, g_subir_nivel},
    {"mirada", "claude", 3.5, nullptr, false, g_mirada},
    {"mimos", "fisico", 0, nullptr, false, g_mimos},
    {"toque", "fisico", 0.25, nullptr, false, g_toque},
    {"ay", "fisico", 1.2, nullptr, false, g_ay},
    {"mareado", "fisico", 3, nullptr, false, g_mareado},
    {"siesta", "fisico", 4, nullptr, false, g_siesta},
    {"upa", "fisico", 1.4, nullptr, false, g_upa},
    {"en_casa", "sistema", 2.2, nullptr, false, g_en_casa},
    {"hambre", "sistema", 0, nullptr, true, g_hambre},
    {"chau", "sistema", 2.6, nullptr, false, g_chau},
    {"actualizando", "sistema", 0, nullptr, false, g_actualizando},
    {"sin_senal", "sistema", 3.5, nullptr, false, g_sin_senal},
    {"codigo", "sistema", 0, nullptr, false, g_codigo},
    {"mic_off", "sistema", 0, nullptr, true, g_mic_off},
    {"volumen", "sistema", 1.6, nullptr, false, g_volumen},
    {"acalorado", "sistema", 0, nullptr, false, g_acalorado},
    {"nacimiento", "sistema", 4.2, "reposo", false, g_nacimiento},
    {"durmiendo", "ambiente", 0, nullptr, false, g_durmiendo},
    {"reloj", "ambiente", 0, nullptr, true, g_reloj},
    {"te_vi", "ambiente", 1.6, nullptr, false, g_te_vi},
    {"foco", "ambiente", 0, nullptr, false, g_foco},
};

constexpr int kGestureCount = static_cast<int>(sizeof(kGestures) / sizeof(kGestures[0]));
static_assert(kGestureCount == 40, "el mockup tiene 40 gestos");

constexpr bool streq(const char* a, const char* b) {
  while (*a && *a == *b) {
    ++a;
    ++b;
  }
  return *a == *b;
}

constexpr int indexOf(const char* id) {
  if (!id) return -1;
  for (int i = 0; i < kGestureCount; i++)
    if (streq(kGestures[i].id, id)) return i;
  return -1;
}

constexpr int kToque = indexOf("toque");
constexpr int kAy = indexOf("ay");
static_assert(kToque >= 0 && kAy >= 0, "faltan 'toque' o 'ay'");
static_assert(indexOf("reposo") == 0, "'reposo' tiene que ser el primero (base inicial)");

constexpr bool aftersAreValid() {
  for (int i = 0; i < kGestureCount; i++) {
    if (!kGestures[i].after) continue;
    const int j = indexOf(kGestures[i].after);
    if (j < 0 || kGestures[j].dur > 0 || kGestures[i].dur <= 0) return false;
  }
  return true;
}
static_assert(aftersAreValid(), "cada 'after' tiene que ser un gesto persistente que exista");

// Escribe un entero no negativo en buf (sin snprintf para no depender de la libc).
void writeUInt(char* buf, int size, int v) {
  char tmp[12];
  int n = 0;
  if (v < 0) v = 0;
  do {
    tmp[n++] = static_cast<char>('0' + v % 10);
    v /= 10;
  } while (v > 0 && n < 11);
  int i = 0;
  while (n > 0 && i < size - 1) buf[i++] = tmp[--n];
  buf[i] = 0;
}

}  // namespace

// =============================================================================================
// FaceEngine
// =============================================================================================
FaceEngine::FaceEngine(int size_px) : size_(size_px > 0 ? size_px : 466), cell_(0) {
  cell_ = size_ / static_cast<double>(kGrid);
  base_ = 0;  // 'reposo', como el mockup al cargar
}

void FaceEngine::setStyle(Style s) { style_ = s; }
Style FaceEngine::style() const { return style_; }

double FaceEngine::timeline(uint32_t now_ms) {
  // Extiende now_ms a 64 bits con diferencias con signo: tolera el desborde de uint32_t y
  // llamadas con tiempos levemente desordenados.
  if (!have_time_) {
    have_time_ = true;
    now64_ = now_ms;
  } else {
    now64_ += static_cast<int32_t>(now_ms - last32_);
  }
  last32_ = now_ms;
  return static_cast<double>(now64_);
}

double FaceEngine::nextRandom() {
  // mulberry32
  rng_ += 0x6D2B79F5u;
  uint32_t t = rng_;
  t = (t ^ (t >> 15)) * (t | 1u);
  t = (t + (t ^ (t >> 7)) * (t | 61u)) ^ t;
  return (t ^ (t >> 14)) / 4294967296.0;
}

void FaceEngine::setBaseIndex(int index, double now) {
  base_ = index;
  base_t_ = now;
  if (shot_ >= 0) keep_base_ = true;
}

bool FaceEngine::setBase(const char* id, uint32_t now_ms) {
  const int i = indexOf(id);
  if (i < 0 || kGestures[i].dur > 0) return false;
  setBaseIndex(i, timeline(now_ms));
  return true;
}

bool FaceEngine::play(const char* id, uint32_t now_ms) {
  const int i = indexOf(id);
  if (i < 0) return false;
  const double now = timeline(now_ms);
  if (kGestures[i].dur <= 0) {
    // Igual que play() del mockup: cambia la base y corta el gesto de una sola vez en curso
    // (a diferencia de setBase(), que lo deja terminar).
    base_ = i;
    base_t_ = now;
    shot_ = -1;
    keep_base_ = false;
    return true;
  }
  shot_ = i;
  shot_t_ = now;
  keep_base_ = false;
  return true;
}

void FaceEngine::setPointer(float cx, float cy, bool active, uint32_t now_ms) {
  const double now = timeline(now_ms);
  if (active) {
    ptr_x_ = cx;
    ptr_y_ = cy;
    ptr_last_ = now;
  } else {
    ptr_last_ = -1e9;
  }
}

void FaceEngine::tap(float cx, float cy, uint32_t now_ms) {
  const double now = timeline(now_ms);
  // pointerdown + pointerup en el mismo lugar: también mueve la mirada hacia ahí.
  ptr_x_ = cx;
  ptr_y_ = cy;
  ptr_last_ = now;
  if (shot_ >= 0 && shot_ != kToque && shot_ != kAy) return;
  const double x = ptr_x_, y = ptr_y_;
  const bool inL = x > 6.5 && x < 9.5 && y > 7.5 && y < 12.5;
  const bool inR = x > 14.5 && x < 17.5 && y > 7.5 && y < 12.5;
  if (inL || inR) {
    poke_side_ = inL ? 0 : 1;
    shot_ = kAy;
  } else {
    shot_ = kToque;
  }
  shot_t_ = now;
  keep_base_ = false;
}

void FaceEngine::setMicLevel(float level) { mic_ = level >= 0 ? (level > 1 ? 1.0f : level) : -1.0f; }

void FaceEngine::setSpeakLevel(float level) {
  speak_ = level >= 0 ? (level > 1 ? 1.0f : level) : -1.0f;
}

void FaceEngine::setLocalTime(int hour, int minute, int second) {
  hour_ = ((hour % 24) + 24) % 24;
  minute_ = ((minute % 60) + 60) % 60;
  second_ = ((second % 60) + 60) % 60;
}

void FaceEngine::setSeed(uint32_t seed) { rng_ = seed; }

void FaceEngine::render(uint32_t now_ms, FillRectFn fill, void* user) {
  const double now = timeline(now_ms);
  const double t = now / 1000;

  Ctx c;
  c.fill = fill;
  c.user = user;
  c.S = cell_;
  c.P = &kPalettes[style_ == Style::OrangeBody ? 1 : 0];
  c.Fx = 0;
  c.Fy = 0;
  c.DIM = 1;

  // Parpadeo: cada 2,2 a 5 s (pseudoaleatorio), 130 ms con los ojos cerrados.
  if (now > next_blink_) {
    blink_until_ = now + 130;
    next_blink_ = now + 2200 + nextRandom() * 2800;
  }
  c.blk = now < blink_until_;

  // Mirada suavizada hacia el dedo (se actualiza en cada cuadro, como el mockup).
  const bool act = now - ptr_last_ < 1500;
  const double tx = act ? cl(ptr_x_ / 24) * 3 - 1.5 : 0, ty = act ? cl(ptr_y_ / 24) * 2.4 - 1.2 : 0;
  look_x_ += (tx - look_x_) * 0.15;
  look_y_ += (ty - look_y_) * 0.15;

  // Audio real: detectar el comienzo de una frase para el cabeceo de 'hablando'.
  if (speak_ >= 0 && speak_ >= 0.08f) {
    if (now - last_loud_ >= 250) nod_t_ = now;
    last_loud_ = now;
  }
  c.nod = now - nod_t_ < 120;
  c.mic = mic_;
  c.speak = speak_;
  c.poke = poke_side_;
  c.hour = hour_;
  c.minute = minute_;
  c.second = second_;

  // Datos de las extensiones.
  char level_text[4], sessions_text[3];
  writeUInt(level_text, sizeof(level_text), level_);
  writeUInt(sessions_text, sizeof(sessions_text), glance_sessions_);
  c.level_text = level_text;
  c.sessions_text = sessions_text;
  c.tokens_text = glance_tokens_;
  c.code = code_;
  c.volume_cells = volume_ < 0 ? 16 : jsRound(24 * static_cast<double>(volume_));
  if (update_ >= 0) {
    c.update_real = true;
    if (update_ >= 1 && !update_done_) {
      update_done_ = true;
      update_done_t_ = now;
    }
    c.update_done = update_done_;
    c.update_progress = update_ < 1 ? update_ : 1;
    c.update_done_lt = (now - update_done_t_) / 1000;
  }
  if (focus_ >= 0) {
    c.focus_real = true;
    const int cells = static_cast<int>(std::floor(static_cast<double>(focus_) * 12 + 1e-9));
    c.focus_cells = cells < 0 ? 0 : (cells > 12 ? 12 : cells);
  }
  c.tool = tool_;

  // Fondo.
  c.emit(0, 0, size_, size_, c.P->c[BG], 255);

  // Gesto activo. Igual que el mockup: en el cuadro en que termina un gesto de una sola vez
  // se dibuja la base que había antes (aunque el gesto tenga 'after').
  int id = base_;
  double lt = (now - base_t_) / 1000;
  if (shot_ >= 0) {
    const GestureDef& o = kGestures[shot_];
    const double st = (now - shot_t_) / 1000;
    if (st >= o.dur) {
      if (o.after && !keep_base_) {
        base_ = indexOf(o.after);
        base_t_ = now;
      }
      shot_ = -1;
      keep_base_ = false;
      lt = (now - base_t_) / 1000;
    } else {
      id = shot_;
      lt = st;
    }
  }
  const GestureDef& o = kGestures[id];
  c.LKx = o.look ? look_x_ : 0;
  c.LKy = o.look ? look_y_ : 0;
  o.f(c, lt, t);

  // Velo de atenuación (acalorado, foco).
  if (c.DIM < 1) c.emit(0, 0, size_, size_, kBlack, alpha8(1 - c.DIM));
}

const char* FaceEngine::baseId() const { return kGestures[base_].id; }

const char* FaceEngine::activeId() const { return kGestures[shot_ >= 0 ? shot_ : base_].id; }

bool FaceEngine::isOneShotPlaying() const { return shot_ >= 0; }

int FaceEngine::gestureCount() { return kGestureCount; }

const char* FaceEngine::gestureId(int index) {
  return index >= 0 && index < kGestureCount ? kGestures[index].id : nullptr;
}

bool FaceEngine::gestureIsOneShot(const char* id) {
  const int i = indexOf(id);
  return i >= 0 && kGestures[i].dur > 0;
}

// ---- Extensiones ----
void FaceEngine::setLevel(int level) { level_ = level < 0 ? 0 : (level > 999 ? 999 : level); }

void FaceEngine::setGlance(int sessions, const char* tokens_text) {
  glance_sessions_ = sessions < 0 ? 0 : (sessions > 99 ? 99 : sessions);
  if (!tokens_text) return;
  int n = 0;
  for (const char* s = tokens_text; *s && n < 4; s++)
    if ((*s >= '0' && *s <= '9') || *s == 'K') glance_tokens_[n++] = *s;
  glance_tokens_[n] = 0;
}

void FaceEngine::setPairingCode(const char* six_digits) {
  if (!six_digits) return;
  for (int i = 0; i < 6; i++)
    if (six_digits[i] < '0' || six_digits[i] > '9') return;
  if (six_digits[6] != 0) return;
  std::memcpy(code_, six_digits, 7);
}

void FaceEngine::setVolume(float level) { volume_ = level >= 0 ? (level > 1 ? 1.0f : level) : -1.0f; }

void FaceEngine::setUpdateProgress(float progress) {
  if (!(progress >= 0)) {
    update_ = -1;
    update_done_ = false;
    return;
  }
  update_ = progress > 1 ? 1.0f : progress;
  if (update_ < 1) update_done_ = false;
}

void FaceEngine::setFocusRemaining(float fraction) {
  focus_ = fraction >= 0 ? (fraction > 1 ? 1.0f : fraction) : -1.0f;
}

void FaceEngine::setApprovalTool(int tool) { tool_ = tool < 0 ? -1 : (tool > 2 ? 2 : tool); }

const char* FaceEngine::gestureCategory(const char* id) {
  const int i = indexOf(id);
  return i >= 0 ? kGestures[i].cat : nullptr;
}

float FaceEngine::gestureDuration(const char* id) {
  const int i = indexOf(id);
  return i >= 0 ? static_cast<float>(kGestures[i].dur) : 0.0f;
}

}  // namespace clawdin
