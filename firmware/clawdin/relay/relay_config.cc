#include "relay_config.h"

#include "relay_codec.h"

namespace clawdin {
namespace relay {
namespace {

bool PlainText(const std::string& s) {
    if (s.empty() || s.size() > kConfigTextMax) return false;
    for (char c : s) {
        const unsigned char u = static_cast<unsigned char>(c);
        if (u <= 0x20 || u == 0x7F) return false;  // no spaces or control characters
    }
    return true;
}

const JsonField* Get(const FlatObject& obj, const char* name, ValueType type) {
    const JsonField* f = FindField(obj, name);
    return (f != nullptr && f->type == type) ? f : nullptr;
}

}  // namespace

bool ParseSettingsJson(const std::string& json, RelaySettings* out, std::string* error) {
    FlatObject obj;
    std::string unused;
    std::string& err = error != nullptr ? *error : unused;
    if (!ParseFlatJson(json.data(), json.size(), &obj)) {
        err = "la configuración no es JSON válido (¿la línea se cortó al copiarla?)";
        return false;
    }
    const JsonField* v = Get(obj, "v", ValueType::Int);
    if (v == nullptr || v->int_overflow || v->num != 1) {
        err = "versión de configuración desconocida";
        return false;
    }
    const JsonField* host = Get(obj, "host", ValueType::String);
    const JsonField* port = Get(obj, "port", ValueType::Int);
    const JsonField* user = Get(obj, "user", ValueType::String);
    const JsonField* pass = Get(obj, "pass", ValueType::String);
    const JsonField* key = Get(obj, "key", ValueType::String);
    const JsonField* id = Get(obj, "id", ValueType::String);
    if (host == nullptr || !PlainText(host->str)) {
        err = "falta el host del broker";
        return false;
    }
    if (port == nullptr || port->int_overflow || port->num < 1 || port->num > 65535) {
        err = "puerto inválido";
        return false;
    }
    if (user == nullptr || !PlainText(user->str) || pass == nullptr || pass->str.empty() ||
        pass->str.size() > kConfigTextMax) {
        err = "faltan el usuario o la clave del aparato en el broker";
        return false;
    }
    if (id == nullptr || !IsValidDeviceId(id->str.c_str())) {
        err = "id de aparato inválido";
        return false;
    }
    RelaySettings s;
    if (key == nullptr || !HexDecode(key->str.data(), key->str.size(), s.key, sizeof(s.key))) {
        err = "la clave HMAC tiene que ser de 64 caracteres hex";
        return false;
    }
    s.host = host->str;
    s.port = static_cast<int>(port->num);
    s.user = user->str;
    s.pass = pass->str;
    s.device_id = id->str;
    if (out != nullptr) *out = s;
    return true;
}

bool ParseSettingsArg(const std::string& base64, std::string* json, RelaySettings* out, std::string* error) {
    std::string decoded;
    if (!Base64Decode(base64.data(), base64.size(), &decoded)) {
        if (error != nullptr) *error = "no es base64 válido (¿la línea se cortó al copiarla?)";
        return false;
    }
    if (!ParseSettingsJson(decoded, out, error)) return false;
    if (json != nullptr) *json = decoded;
    return true;
}

std::string DescribeSettings(const RelaySettings& s) {
    return "broker " + s.host + ":" + std::to_string(s.port) + ", usuario " + s.user + ", aparato " +
           s.device_id + ", clave " + HexEncode(s.key, 2) + "...";
}

}  // namespace relay
}  // namespace clawdin
