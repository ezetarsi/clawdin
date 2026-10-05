#include "relay_codec.h"

#include <cstring>

namespace clawdin {
namespace relay {
namespace {

int HexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

void AppendUtf8(std::string* out, uint32_t cp) {
    if (cp < 0x80) {
        out->push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out->push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out->push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out->push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out->push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out->push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out->push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out->push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out->push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out->push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

class Parser {
public:
    Parser(const char* data, size_t len) : p_(data), end_(data + len) {}

    bool ParseObject(FlatObject* out) {
        out->clear();
        SkipWs();
        if (!Eat('{')) return false;
        SkipWs();
        if (Eat('}')) return AtEnd();
        for (;;) {
            JsonField field;
            if (!ParseString(&field.name)) return false;
            SkipWs();
            if (!Eat(':')) return false;
            SkipWs();
            if (!ParseValue(&field)) return false;
            for (const JsonField& seen : *out) {
                if (seen.name == field.name) return false;  // duplicate key
            }
            out->push_back(std::move(field));
            SkipWs();
            if (Eat(',')) {
                SkipWs();
                continue;
            }
            if (Eat('}')) return AtEnd();
            return false;
        }
    }

private:
    bool AtEnd() {
        SkipWs();
        return p_ == end_;
    }

    void SkipWs() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\n' || *p_ == '\r')) p_++;
    }

    bool Eat(char c) {
        if (p_ < end_ && *p_ == c) {
            p_++;
            return true;
        }
        return false;
    }

    bool Hex4(uint32_t* out) {
        if (end_ - p_ < 4) return false;
        uint32_t v = 0;
        for (int i = 0; i < 4; i++) {
            const int h = HexValue(p_[i]);
            if (h < 0) return false;
            v = (v << 4) | static_cast<uint32_t>(h);
        }
        p_ += 4;
        *out = v;
        return true;
    }

    bool ParseString(std::string* out) {
        if (!Eat('"')) return false;
        out->clear();
        while (p_ < end_) {
            const unsigned char c = static_cast<unsigned char>(*p_++);
            if (c == '"') return true;
            if (c < 0x20) return false;  // raw control characters are not JSON
            if (c != '\\') {
                out->push_back(static_cast<char>(c));
                continue;
            }
            if (p_ >= end_) return false;
            const char e = *p_++;
            switch (e) {
                case '"': out->push_back('"'); break;
                case '\\': out->push_back('\\'); break;
                case '/': out->push_back('/'); break;
                case 'b': out->push_back('\b'); break;
                case 'f': out->push_back('\f'); break;
                case 'n': out->push_back('\n'); break;
                case 'r': out->push_back('\r'); break;
                case 't': out->push_back('\t'); break;
                case 'u': {
                    uint32_t cp = 0;
                    if (!Hex4(&cp)) return false;
                    if (cp >= 0xDC00 && cp <= 0xDFFF) return false;  // lone low surrogate
                    if (cp >= 0xD800 && cp <= 0xDBFF) {
                        uint32_t low = 0;
                        if (end_ - p_ < 2 || p_[0] != '\\' || p_[1] != 'u') return false;
                        p_ += 2;
                        if (!Hex4(&low) || low < 0xDC00 || low > 0xDFFF) return false;
                        cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
                    }
                    AppendUtf8(out, cp);
                    break;
                }
                default:
                    return false;
            }
        }
        return false;
    }

    bool Literal(const char* word) {
        const size_t n = std::strlen(word);
        if (static_cast<size_t>(end_ - p_) < n || std::memcmp(p_, word, n) != 0) return false;
        p_ += n;
        return true;
    }

    bool ParseNumber(JsonField* f) {
        bool negative = Eat('-');
        if (p_ >= end_ || *p_ < '0' || *p_ > '9') return false;
        uint64_t magnitude = 0;
        bool overflow = false;
        if (*p_ == '0') {
            p_++;  // "01" is rejected by the caller (expects ',' or '}')
        } else {
            while (p_ < end_ && *p_ >= '0' && *p_ <= '9') {
                const uint64_t digit = static_cast<uint64_t>(*p_ - '0');
                if (magnitude > (static_cast<uint64_t>(INT64_MAX) - digit) / 10) {
                    overflow = true;
                } else {
                    magnitude = magnitude * 10 + digit;
                }
                p_++;
            }
        }
        if (p_ < end_ && (*p_ == '.' || *p_ == 'e' || *p_ == 'E')) return false;  // no floats
        f->type = ValueType::Int;
        f->int_overflow = overflow;
        f->num = overflow ? 0 : (negative ? -static_cast<int64_t>(magnitude) : static_cast<int64_t>(magnitude));
        return true;
    }

    bool ParseValue(JsonField* f) {
        if (p_ >= end_) return false;
        const char c = *p_;
        if (c == '"') {
            f->type = ValueType::String;
            return ParseString(&f->str);
        }
        if (c == 't' && Literal("true")) {
            f->type = ValueType::Bool;
            f->boolean = true;
            return true;
        }
        if (c == 'f' && Literal("false")) {
            f->type = ValueType::Bool;
            f->boolean = false;
            return true;
        }
        if (c == 'n' && Literal("null")) {
            f->type = ValueType::Null;
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) return ParseNumber(f);
        return false;  // objects, arrays, NaN, Infinity...
    }

    const char* p_;
    const char* end_;
};

}  // namespace

bool IsValidUtf8(const char* data, size_t len) {
    const unsigned char* s = reinterpret_cast<const unsigned char*>(data);
    size_t i = 0;
    while (i < len) {
        const unsigned char c = s[i];
        if (c < 0x80) {
            i++;
            continue;
        }
        size_t n;
        uint32_t cp;
        if (c >= 0xC2 && c <= 0xDF) {
            n = 1;
            cp = c & 0x1F;
        } else if (c >= 0xE0 && c <= 0xEF) {
            n = 2;
            cp = c & 0x0F;
        } else if (c >= 0xF0 && c <= 0xF4) {
            n = 3;
            cp = c & 0x07;
        } else {
            return false;  // continuation byte, overlong lead (C0/C1) or > F4
        }
        if (len - i <= n) return false;  // truncated sequence
        for (size_t k = 1; k <= n; k++) {
            if ((s[i + k] & 0xC0) != 0x80) return false;
            cp = (cp << 6) | (s[i + k] & 0x3F);
        }
        if ((n == 2 && cp < 0x800) || (n == 3 && (cp < 0x10000 || cp > 0x10FFFF))) return false;
        if (cp >= 0xD800 && cp <= 0xDFFF) return false;
        i += n + 1;
    }
    return true;
}

bool ParseFlatJson(const char* data, size_t len, FlatObject* out) {
    if (data == nullptr || out == nullptr) return false;
    if (!IsValidUtf8(data, len)) return false;
    Parser parser(data, len);
    return parser.ParseObject(out);
}

const JsonField* FindField(const FlatObject& object, const char* name) {
    for (const JsonField& f : object) {
        if (f.name == name) return &f;
    }
    return nullptr;
}

void AppendJsonString(std::string* out, const std::string& value) {
    static const char kHex[] = "0123456789abcdef";
    out->push_back('"');
    for (const char ch : value) {
        const unsigned char c = static_cast<unsigned char>(ch);
        if (c == '"' || c == '\\') {
            out->push_back('\\');
            out->push_back(static_cast<char>(c));
        } else if (c < 0x20) {
            out->append("\\u00");
            out->push_back(kHex[c >> 4]);
            out->push_back(kHex[c & 0x0F]);
        } else {
            out->push_back(static_cast<char>(c));
        }
    }
    out->push_back('"');
}

std::string WriteFlatJson(const FlatObject& object) {
    std::string out = "{";
    bool first = true;
    for (const JsonField& f : object) {
        if (!first) out.push_back(',');
        first = false;
        AppendJsonString(&out, f.name);
        out.push_back(':');
        switch (f.type) {
            case ValueType::String: AppendJsonString(&out, f.str); break;
            case ValueType::Int: out += std::to_string(f.num); break;
            case ValueType::Bool: out += f.boolean ? "true" : "false"; break;
            case ValueType::Null: out += "null"; break;
        }
    }
    out.push_back('}');
    return out;
}

std::string HexEncode(const uint8_t* data, size_t len) {
    static const char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(len * 2);
    for (size_t i = 0; i < len; i++) {
        out.push_back(kHex[data[i] >> 4]);
        out.push_back(kHex[data[i] & 0x0F]);
    }
    return out;
}

bool HexDecode(const char* hex, size_t hex_len, uint8_t* out, size_t out_len) {
    if (hex == nullptr || hex_len != out_len * 2) return false;
    for (size_t i = 0; i < out_len; i++) {
        const int hi = HexValue(hex[2 * i]);
        const int lo = HexValue(hex[2 * i + 1]);
        if (hi < 0 || lo < 0) return false;
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    return true;
}

bool Base64Decode(const char* data, size_t len, std::string* out) {
    if (data == nullptr || out == nullptr || len % 4 != 0) return false;
    out->clear();
    out->reserve(len / 4 * 3);
    auto value = [](char c) -> int {
        if (c >= 'A' && c <= 'Z') return c - 'A';
        if (c >= 'a' && c <= 'z') return c - 'a' + 26;
        if (c >= '0' && c <= '9') return c - '0' + 52;
        if (c == '+') return 62;
        if (c == '/') return 63;
        return -1;
    };
    for (size_t i = 0; i < len; i += 4) {
        const bool last = i + 4 == len;
        int v[4];
        int pad = 0;
        for (int k = 0; k < 4; k++) {
            const char c = data[i + k];
            if (c == '=' && last && k >= 2) {
                v[k] = 0;
                pad++;
                continue;
            }
            if (pad > 0) return false;  // "=" in the middle
            v[k] = value(c);
            if (v[k] < 0) return false;
        }
        const uint32_t triple = (static_cast<uint32_t>(v[0]) << 18) | (static_cast<uint32_t>(v[1]) << 12) |
                                (static_cast<uint32_t>(v[2]) << 6) | static_cast<uint32_t>(v[3]);
        out->push_back(static_cast<char>((triple >> 16) & 0xFF));
        if (pad < 2) out->push_back(static_cast<char>((triple >> 8) & 0xFF));
        if (pad < 1) out->push_back(static_cast<char>(triple & 0xFF));
    }
    return true;
}

JsonField StringField(const char* name, const std::string& value) {
    JsonField f;
    f.name = name;
    f.type = ValueType::String;
    f.str = value;
    return f;
}

JsonField IntField(const char* name, int64_t value) {
    JsonField f;
    f.name = name;
    f.type = ValueType::Int;
    f.num = value;
    return f;
}

JsonField BoolField(const char* name, bool value) {
    JsonField f;
    f.name = name;
    f.type = ValueType::Bool;
    f.boolean = value;
    return f;
}

}  // namespace relay
}  // namespace clawdin
