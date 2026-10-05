// JSON mínimo para el protocolo "Hardware Buddy" de Claude Desktop.
//
// C++17 puro, sin ESP-IDF y sin memoria dinámica: corre en la tarea de BLE
// del aparato y en los tests de la PC. No arma un árbol: Parse() valida la
// línea entera una vez (gramática estricta de RFC 8259, con un tope de
// anidamiento) y después Get()/NextElement() recorren el texto original a
// demanda. Las líneas son de 8 KB como mucho, así que recorrer de nuevo para
// cada campo no cuesta nada.
//
// Lo que no hace, a propósito:
//   - No valida UTF-8 (los bytes >= 0x80 pasan tal cual; la fuente de los
//     carteles los cambia por '?').
//   - Con claves repetidas, Get() devuelve la primera. JSON.stringify (lo que
//     usa Claude Desktop) nunca las repite.
//   - Los números sólo se leen como enteros (AsInt64/AsUint64); con fracción
//     o exponente, AsInt64 devuelve false.
#pragma once

#include <cstddef>
#include <cstdint>

namespace clawdin {
namespace json {

enum class Type : uint8_t { Invalid, Null, Bool, Number, String, Array, Object };

// Un valor dentro del texto original (que tiene que seguir vivo).
struct Value {
    const char* p = nullptr;  // primer byte del valor (la comilla, la llave...)
    size_t n = 0;             // largo en bytes
    Type type = Type::Invalid;

    bool valid() const { return type != Type::Invalid; }
    bool is(Type t) const { return type == t; }
};

constexpr int kDefaultMaxDepth = 64;

// Valida el documento entero (un solo valor, con espacios alrededor) y
// devuelve la raíz. false si no es JSON válido o se anida más de max_depth.
bool Parse(const char* text, size_t len, Value* root, int max_depth = kDefaultMaxDepth);

// Miembro `key` de un objeto (comparando la clave ya decodificada).
// Devuelve un Value inválido si `object` no es un objeto o no tiene la clave.
Value Get(const Value& object, const char* key);

// Recorrido de un arreglo:
//   ArrayIter it; Value v;
//   if (BeginArray(arr, &it)) while (NextElement(&it, &v)) { ... }
struct ArrayIter {
    const char* p = nullptr;
    const char* end = nullptr;
    bool first = true;
};
bool BeginArray(const Value& array, ArrayIter* it);
bool NextElement(ArrayIter* it, Value* out);
size_t ArraySize(const Value& array);

bool AsBool(const Value& v, bool* out);
// Sólo enteros sin fracción ni exponente, dentro del rango del tipo.
bool AsInt64(const Value& v, int64_t* out);
bool AsUint64(const Value& v, uint64_t* out);

// Cómo salió una copia de string.
struct StringInfo {
    size_t length = 0;         // bytes escritos (sin el cero final)
    size_t full_length = 0;    // bytes que tendría la copia entera
    bool truncated = false;    // no entró entero en `out`
    bool has_nul = false;      // traía \u0000 (se escribió como '?')
    bool has_control = false;  // traía caracteres de control (C0 salvo \t, \n y \r; DEL; C1), escapados o crudos
};

// Decodifica un string JSON a UTF-8 en `out` (siempre termina en cero).
// Nunca corta un carácter UTF-8 a la mitad. false si `v` no es un string.
bool CopyString(const Value& v, char* out, size_t out_size, StringInfo* info = nullptr);

// Compara el string decodificado con `text` (sin copiarlo).
bool StringEquals(const Value& v, const char* text);

// El contenido crudo del string, entre las comillas, tal como vino (con los
// escapes). Sirve para devolver un id exactamente igual. false si no es string.
bool RawString(const Value& v, const char** raw, size_t* raw_len);

// ---------------------------------------------------------------------------
// Escritura: un JSON por línea, en un buffer fijo.

class Writer {
public:
    Writer(char* buffer, size_t capacity);

    Writer& BeginObject();
    Writer& EndObject();
    Writer& BeginArray();
    Writer& EndArray();
    Writer& Key(const char* key);  // la clave se escapa
    Writer& String(const char* text);
    Writer& String(const char* text, size_t len);
    // Contenido ya escapado y validado (por ejemplo, el de RawString).
    Writer& RawStringContent(const char* raw, size_t len);
    Writer& Int(int64_t value);
    Writer& Uint(uint64_t value);
    Writer& Bool(bool value);
    Writer& Null();
    // Agrega '\n' al final (las líneas del protocolo terminan así).
    Writer& Newline();

    bool ok() const { return !overflow_ && depth_ == 0; }
    bool overflow() const { return overflow_; }
    const char* data() const { return buf_; }
    size_t size() const { return len_; }

private:
    static constexpr int kMaxDepth = 8;
    void Separator();
    void Put(char c);
    void PutRaw(const char* s, size_t n);
    void PutEscaped(const char* s, size_t n);

    char* buf_;
    size_t cap_;
    size_t len_ = 0;
    bool overflow_ = false;
    int depth_ = 0;
    bool need_comma_[kMaxDepth + 1] = {};
    bool after_key_ = false;
};

}  // namespace json
}  // namespace clawdin
