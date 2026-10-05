// Clawdin face engine: port fiel a C++17 portable del mockup
// design/mockup/clawd_face_v2.widget.html (fuente de verdad, 40 gestos).
//
// - Sin ESP-IDF, sin LVGL y sin memoria dinámica: todo el estado vive dentro de FaceEngine
//   y render() no reserva memoria.
// - Grilla lógica de 24x24 celdas sobre una pantalla cuadrada de size_px (466 en el
//   Waveshare ESP32-S3-Touch-AMOLED-1.75). Una celda = size_px / 24 píxeles.
// - render() describe el cuadro completo como una lista de rectángulos rellenos, en orden de
//   dibujo, que el llamador compone con "source over" (fondo, gesto y velo de atenuación).
// - Los tiempos son milisegundos de un reloj monótono (por ejemplo esp_timer_get_time()/1000).
//   El desborde de uint32_t (a los 49,7 días) se maneja internamente.
#pragma once

#include <cstdint>

namespace clawdin {

struct Rgb {
  uint8_t r, g, b;
};

enum class Style : uint8_t { FloatingEyes = 0, OrangeBody = 1 };

// Se llama una vez por rectángulo, en orden de dibujo. Mezcla "source over":
// dst = color * alpha/255 + dst * (1 - alpha/255). Las coordenadas pueden caer apenas fuera de
// la pantalla en casos raros: recortá en el callback. alpha puede llegar en 0 (no pintes nada).
using FillRectFn = void (*)(void* user, int x, int y, int w, int h, Rgb color, uint8_t alpha);

class FaceEngine {
 public:
  explicit FaceEngine(int size_px = 466);

  void setStyle(Style s);
  Style style() const;

  // Gesto persistente (base). Devuelve false si el id no existe o si es un gesto de una sola
  // vez (para esos usá play()). Reinicia la animación de la base aunque sea la misma.
  // Si hay un gesto de una sola vez en curso no lo corta: la nueva base aparece cuando
  // termina, y en ese caso se ignora el 'after' de ese gesto.
  bool setBase(const char* id, uint32_t now_ms);

  // Gesto de una sola vez: al terminar vuelve a la base, o pasa a su gesto 'after' si lo tiene.
  // Reemplaza a otro de una sola vez que estuviera en curso. Con el id de un gesto persistente
  // lo pone de base y corta el gesto de una sola vez en curso (igual que play() del mockup;
  // setBase(), en cambio, lo deja terminar). Devuelve false si el id no existe.
  bool play(const char* id, uint32_t now_ms);

  // Dedo o mirada en celdas de la grilla (0..24). active=false equivale a sacar el dedo.
  // Los gestos con "look" siguen el punto durante 1,5 s desde la última actualización.
  void setPointer(float cx, float cy, bool active, uint32_t now_ms);

  // Toque corto en (cx, cy): 'ay' si cae sobre un ojo, 'toque' si no. Se ignora mientras corre
  // otro gesto de una sola vez que no sea 'toque' ni 'ay' (igual que el mockup).
  void tap(float cx, float cy, uint32_t now_ms);

  // Niveles reales de audio 0..1. Mientras nunca se llamen, se usan los niveles sintéticos del
  // mockup. Un valor negativo vuelve al modo sintético.
  void setMicLevel(float level);
  void setSpeakLevel(float level);

  // Hora local para el gesto 'reloj'. Por defecto 12:00:00.
  void setLocalTime(int hour, int minute, int second);

  // Semilla del calendario de parpadeos (mulberry32, el mismo generador que usa el test de
  // paridad en lugar de Math.random).
  void setSeed(uint32_t seed);

  // Cuadro completo: fondo, gesto activo y velo de atenuación si el gesto lo pide.
  // fill puede ser nullptr (solo avanza el estado).
  void render(uint32_t now_ms, FillRectFn fill, void* user);

  const char* baseId() const;
  const char* activeId() const;
  bool isOneShotPlaying() const;

  static int gestureCount();
  static const char* gestureId(int index);  // nullptr si index está fuera de rango
  static bool gestureIsOneShot(const char* id);

  // ---- Extensiones opcionales (no forman parte del contrato mínimo) ----
  // Datos reales para los gestos que en el mockup muestran valores de ejemplo. Con los valores
  // por defecto el dibujo es idéntico al mockup.
  void setLevel(int level);                                  // 'subir_nivel' (por defecto 12)
  void setGlance(int sessions, const char* tokens_text);     // 'mirada' (por defecto 2, "12K")
  void setPairingCode(const char* six_digits);               // 'codigo' (por defecto "482913")
  void setVolume(float level);                               // 'volumen' 0..1 (por defecto 16/24)
  void setUpdateProgress(float progress);                    // 'actualizando' 0..1; <0 demo
  void setFocusRemaining(float fraction);                    // 'foco' 0..1; <0 = 7 de 12
  void setApprovalTool(int tool);                            // 'esperando' 0 Bash, 1 edición, 2 web; <0 demo
  static const char* gestureCategory(const char* id);        // nullptr si no existe
  static float gestureDuration(const char* id);              // segundos; 0 si es persistente

 private:
  double timeline(uint32_t now_ms);
  double nextRandom();
  void setBaseIndex(int index, double now);

  int size_;
  double cell_;
  Style style_ = Style::FloatingEyes;

  int base_ = 0;    // índice en la tabla de gestos
  int shot_ = -1;   // gesto de una sola vez en curso, -1 si no hay
  double base_t_ = 0;
  double shot_t_ = 0;
  bool keep_base_ = false;  // se llamó setBase() durante el gesto de una sola vez

  // Parpadeo (mismas fórmulas que el mockup).
  uint32_t rng_ = 0x2F6B3C1Du;
  double next_blink_ = 0;
  double blink_until_ = 0;

  // Puntero y mirada suavizada.
  double ptr_x_ = 12, ptr_y_ = 12, ptr_last_ = -1e9;
  double look_x_ = 0, look_y_ = 0;
  int poke_side_ = 0;

  int hour_ = 12, minute_ = 0, second_ = 0;

  float mic_ = -1.0f;
  float speak_ = -1.0f;
  double last_loud_ = -1e9;
  double nod_t_ = -1e9;

  // Reloj extendido a 64 bits para sobrevivir al desborde de uint32_t.
  bool have_time_ = false;
  uint32_t last32_ = 0;
  int64_t now64_ = 0;

  // Extensiones.
  int level_ = 12;
  int glance_sessions_ = 2;
  char glance_tokens_[8] = {'1', '2', 'K', 0, 0, 0, 0, 0};
  char code_[7] = {'4', '8', '2', '9', '1', '3', 0};
  float volume_ = -1.0f;
  float update_ = -1.0f;
  double update_done_t_ = 0;
  bool update_done_ = false;
  float focus_ = -1.0f;
  int tool_ = -1;
};

}  // namespace clawdin
