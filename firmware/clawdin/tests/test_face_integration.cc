// Integration with the real face engine (firmware/face). Only built when the
// engine is present (run_host_tests.py adds -DCLAWDIN_HAVE_FACE=1).
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>

#include "clawdin_face.h"
#include "face_bridge.h"
#include "frame_compositor.h"
#include "gesture_director.h"
#include "mini_test.h"

using namespace clawdin;

namespace {

void FillThunk(void* user, int x, int y, int w, int h, Rgb c, uint8_t a) {
    static_cast<FrameCompositor*>(user)->AddRect(x, y, w, h, c.r, c.g, c.b, a);
}

bool Exists(const char* id) { return FaceEngine::gestureCategory(id) != nullptr; }

constexpr double kPixelsPerMs = 10000.0;  // 40 MHz QSPI x 4 lines / 16 bpp

}  // namespace

TEST(face_director_ids_exist_in_engine) {
    const char* bases[] = {gid::kReposo,     gid::kEscuchando, gid::kPensando,  gid::kHablando,
                           gid::kContento,   gid::kTriste,     gid::kEnojado,   gid::kConfundido,
                           gid::kEnamorado,  gid::kTrabajando, gid::kEsperando, gid::kMimos,
                           gid::kDurmiendo,  gid::kReloj,      gid::kFoco,      gid::kHambre,
                           gid::kActualizando};
    for (const char* id : bases) {
        mini::Checks()++;
        if (!Exists(id) || FaceEngine::gestureIsOneShot(id)) {
            mini::Fail(__FILE__, __LINE__, std::string("base desconocida o no persistente: ") + id);
        }
    }
    const char* shots[] = {gid::kSorprendido, gid::kNoEntendi, gid::kUps,      gid::kRisa,
                           gid::kAprobado,    gid::kDenegado,  gid::kTareaLista, gid::kSubirNivel,
                           gid::kMirada,      gid::kToque,     gid::kMareado,  gid::kSiesta,
                           gid::kUpa,         gid::kEnCasa,    gid::kSinSenal, gid::kVolumen,
                           gid::kNacimiento,  gid::kTeVi};
    for (const char* id : shots) {
        mini::Checks()++;
        if (!FaceEngine::gestureIsOneShot(id)) {
            mini::Fail(__FILE__, __LINE__, std::string("gesto de una vez desconocido: ") + id);
        }
    }
    // New ids: the engine may not have them yet; their fallbacks must exist.
    struct Pair {
        const char* id;
        const char* fallback;
    };
    // Same pairs as the director's RequestOneShot calls.
    const Pair news[] = {{gid::kFallo, gid::kUps},
                         {gid::kEnLaCompu, gid::kNoEntendi},
                         {gid::kSubirNivelCompacto, gid::kTeVi}};
    for (const Pair& p : news) {
        if (!Exists(p.id)) {
            std::printf("    aviso: el motor todavia no tiene '%s' (se usa %s)\n", p.id,
                        p.fallback ? p.fallback : "nada");
            // Without the gesture and without a fallback nothing would be shown.
            mini::Checks()++;
            if (p.fallback == nullptr) {
                mini::Fail(__FILE__, __LINE__, std::string("sin gesto ni alternativa: ") + p.id);
            }
        }
        if (p.fallback) CHECK(FaceEngine::gestureIsOneShot(p.fallback));
    }
}

TEST(face_every_gesture_through_the_compositor) {
    FrameCompositor comp;
    std::vector<uint16_t> band(static_cast<size_t>(comp.width()) * comp.band_rows());
    double worst_ms_all = 0;
    const char* worst_id = "";
    int overflow = 0;
    int bad_bg = 0;
    for (int style = 0; style < 2; style++) {
        for (int i = 0; i < FaceEngine::gestureCount(); i++) {
            const char* id = FaceEngine::gestureId(i);
            FaceEngine face;
            face.setStyle(static_cast<Style>(style));
            face.setSeed(1234);
            uint32_t now = 5000;
            if (FaceEngine::gestureIsOneShot(id)) {
                face.play(id, now);
            } else {
                face.setBase(id, now);
            }
            comp.ForceFullRedraw();
            double total = 0, worst = 0;
            const int frames = 90;  // 3 s at 30 fps
            for (int f = 0; f < frames; f++) {
                now += 33;
                comp.BeginFrame();
                face.render(now, FillThunk, &comp);
                comp.EndFrame();
                if (comp.overflowed()) overflow++;
                if (comp.rect_count() == 0) bad_bg++;
                // Rasterize every dirty band like the device would.
                for (int b = 0; b < comp.band_count(); b++) {
                    int x0, x1, y0, y1;
                    if (comp.BandDirty(b, &x0, &x1, &y0, &y1)) {
                        comp.RasterizeBand(b, x0, x1, band.data(), true);
                    }
                }
                if (f == 0) continue;
                const double ms = comp.DirtyPixelCount() / kPixelsPerMs;
                total += ms;
                if (ms > worst) worst = ms;
            }
            if (worst > worst_ms_all) {
                worst_ms_all = worst;
                worst_id = id;
            }
            if (style == 0) {
                std::printf("    %-13s promedio %5.2f ms  peor %5.2f ms\n", id, total / (frames - 1),
                            worst);
            }
        }
    }
    std::printf("    peor caso: '%s' con %.2f ms por cuadro (cuadro completo: 21.7 ms)\n", worst_id,
                worst_ms_all);
    CHECK_EQ(overflow, 0);
    CHECK_EQ(bad_bg, 0);
}

