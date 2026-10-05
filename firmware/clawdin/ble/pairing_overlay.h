// El cartel de emparejamiento: la clave de 6 dígitos que Claude Desktop (el
// sistema operativo, en realidad) pide la primera vez que se conecta.
//
// Se dibuja encima de la cara con la fuente de 5 x 7 de render/pixel_font,
// en el FrameCompositor, sin tocar el FaceEngine (que tiene que seguir
// idéntico al mockup). C++17 puro, sin ESP-IDF ni memoria dinámica.
//
//            EMPAREJAR            (naranja, escala 3)
//         123 456                 (marfil, escala 9: 63 px de alto)
//      ESCRIBILO EN LA COMPU      (marfil, escala 2)
//
// Todo cae dentro del círculo de 466 px con margen, sobre un panel casi
// negro, así se lee aunque la cara esté en un gesto con mucho brillo.
#pragma once

#include <cstddef>
#include <cstdint>

#include "frame_compositor.h"

namespace clawdin {

struct PairingLayout {
    int panel_x = 0, panel_y = 0, panel_w = 0, panel_h = 0;
    int title_x = 0, title_y = 0, title_scale = 0;
    int digits_x = 0, digits_y = 0, digits_scale = 0;
    int footer_x = 0, footer_y = 0, footer_scale = 0;
};

constexpr const char* kPairingTitle = "EMPAREJAR";
constexpr const char* kPairingFooter = "ESCRIBILO EN LA COMPU";

// "123 456" (siempre 6 dígitos, con ceros adelante). Más de 999999 no es una
// clave de BLE: se muestra "??? ???". out_size >= 8.
void FormatPasskey(uint32_t passkey, char* out, size_t out_size);

// Dónde va cada cosa en una pantalla de width x height (sin el corrimiento).
PairingLayout ComputePairingLayout(int width, int height);

// Agrega el panel y los tres textos. dx, dy: el corrimiento contra marcas
// (PixelOrbitOffset), igual que el resto de la imagen.
void AddPairingOverlay(FrameCompositor* comp, uint32_t passkey, int dx = 0, int dy = 0);

}  // namespace clawdin
