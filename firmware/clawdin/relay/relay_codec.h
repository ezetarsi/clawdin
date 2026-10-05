// Codec of the relay messages: a strict parser for FLAT JSON objects (string,
// integer, true/false and null values; no floats, nested objects or arrays),
// a JSON writer, hex and base64 helpers and a UTF-8 validator.
//
// The relay protocol (docs/relay.md, tools/relay/relay_protocol.py) only uses
// flat objects, so this is all the JSON the device needs, and it must accept
// and reject exactly what Python's json module does with the relay's checks
// (firmware/clawdin/tests/relay_vectors.json is run by both sides). Pure C++17,
// no ESP-IDF.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace clawdin {
namespace relay {

enum class ValueType : uint8_t { String, Int, Bool, Null };

struct JsonField {
    std::string name;
    ValueType type = ValueType::Null;
    std::string str;          // String: decoded UTF-8 (may contain NUL)
    int64_t num = 0;          // Int
    bool int_overflow = false;  // Int that does not fit in int64_t (the schema rejects it)
    bool boolean = false;     // Bool
};

using FlatObject = std::vector<JsonField>;

// Parses `len` bytes as one flat JSON object. False on anything Python's
// json.loads would reject, plus: invalid UTF-8, floats/exponents, NaN,
// nested objects or arrays, duplicate keys, lone surrogates.
bool ParseFlatJson(const char* data, size_t len, FlatObject* out);

const JsonField* FindField(const FlatObject& object, const char* name);

// Strict UTF-8 (no overlongs, no surrogates, nothing above U+10FFFF).
bool IsValidUtf8(const char* data, size_t len);

// Appends a JSON string literal (quotes included).
void AppendJsonString(std::string* out, const std::string& value);
// Serializes in the given order.
std::string WriteFlatJson(const FlatObject& object);

std::string HexEncode(const uint8_t* data, size_t len);  // lowercase
// Exactly 2*out_len hex characters (either case) -> bytes.
bool HexDecode(const char* hex, size_t hex_len, uint8_t* out, size_t out_len);
// Standard alphabet with '=' padding; whitespace is not allowed.
bool Base64Decode(const char* data, size_t len, std::string* out);

JsonField StringField(const char* name, const std::string& value);
JsonField IntField(const char* name, int64_t value);
JsonField BoolField(const char* name, bool value);

}  // namespace relay
}  // namespace clawdin
