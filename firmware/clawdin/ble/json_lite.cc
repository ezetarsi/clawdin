#include "json_lite.h"

#include <cstdio>
#include <cstring>

namespace clawdin {
namespace json {

namespace {

constexpr int kHardMaxDepth = 256;

bool IsWs(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; }
bool IsDigit(char c) { return c >= '0' && c <= '9'; }

int HexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

const char* SkipWs(const char* p, const char* e) {
    while (p < e && IsWs(*p)) ++p;
    return p;
}

// p apunta a la comilla de apertura. Devuelve el byte siguiente a la comilla
// de cierre, o nullptr si el string no es válido.
const char* ScanString(const char* p, const char* e) {
    if (p >= e || *p != '"') return nullptr;
    ++p;
    while (p < e) {
        const unsigned char c = static_cast<unsigned char>(*p);
        if (c == '"') return p + 1;
        if (c < 0x20) return nullptr;  // los de control van escapados
        if (c != '\\') {
            ++p;
            continue;
        }
        ++p;
        if (p >= e) return nullptr;
        switch (*p) {
            case '"': case '\\': case '/': case 'b': case 'f': case 'n': case 'r': case 't':
                ++p;
                break;
            case 'u':
                if (e - p < 5) return nullptr;
                for (int i = 1; i <= 4; i++) {
                    if (HexValue(p[i]) < 0) return nullptr;
                }
                p += 5;
                break;
            default:
                return nullptr;
        }
    }
    return nullptr;
}

const char* ScanNumber(const char* p, const char* e) {
    if (p < e && *p == '-') ++p;
    if (p >= e) return nullptr;
    if (*p == '0') {
        ++p;
    } else if (*p >= '1' && *p <= '9') {
        while (p < e && IsDigit(*p)) ++p;
    } else {
        return nullptr;
    }
    if (p < e && *p == '.') {
        ++p;
        if (p >= e || !IsDigit(*p)) return nullptr;
        while (p < e && IsDigit(*p)) ++p;
    }
    if (p < e && (*p == 'e' || *p == 'E')) {
        ++p;
        if (p < e && (*p == '+' || *p == '-')) ++p;
        if (p >= e || !IsDigit(*p)) return nullptr;
        while (p < e && IsDigit(*p)) ++p;
    }
    return p;
}

const char* ScanLiteral(const char* p, const char* e, const char* word) {
    const size_t n = std::strlen(word);
    if (static_cast<size_t>(e - p) < n || std::memcmp(p, word, n) != 0) return nullptr;
    return p + n;
}

Type TypeOf(char c) {
    switch (c) {
        case '{': return Type::Object;
        case '[': return Type::Array;
        case '"': return Type::String;
        case 't': case 'f': return Type::Bool;
        case 'n': return Type::Null;
        default: return Type::Number;
    }
}

// Salta un valor que ya pasó por Parse(). Devuelve el byte siguiente.
const char* SkipValue(const char* p, const char* e) {
    if (p >= e) return nullptr;
    switch (*p) {
        case '"':
            return ScanString(p, e);
        case '{':
        case '[': {
            int depth = 0;
            while (p < e) {
                const char c = *p;
                if (c == '"') {
                    p = ScanString(p, e);
                    if (p == nullptr) return nullptr;
                    continue;
                }
                if (c == '{' || c == '[') {
                    depth++;
                } else if (c == '}' || c == ']') {
                    depth--;
                    if (depth == 0) return p + 1;
                }
                ++p;
            }
            return nullptr;
        }
        case 't': return ScanLiteral(p, e, "true");
        case 'f': return ScanLiteral(p, e, "false");
        case 'n': return ScanLiteral(p, e, "null");
        default: return ScanNumber(p, e);
    }
}

// Escribe en `out` (hasta 4 bytes) el UTF-8 de un punto de código.
size_t EncodeUtf8(uint32_t cp, char* out) {
    if (cp < 0x80) {
        out[0] = static_cast<char>(cp);
        return 1;
    }
    if (cp < 0x800) {
        out[0] = static_cast<char>(0xC0 | (cp >> 6));
        out[1] = static_cast<char>(0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp < 0x10000) {
        out[0] = static_cast<char>(0xE0 | (cp >> 12));
        out[1] = static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
        out[2] = static_cast<char>(0x80 | (cp & 0x3F));
        return 3;
    }
    out[0] = static_cast<char>(0xF0 | (cp >> 18));
    out[1] = static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
    out[2] = static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
    out[3] = static_cast<char>(0x80 | (cp & 0x3F));
    return 4;
}

uint32_t Hex4(const char* p) {
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) v = (v << 4) | static_cast<uint32_t>(HexValue(p[i]));
    return v;
}

// Una "unidad" del string decodificado: un carácter UTF-8 entero (de 1 a 4
// bytes). `p` avanza; e es la comilla de cierre. Marca NUL y controles.
size_t NextUnit(const char** pp, const char* e, char out[4], bool* nul, bool* control) {
    const char* p = *pp;
    const unsigned char c = static_cast<unsigned char>(*p);
    if (c != '\\') {
        // Byte crudo: si es el comienzo de una secuencia UTF-8 la copiamos
        // entera para no cortarla nunca a la mitad.
        size_t k = 1;
        if (c >= 0xF0 && c <= 0xF7) {
            k = 4;
        } else if (c >= 0xE0) {
            k = c <= 0xEF ? 3 : 1;
        } else if (c >= 0xC0) {
            k = 2;
        }
        if (static_cast<size_t>(e - p) < k) k = 1;
        for (size_t i = 1; i < k; i++) {
            if ((static_cast<unsigned char>(p[i]) & 0xC0) != 0x80) {
                k = 1;
                break;
            }
        }
        // DEL (0x7F) y los controles C1 (U+0080..U+009F, C2 80..C2 9F) se
        // pueden mandar crudos en JSON: cuentan igual que escapados.
        if (c == 0x7F || (k == 2 && c == 0xC2 && static_cast<unsigned char>(p[1]) <= 0x9F)) *control = true;
        std::memcpy(out, p, k);
        *pp = p + k;
        return k;
    }
    ++p;
    char simple = 0;
    switch (*p) {
        case '"': simple = '"'; break;
        case '\\': simple = '\\'; break;
        case '/': simple = '/'; break;
        case 'b': simple = '\b'; *control = true; break;
        case 'f': simple = '\f'; *control = true; break;
        case 'n': simple = '\n'; break;
        case 'r': simple = '\r'; break;
        case 't': simple = '\t'; break;
        default: break;
    }
    if (simple != 0) {
        out[0] = simple;
        *pp = p + 1;
        return 1;
    }
    // \uXXXX (con par sustituto si corresponde)
    uint32_t cp = Hex4(p + 1);
    p += 5;
    if (cp >= 0xD800 && cp <= 0xDBFF) {
        if (e - p >= 6 && p[0] == '\\' && p[1] == 'u') {
            const uint32_t low = Hex4(p + 2);
            if (low >= 0xDC00 && low <= 0xDFFF) {
                cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
                p += 6;
            } else {
                cp = 0xFFFD;
            }
        } else {
            cp = 0xFFFD;
        }
    } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
        cp = 0xFFFD;  // sustituto bajo suelto
    }
    *pp = p;
    if (cp == 0) {
        *nul = true;
        out[0] = '?';  // un NUL cortaría el string en C: se ve como '?'
        return 1;
    }
    if (cp < 0x20 && cp != '\t' && cp != '\n' && cp != '\r') *control = true;
    if (cp >= 0x7F && cp <= 0x9F) *control = true;  // DEL y los controles C1
    return EncodeUtf8(cp, out);
}

}  // namespace

bool Parse(const char* text, size_t len, Value* root, int max_depth) {
    if (text == nullptr || root == nullptr) return false;
    *root = Value();
    if (max_depth < 1) max_depth = 1;
    if (max_depth > kHardMaxDepth) max_depth = kHardMaxDepth;
    char stack[kHardMaxDepth];
    int depth = 0;
    const char* e = text + len;
    const char* p = SkipWs(text, e);
    const char* start = p;
    if (p >= e) return false;

    for (;;) {
        // ---- un valor en p
        p = SkipWs(p, e);
        if (p >= e) return false;
        const char c = *p;
        if (c == '{' || c == '[') {
            if (depth >= max_depth) return false;
            stack[depth++] = c;
            p = SkipWs(p + 1, e);
            if (p >= e) return false;
            if ((c == '{' && *p == '}') || (c == '[' && *p == ']')) {
                ++p;
                depth--;
            } else if (c == '{') {
                p = ScanString(p, e);
                if (p == nullptr) return false;
                p = SkipWs(p, e);
                if (p >= e || *p != ':') return false;
                ++p;
                continue;  // el valor del primer miembro
            } else {
                continue;  // el primer elemento
            }
        } else if (c == '"') {
            p = ScanString(p, e);
        } else if (c == 't') {
            p = ScanLiteral(p, e, "true");
        } else if (c == 'f') {
            p = ScanLiteral(p, e, "false");
        } else if (c == 'n') {
            p = ScanLiteral(p, e, "null");
        } else if (c == '-' || IsDigit(c)) {
            p = ScanNumber(p, e);
        } else {
            return false;
        }
        if (p == nullptr) return false;

        // ---- el valor terminó: cerrar contenedores o seguir con el próximo
        for (;;) {
            if (depth == 0) {
                const char* end = p;
                if (SkipWs(p, e) != e) return false;  // basura después de la raíz
                root->p = start;
                root->n = static_cast<size_t>(end - start);
                root->type = TypeOf(*start);
                return true;
            }
            p = SkipWs(p, e);
            if (p >= e) return false;
            const char top = stack[depth - 1];
            if (*p == ',') {
                p = SkipWs(p + 1, e);
                if (top == '{') {
                    p = ScanString(p, e);
                    if (p == nullptr) return false;
                    p = SkipWs(p, e);
                    if (p >= e || *p != ':') return false;
                    ++p;
                }
                break;  // el próximo valor
            }
            if ((top == '{' && *p == '}') || (top == '[' && *p == ']')) {
                ++p;
                depth--;
                continue;
            }
            return false;
        }
    }
}

Value Get(const Value& object, const char* key) {
    if (!object.is(Type::Object) || key == nullptr) return Value();
    const char* end = object.p + object.n;  // incluye la llave de cierre
    const char* p = SkipWs(object.p + 1, end);
    while (p < end && *p == '"') {
        Value k;
        k.p = p;
        const char* q = ScanString(p, end);
        if (q == nullptr) return Value();
        k.n = static_cast<size_t>(q - p);
        k.type = Type::String;
        p = SkipWs(q, end);
        if (p >= end || *p != ':') return Value();
        p = SkipWs(p + 1, end);
        const char* ve = SkipValue(p, end);
        if (ve == nullptr) return Value();
        if (StringEquals(k, key)) {
            Value v;
            v.p = p;
            v.n = static_cast<size_t>(ve - p);
            v.type = TypeOf(*p);
            return v;
        }
        p = SkipWs(ve, end);
        if (p < end && *p == ',') p = SkipWs(p + 1, end);
    }
    return Value();
}

bool BeginArray(const Value& array, ArrayIter* it) {
    if (it == nullptr) return false;
    *it = ArrayIter();
    if (!array.is(Type::Array)) return false;
    it->p = array.p + 1;
    it->end = array.p + array.n;
    it->first = true;
    return true;
}

bool NextElement(ArrayIter* it, Value* out) {
    if (it == nullptr || it->p == nullptr || out == nullptr) return false;
    const char* p = SkipWs(it->p, it->end);
    if (!it->first) {
        if (p >= it->end || *p != ',') {
            it->p = it->end;
            return false;
        }
        p = SkipWs(p + 1, it->end);
    }
    if (p >= it->end || *p == ']') {
        it->p = it->end;
        return false;
    }
    const char* ve = SkipValue(p, it->end);
    if (ve == nullptr) {
        it->p = it->end;
        return false;
    }
    out->p = p;
    out->n = static_cast<size_t>(ve - p);
    out->type = TypeOf(*p);
    it->p = ve;
    it->first = false;
    return true;
}

size_t ArraySize(const Value& array) {
    ArrayIter it;
    Value v;
    size_t n = 0;
    if (BeginArray(array, &it)) {
        while (NextElement(&it, &v)) n++;
    }
    return n;
}

bool AsBool(const Value& v, bool* out) {
    if (!v.is(Type::Bool) || out == nullptr) return false;
    *out = v.p[0] == 't';
    return true;
}

bool AsUint64(const Value& v, uint64_t* out) {
    if (!v.is(Type::Number) || out == nullptr) return false;
    const char* p = v.p;
    const char* e = v.p + v.n;
    if (p < e && *p == '-') {
        // "-0" es cero; cualquier otro negativo no entra.
        if (e - p == 2 && p[1] == '0') {
            *out = 0;
            return true;
        }
        return false;
    }
    uint64_t value = 0;
    for (; p < e; ++p) {
        if (!IsDigit(*p)) return false;  // fracción o exponente
        const uint64_t d = static_cast<uint64_t>(*p - '0');
        if (value > (UINT64_MAX - d) / 10) return false;
        value = value * 10 + d;
    }
    *out = value;
    return true;
}

bool AsInt64(const Value& v, int64_t* out) {
    if (!v.is(Type::Number) || out == nullptr) return false;
    const bool negative = v.n > 0 && v.p[0] == '-';
    Value magnitude = v;
    if (negative) {
        magnitude.p++;
        magnitude.n--;
    }
    uint64_t u = 0;
    if (!AsUint64(magnitude, &u)) return false;
    if (negative) {
        if (u > static_cast<uint64_t>(INT64_MAX) + 1u) return false;
        *out = u == static_cast<uint64_t>(INT64_MAX) + 1u ? INT64_MIN : -static_cast<int64_t>(u);
    } else {
        if (u > static_cast<uint64_t>(INT64_MAX)) return false;
        *out = static_cast<int64_t>(u);
    }
    return true;
}

bool CopyString(const Value& v, char* out, size_t out_size, StringInfo* info) {
    StringInfo local;
    StringInfo& st = info != nullptr ? *info : local;
    st = StringInfo();
    if (out != nullptr && out_size > 0) out[0] = '\0';
    if (!v.is(Type::String)) return false;
    const char* p = v.p + 1;
    const char* e = v.p + v.n - 1;  // la comilla de cierre
    size_t w = 0;
    while (p < e) {
        char unit[4];
        const size_t k = NextUnit(&p, e, unit, &st.has_nul, &st.has_control);
        st.full_length += k;
        if (!st.truncated && out != nullptr && w + k < out_size) {
            std::memcpy(out + w, unit, k);
            w += k;
        } else {
            st.truncated = true;
        }
    }
    if (out != nullptr && out_size > 0) out[w] = '\0';
    st.length = w;
    return true;
}

bool StringEquals(const Value& v, const char* text) {
    if (!v.is(Type::String) || text == nullptr) return false;
    const char* p = v.p + 1;
    const char* e = v.p + v.n - 1;
    size_t i = 0;
    bool nul = false;
    bool control = false;
    while (p < e) {
        char unit[4];
        const size_t k = NextUnit(&p, e, unit, &nul, &control);
        if (nul) return false;  // un NUL nunca es igual a un string de C
        for (size_t j = 0; j < k; j++, i++) {
            if (text[i] == '\0' || text[i] != unit[j]) return false;
        }
    }
    return text[i] == '\0';
}

bool RawString(const Value& v, const char** raw, size_t* raw_len) {
    if (!v.is(Type::String) || v.n < 2) return false;
    if (raw != nullptr) *raw = v.p + 1;
    if (raw_len != nullptr) *raw_len = v.n - 2;
    return true;
}

// ---------------------------------------------------------------------------
// Writer

Writer::Writer(char* buffer, size_t capacity) : buf_(buffer), cap_(capacity) {
    if (buf_ == nullptr || cap_ == 0) {
        overflow_ = true;
    } else {
        buf_[0] = '\0';
    }
}

void Writer::Put(char c) {
    if (overflow_) return;
    if (len_ + 1 >= cap_) {
        overflow_ = true;
        return;
    }
    buf_[len_++] = c;
    buf_[len_] = '\0';
}

void Writer::PutRaw(const char* s, size_t n) {
    for (size_t i = 0; i < n && !overflow_; i++) Put(s[i]);
}

void Writer::PutEscaped(const char* s, size_t n) {
    for (size_t i = 0; i < n && !overflow_; i++) {
        const unsigned char c = static_cast<unsigned char>(s[i]);
        switch (c) {
            case '"': PutRaw("\\\"", 2); break;
            case '\\': PutRaw("\\\\", 2); break;
            case '\n': PutRaw("\\n", 2); break;
            case '\r': PutRaw("\\r", 2); break;
            case '\t': PutRaw("\\t", 2); break;
            case '\b': PutRaw("\\b", 2); break;
            case '\f': PutRaw("\\f", 2); break;
            default:
                if (c < 0x20 || c == 0x7F) {
                    char esc[8];
                    std::snprintf(esc, sizeof(esc), "\\u%04x", c);
                    PutRaw(esc, 6);
                } else {
                    Put(static_cast<char>(c));
                }
        }
    }
}

void Writer::Separator() {
    if (after_key_) {
        after_key_ = false;
        return;
    }
    if (need_comma_[depth_]) Put(',');
    need_comma_[depth_] = true;
}

Writer& Writer::BeginObject() {
    Separator();
    Put('{');
    if (depth_ >= kMaxDepth) {
        overflow_ = true;
        return *this;
    }
    depth_++;
    need_comma_[depth_] = false;
    return *this;
}

Writer& Writer::EndObject() {
    Put('}');
    if (depth_ > 0) {
        depth_--;
    } else {
        overflow_ = true;
    }
    return *this;
}

Writer& Writer::BeginArray() {
    Separator();
    Put('[');
    if (depth_ >= kMaxDepth) {
        overflow_ = true;
        return *this;
    }
    depth_++;
    need_comma_[depth_] = false;
    return *this;
}

Writer& Writer::EndArray() {
    Put(']');
    if (depth_ > 0) {
        depth_--;
    } else {
        overflow_ = true;
    }
    return *this;
}

Writer& Writer::Key(const char* key) {
    Separator();
    Put('"');
    if (key != nullptr) PutEscaped(key, std::strlen(key));
    Put('"');
    Put(':');
    after_key_ = true;
    return *this;
}

Writer& Writer::String(const char* text) { return String(text, text != nullptr ? std::strlen(text) : 0); }

Writer& Writer::String(const char* text, size_t len) {
    Separator();
    Put('"');
    if (text != nullptr) PutEscaped(text, len);
    Put('"');
    return *this;
}

Writer& Writer::RawStringContent(const char* raw, size_t len) {
    Separator();
    Put('"');
    if (raw != nullptr) PutRaw(raw, len);
    Put('"');
    return *this;
}

Writer& Writer::Int(int64_t value) {
    Separator();
    char num[24];
    const int n = std::snprintf(num, sizeof(num), "%lld", static_cast<long long>(value));
    PutRaw(num, n > 0 ? static_cast<size_t>(n) : 0);
    return *this;
}

Writer& Writer::Uint(uint64_t value) {
    Separator();
    char num[24];
    const int n = std::snprintf(num, sizeof(num), "%llu", static_cast<unsigned long long>(value));
    PutRaw(num, n > 0 ? static_cast<size_t>(n) : 0);
    return *this;
}

Writer& Writer::Bool(bool value) {
    Separator();
    PutRaw(value ? "true" : "false", value ? 4 : 5);
    return *this;
}

Writer& Writer::Null() {
    Separator();
    PutRaw("null", 4);
    return *this;
}

Writer& Writer::Newline() {
    Put('\n');
    return *this;
}

}  // namespace json
}  // namespace clawdin
