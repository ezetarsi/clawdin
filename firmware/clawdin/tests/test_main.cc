// Host test runner for firmware/clawdin (director, motion, compositor).
#include <cstdio>

#include "mini_test.h"

int main() {
    int failed_tests = 0;
    for (const auto& test : mini::Registry()) {
        const int before = mini::Failures();
        std::printf("[ RUN  ] %s\n", test.name);
        std::fflush(stdout);  // si se cae, el log dice en qué prueba
        test.fn();
        const bool ok = mini::Failures() == before;
        if (!ok) failed_tests++;
        std::printf("[ %s ] %s\n", ok ? " OK " : "FAIL", test.name);
    }
    std::printf("\n%zu pruebas, %d verificaciones, %d pruebas fallidas, %d verificaciones fallidas\n",
                mini::Registry().size(), mini::Checks(), failed_tests, mini::Failures());
    return failed_tests == 0 ? 0 : 1;
}
