// Gesture identifiers used by the director.
//
// They are the ids of the face engine catalog (firmware/face, mockup v2 in
// design/mockup/clawd_face_v2.widget.html). A few ids are new and may not exist
// in the face engine yet (marked "nuevo"): every command carries a fallback id
// so the display can degrade gracefully when FaceEngine::play/setBase returns
// false.
#pragma once

namespace clawdin {
namespace gid {

// Conversacion
constexpr const char* kReposo = "reposo";
constexpr const char* kEscuchando = "escuchando";
constexpr const char* kPensando = "pensando";
constexpr const char* kHablando = "hablando";
constexpr const char* kContento = "contento";
constexpr const char* kSorprendido = "sorprendido";
constexpr const char* kTriste = "triste";
constexpr const char* kEnojado = "enojado";
constexpr const char* kConfundido = "confundido";
constexpr const char* kEnamorado = "enamorado";
constexpr const char* kNoEntendi = "no_entendi";
constexpr const char* kUps = "ups";
constexpr const char* kRisa = "risa";  // nuevo: el usuario conto un chiste

// Claude Code
constexpr const char* kTrabajando = "trabajando";
constexpr const char* kEsperando = "esperando";
constexpr const char* kAprobado = "aprobado";
constexpr const char* kDenegado = "denegado";
constexpr const char* kTareaLista = "tarea_lista";
constexpr const char* kSubirNivel = "subir_nivel";
constexpr const char* kSubirNivelCompacto = "subir_nivel_compacto";  // nuevo
constexpr const char* kMirada = "mirada";
constexpr const char* kFallo = "fallo";              // nuevo: fallo un comando
constexpr const char* kEnLaCompu = "en_la_compu";    // nuevo: aprobar en la PC

// Fisico
constexpr const char* kMimos = "mimos";
constexpr const char* kToque = "toque";
constexpr const char* kAy = "ay";
constexpr const char* kMareado = "mareado";
constexpr const char* kSiesta = "siesta";
constexpr const char* kUpa = "upa";

// Sistema
constexpr const char* kEnCasa = "en_casa";
constexpr const char* kHambre = "hambre";
constexpr const char* kChau = "chau";
constexpr const char* kActualizando = "actualizando";
constexpr const char* kSinSenal = "sin_senal";
constexpr const char* kCodigo = "codigo";
constexpr const char* kMicOff = "mic_off";
constexpr const char* kVolumen = "volumen";
constexpr const char* kAcalorado = "acalorado";
constexpr const char* kNacimiento = "nacimiento";

// Ambiente
constexpr const char* kDurmiendo = "durmiendo";
constexpr const char* kReloj = "reloj";
constexpr const char* kTeVi = "te_vi";
constexpr const char* kFoco = "foco";

}  // namespace gid
}  // namespace clawdin
