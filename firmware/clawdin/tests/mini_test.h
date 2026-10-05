// Minimal test runner (no external frameworks).
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace mini {

struct TestCase {
    const char* name;
    void (*fn)();
};

inline std::vector<TestCase>& Registry() {
    static std::vector<TestCase> registry;
    return registry;
}

struct Registrar {
    Registrar(const char* name, void (*fn)()) { Registry().push_back({name, fn}); }
};

inline int& Failures() {
    static int failures = 0;
    return failures;
}

inline int& Checks() {
    static int checks = 0;
    return checks;
}

inline std::string Show(const char* v) { return v ? std::string("\"") + v + "\"" : "null"; }
inline std::string Show(const std::string& v) { return "\"" + v + "\""; }
inline std::string Show(bool v) { return v ? "true" : "false"; }
inline std::string Show(int v) { return std::to_string(v); }
inline std::string Show(unsigned v) { return std::to_string(v); }
inline std::string Show(long v) { return std::to_string(v); }
inline std::string Show(unsigned long v) { return std::to_string(v); }
inline std::string Show(long long v) { return std::to_string(v); }
inline std::string Show(unsigned long long v) { return std::to_string(v); }
inline std::string Show(double v) { return std::to_string(v); }
template <typename T>
std::string Show(const T&) {
    return "<valor>";
}

inline void Fail(const char* file, int line, const std::string& what) {
    Failures()++;
    std::printf("    FALLO %s:%d: %s\n", file, line, what.c_str());
}

}  // namespace mini

#define TEST(name)                                         \
    static void name();                                    \
    static mini::Registrar name##_registrar(#name, name);  \
    static void name()

#define CHECK(cond)                                    \
    do {                                               \
        mini::Checks()++;                              \
        if (!(cond)) mini::Fail(__FILE__, __LINE__, #cond); \
    } while (0)

#define CHECK_EQ(a, b)                                                                     \
    do {                                                                                   \
        mini::Checks()++;                                                                  \
        auto _va = (a);                                                                    \
        auto _vb = (b);                                                                    \
        if (!(_va == _vb))                                                                 \
            mini::Fail(__FILE__, __LINE__,                                                 \
                       std::string(#a " == " #b " (") + mini::Show(_va) + " vs " +         \
                           mini::Show(_vb) + ")");                                         \
    } while (0)

#define CHECK_STR(a, b)                                                                    \
    do {                                                                                   \
        mini::Checks()++;                                                                  \
        const char* _sa = (a);                                                             \
        const char* _sb = (b);                                                             \
        if (!(_sa && _sb && std::strcmp(_sa, _sb) == 0))                                   \
            mini::Fail(__FILE__, __LINE__,                                                 \
                       std::string(#a " == " #b " (") + mini::Show(_sa) + " vs " +         \
                           mini::Show(_sb) + ")");                                         \
    } while (0)
