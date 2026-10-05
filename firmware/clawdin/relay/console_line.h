// ConsoleLineReader: arma las líneas de la consola serie de a bytes, para la
// consola propia del relay por USB-Serial-JTAG (relay_esp.cc).
//
// Sin eco ni historial: la línea de configuración tiene las claves. Corta en
// \r o \n (el Studio manda \r\n: la línea vacía que queda se ignora), borra
// con Backspace/DEL, ignora los demás caracteres de control (los pedazos de
// una secuencia ESC que no sean imprimibles) y una línea de más de max_len
// caracteres se descarta entera: sólo avisa que fue muy larga cuando termina.
// Wipe() pisa con ceros lo que quedó en memoria después de usar la línea.
//
// C++17 puro (sin ESP-IDF): test_relay.cc lo prueba en la PC.
#pragma once

#include <cstddef>
#include <string>

namespace clawdin {
namespace relay {

class ConsoleLineReader {
public:
    enum class Result { None, Line, TooLong };

    explicit ConsoleLineReader(size_t max_len) : max_(max_len) {}

    Result Feed(char c) {
        if (ready_) Wipe();  // la línea anterior ya se entregó
        if (c == '\r' || c == '\n') {
            if (overflow_) {
                overflow_ = false;
                Wipe();
                return Result::TooLong;
            }
            if (line_.empty()) return Result::None;
            ready_ = true;
            return Result::Line;
        }
        if (overflow_) return Result::None;
        if (c == '\b' || c == 0x7f) {
            if (!line_.empty()) {
                line_.back() = '\0';
                line_.pop_back();
            }
            return Result::None;
        }
        if (static_cast<unsigned char>(c) < 0x20) return Result::None;
        if (line_.size() >= max_) {
            overflow_ = true;
            Wipe();
            return Result::None;
        }
        line_.push_back(c);
        return Result::None;
    }

    // La línea recién terminada (válida hasta el próximo Feed o Wipe).
    const std::string& line() const { return line_; }

    void Wipe() {
        for (char& ch : line_) ch = '\0';
        line_.clear();
        ready_ = false;
    }

private:
    size_t max_;
    std::string line_;
    bool overflow_ = false;
    bool ready_ = false;
};

}  // namespace relay
}  // namespace clawdin