TEST(face_bridge_applies_fallbacks_and_reasserts_base) {
    FaceEngine face;
    FaceBridge bridge(&face);
    uint32_t now = 1000;

    FaceCommand base;
    base.type = CommandType::SetBase;
    base.id = gid::kHablando;
    CHECK(bridge.Apply(base, now));
    CHECK_STR(face.baseId(), gid::kHablando);

    // Unknown one-shot with a one-shot fallback.
    FaceCommand shot;
    shot.type = CommandType::PlayOneShot;
    shot.id = "no_existe";
    shot.fallback = gid::kUps;
    CHECK(bridge.Apply(shot, now));
    CHECK_STR(face.activeId(), gid::kUps);

    // A persistent fallback for a one-shot is never played (it would move the base).
    shot.id = "no_existe";
    shot.fallback = gid::kContento;
    CHECK(!bridge.Apply(shot, now));
    CHECK_STR(face.baseId(), gid::kHablando);

    // 'risa' goes to 'reposo' by itself; the bridge puts 'hablando' back.
    shot.id = gid::kRisa;
    shot.fallback = nullptr;
    CHECK(bridge.Apply(shot, now));
    for (int f = 0; f < 100; f++) {
        now += 33;
        face.render(now, nullptr, nullptr);
        bridge.AfterRender(nullptr, now);
    }
    CHECK(!face.isOneShotPlaying());
    CHECK_STR(face.baseId(), gid::kHablando);
}

TEST(face_bridge_interrupt_cuts_celebration) {
    FaceEngine face;
    FaceBridge bridge(&face);
    uint32_t now = 1000;
    FaceCommand shot;
    shot.type = CommandType::PlayOneShot;
    shot.id = gid::kSubirNivel;
    bridge.Apply(shot, now);
    now += 300;
    face.render(now, nullptr, nullptr);
    FaceCommand base;
    base.type = CommandType::SetBase;
    base.id = gid::kEsperando;
    base.interrupt = true;
    bridge.Apply(base, now);
    for (int f = 0; f < 12; f++) {  // ~400 ms, far less than the 3 s celebration
        now += 33;
        face.render(now, nullptr, nullptr);
        bridge.AfterRender(nullptr, now);
    }
    CHECK(!face.isOneShotPlaying());
    CHECK_STR(face.activeId(), gid::kEsperando);
}

TEST(face_full_scenario_prompt_approve_and_work) {
    FaceEngine face;
    FaceBridge bridge(&face);
    GestureDirector director;
    FrameCompositor comp;
    uint32_t now = 1000;
    std::vector<std::string> seen;
    std::vector<ApprovalDecision> decisions;

    auto frame = [&]() {
        director.Tick(now);
        FaceCommand cmd;
        while (director.PollCommand(&cmd)) bridge.Apply(cmd, now);
        ApprovalDecision d;
        while (director.PollApproval(&d)) decisions.push_back(d);
        comp.BeginFrame();
        face.render(now, FillThunk, &comp);
        comp.EndFrame();
        bridge.AfterRender(&director, now);
        const char* active = face.activeId();
        if (seen.empty() || seen.back() != active) seen.push_back(active);
    };
    auto run = [&](uint32_t ms) {
        for (uint32_t t = 0; t < ms; t += 33) {
            now += 33;
            frame();
        }
    };

    director.OnBoot(now);  // first boot: 'nacimiento'
    run(5000);
    BuddyHeartbeat hb;
    hb.total = 1;
    hb.running = 1;
    director.OnBuddyHeartbeat(hb, now);
    run(1000);
    hb.waiting = 1;
    hb.SetPrompt("toolu_01", "Bash", "npm test");
    director.OnBuddyHeartbeat(hb, now);
    run(800);
    // Ring drag 200 degrees clockwise at radius 10.5.
    for (int i = 0; i <= 25; i++) {
        const float deg = -90.0f + 8.0f * i;
        const float x = 12.0f + 10.5f * std::cos(deg * 3.14159265f / 180.0f);
        const float y = 12.0f + 10.5f * std::sin(deg * 3.14159265f / 180.0f);
        if (i == 0) {
            director.OnTouchDown(x, y, now);
        } else {
            director.OnTouchMove(x, y, now);
        }
        face.setPointer(x, y, true, now);
        now += 33;
        frame();
    }
    director.OnTouchUp(12.0f, 22.5f, now);
    hb.waiting = 0;
    hb.has_prompt = false;
    director.OnBuddyHeartbeat(hb, now);
    run(3000);
    director.OnBuddyTurnCompleted(now);
    run(3000);

    CHECK_EQ(static_cast<int>(decisions.size()), 1);
    if (!decisions.empty()) {
        CHECK(decisions[0].outcome == ApprovalOutcome::Approved);
        CHECK_STR(decisions[0].prompt_id, "toolu_01");
    }
    auto saw = [&](const char* id) {
        for (const auto& s : seen) {
            if (s == id) return true;
        }
        return false;
    };
    CHECK(saw(gid::kNacimiento));
    CHECK(saw(gid::kTrabajando));
    CHECK(saw(gid::kEsperando));
    CHECK(saw(gid::kAprobado));
    CHECK(saw(gid::kTareaLista));
    CHECK_STR(face.activeId(), gid::kTrabajando);
    CHECK_EQ(bridge.skipped(), 0);
    // No frame of the old prompt face after approving.
    for (size_t i = 0; i + 1 < seen.size(); i++) {
        if (seen[i] == gid::kAprobado) CHECK(seen[i + 1] != gid::kEsperando);
    }
    std::printf("    secuencia:");
    for (const auto& s : seen) std::printf(" %s", s.c_str());
    std::printf("\n");
}
