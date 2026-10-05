// El aviso en el bolsillo: un permiso del relay que encuentra la pantalla
// apagada (bolsillo o brillo en 0) la prende mientras dura y pide un "pip"
// (BoardAction::PromptChime): de día y con xiaozhi en reposo; de noche o en
// una charla, sólo la pantalla. Después de la decisión o de los 30 s, la
// pantalla vuelve a como estaba. Los avisos de una sola vía no la prenden.
// Boca abajo el giro no aprueba (nadie mira el cartel); rechazar sí.
#include <cmath>
#include <cstring>
#include <string>
#include <vector>

#include "gesture_director.h"
#include "mini_test.h"
#include "relay_buddy_adapter.h"

using namespace clawdin;

namespace {

constexpr float kPi = 3.14159265f;

struct Pocket : relay::BuddyTarget {
    GestureDirector d;
    uint32_t now = 1000;
    std::vector<ApprovalDecision> decisions;
    int chimes = 0;
    int toggles = 0;
    relay::RelayBuddyAdapter adapter{this, nullptr};

    explicit Pocket(const DirectorConfig& cfg = DirectorConfig()) : d(cfg) {
        d.SetLocalTime(2026278, 15, 0, 0);  // de día
        d.OnVoiceState(VoiceState::Idle, now);
        d.Tick(now);
        Pump();
    }

    void Heartbeat(const BuddyHeartbeat& hb) override { d.OnBuddyHeartbeat(hb, now); }
    void TurnCompleted() override { d.OnBuddyTurnCompleted(now); }

    void Pump() {
        FaceCommand c;
        while (d.PollCommand(&c)) {
        }
        ApprovalDecision a;
        while (d.PollApproval(&a)) decisions.push_back(a);
        BoardAction b;
        while (d.PollAction(&b)) {
            chimes += b == BoardAction::PromptChime ? 1 : 0;
            toggles += b == BoardAction::ToggleChat ? 1 : 0;
        }
    }
    void Advance(uint32_t ms) {
        for (uint32_t done = 0; done < ms; done += 33) {
            now += 33;
            d.Tick(now);
        }
        Pump();
    }
    void IntoPocket() {
        d.OnImu(ImuEvent::FaceDown, now);
        Advance(2000);  // 'siesta' y la pantalla se apaga (pocket_screen_off_ms)
    }
    int Brightness() const { return d.BrightnessPercent(now); }

    // Un permiso por el relay (el adaptador lo marca para prender la pantalla).
    void RelayAsk(const char* hint = "npm test") {
        adapter.ShowPrompt("r-1", "Bash", hint);
        Pump();
    }
    // Uno de Claude Desktop por BLE (nadie lo marca).
    void BleAsk() {
        BuddyHeartbeat hb;
        hb.total = 1;
        hb.waiting = 1;
        hb.SetPrompt("req_1", "Bash", "npm test");
        d.OnBuddyHeartbeat(hb, now);
        Pump();
    }
    void RingDrag() {
        auto pt = [](float deg, float* x, float* y) {
            *x = 12.0f + 10.5f * std::cos(deg * kPi / 180.0f);
            *y = 12.0f + 10.5f * std::sin(deg * kPi / 180.0f);
        };
        float x, y;
        pt(-90.0f, &x, &y);
        d.OnTouchDown(x, y, now);
        for (int i = 1; i <= 30; i++) {
            now += 30;
            pt(-90.0f + 200.0f * i / 30, &x, &y);
            d.OnTouchMove(x, y, now);
            d.Tick(now);
        }
        now += 10;
        d.OnTouchUp(x, y, now);
        Pump();
    }
    void SwipeDown() {
        d.OnTouchDown(12.0f, 5.0f, now);
        for (int i = 1; i <= 8; i++) {
            now += 30;
            d.OnTouchMove(12.0f, 5.0f + i, now);
        }
        now += 10;
        d.OnTouchUp(12.0f, 13.0f, now);
        Pump();
    }
};

}  // namespace

TEST(pocket_alert_relay_prompt_lights_the_screen_and_chimes) {
    Pocket p;
    p.IntoPocket();
    CHECK(p.d.pocket());
    CHECK_EQ(p.Brightness(), 0);
    p.RelayAsk();
    CHECK_EQ(p.chimes, 1);
    CHECK(p.d.prompt_wake());
    CHECK_EQ(p.Brightness(), 75);  // el brillo del usuario
    CHECK_STR(p.d.base_id(), "esperando");
    CHECK_STR(p.d.BannerText(), "Bash: npm test");
    CHECK(p.d.prompt_visible());  // la guarda de 600 ms cuenta desde acá
    // Boca abajo nadie mira el cartel: el giro (la tela, la pierna) no aprueba
    // ni lo manda a la compu.
    p.Advance(700);
    p.RingDrag();
    CHECK(p.decisions.empty());
    CHECK(p.d.prompt_open());
    CHECK(p.d.pocket());
    // Rechazar sin sacarlo sí: 'denegado' se ve y después vuelve a apagarse.
    p.SwipeDown();
    CHECK_EQ(p.decisions.size(), static_cast<size_t>(1));
    CHECK(p.decisions[0].outcome == ApprovalOutcome::Denied);
    CHECK(p.d.pocket());
    CHECK(p.d.one_shot_active());
    CHECK_STR(p.d.one_shot_id(), "denegado");
    CHECK(p.Brightness() > 0);
    p.Advance(2000);
    CHECK(!p.d.prompt_wake());
    CHECK(p.d.pocket());
    CHECK_EQ(p.Brightness(), 0);
    CHECK_EQ(p.chimes, 1);
}

TEST(pocket_alert_ring_that_began_face_down_never_approves) {
    // Un toque que empezó boca abajo no aprueba aunque en el medio llegue
    // FaceUp: para aprobar, primero sacarlo y después el giro.
    Pocket p;
    p.IntoPocket();
    p.RelayAsk();
    p.Advance(700);
    p.d.OnTouchDown(12.0f, 1.5f, p.now);
    p.d.OnImu(ImuEvent::FaceUp, p.now);
    for (int i = 1; i <= 30; i++) {
        p.now += 30;
        const float deg = -90.0f + 200.0f * i / 30;
        p.d.OnTouchMove(12.0f + 10.5f * std::cos(deg * kPi / 180.0f), 12.0f + 10.5f * std::sin(deg * kPi / 180.0f),
                        p.now);
    }
    p.d.OnTouchUp(12.0f, 22.5f, p.now);
    p.Pump();
    CHECK(p.decisions.empty());
    CHECK(!p.d.pocket());
    p.Advance(700);
    p.RingDrag();
    CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::Approved);
}

TEST(pocket_alert_deny_and_timeout_go_back_to_dark) {
    {
        Pocket p;
        p.IntoPocket();
        p.RelayAsk();
        p.Advance(700);
        p.SwipeDown();
        CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::Denied);
        CHECK_STR(p.d.one_shot_id(), "denegado");
        p.Advance(2000);
        CHECK_EQ(p.Brightness(), 0);
        CHECK(p.d.pocket());
    }
    {
        Pocket p;
        p.IntoPocket();
        p.RelayAsk();
        p.Advance(29000);
        CHECK(p.Brightness() > 0);
        p.Advance(1500);  // 30 s: vuelve a la compu
        CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::NoDecision);
        CHECK(!p.d.prompt_open());
        CHECK_EQ(p.Brightness(), 0);
    }
    {
        // La PC lo resolvió (el adaptador cierra el permiso): también.
        Pocket p;
        p.IntoPocket();
        p.RelayAsk();
        p.Advance(2000);
        p.adapter.ClearPrompt();
        p.Pump();
        p.Advance(100);
        CHECK_EQ(p.Brightness(), 0);
    }
}

TEST(pocket_alert_boot_deny_and_destructive_answer_are_shown) {
    {
        // Con el brillo en 0 (no boca abajo) el giro contesta en_la_compu y se ve.
        Pocket p;
        p.d.SetUserBrightness(0);
        p.Advance(100);
        p.RelayAsk("rm -rf build");  // la PC no lo manda, pero si llega va a la compu
        CHECK(p.d.prompt_destructive());
        p.Advance(700);
        p.RingDrag();
        CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::NeedsPc);
        CHECK_STR(p.d.one_shot_id(), "en_la_compu");
        CHECK(p.Brightness() > 0);
    }
    Pocket p;
    p.IntoPocket();
    p.RelayAsk("rm -rf build");
    p.Advance(700);
    p.RingDrag();
    CHECK(p.decisions.empty());  // boca abajo, el giro no hace nada
    p.d.OnBootDown(p.now);
    p.Advance(1100);
    p.d.OnBootUp(p.now);
    p.Pump();
    CHECK(p.decisions.back().outcome == ApprovalOutcome::Denied);
    CHECK(p.d.pocket());
    p.Advance(2000);
    CHECK_EQ(p.Brightness(), 0);
}

TEST(pocket_alert_only_screen_at_night) {
    Pocket p;
    p.d.SetLocalTime(2026278, 2, 0, 0);
    p.IntoPocket();
    p.RelayAsk();
    CHECK_EQ(p.chimes, 0);
    CHECK(p.d.prompt_wake());
    CHECK_EQ(p.Brightness(), DirectorConfig().night_brightness);
    p.Advance(700);
    CHECK(p.d.prompt_visible());
    // 23 a 8: también a las 23 y a las 7.
    Pocket q;
    q.d.SetLocalTime(2026278, 23, 0, 0);
    q.IntoPocket();
    q.RelayAsk();
    CHECK_EQ(q.chimes, 0);
    Pocket r;
    r.d.SetLocalTime(2026278, 8, 0, 0);
    r.IntoPocket();
    r.RelayAsk();
    CHECK_EQ(r.chimes, 1);
}

TEST(pocket_alert_only_screen_while_listening_or_speaking) {
    const VoiceState busy[] = {VoiceState::Listening, VoiceState::Speaking, VoiceState::Connecting,
                               VoiceState::Notifying};
    for (VoiceState v : busy) {
        Pocket p;
        p.IntoPocket();
        p.d.OnVoiceState(v, p.now);
        p.d.OnImu(ImuEvent::FaceDown, p.now);
        p.Advance(2000);
        p.RelayAsk();
        CHECK_EQ(p.chimes, 0);
        CHECK(p.Brightness() > 0);
    }
}

TEST(pocket_alert_ble_prompts_and_lit_screens_do_not_chime) {
    {
        // Claude Desktop (estás en la compu): como antes, la pantalla sigue apagada.
        Pocket p;
        p.IntoPocket();
        p.BleAsk();
        CHECK(p.d.prompt_open());
        CHECK_EQ(p.chimes, 0);
        CHECK(!p.d.prompt_wake());
        CHECK_EQ(p.Brightness(), 0);
    }
    {
        // Pantalla prendida: el permiso ya se ve, sin pip.
        Pocket p;
        p.RelayAsk();
        CHECK_EQ(p.chimes, 0);
        CHECK(!p.d.prompt_wake());
        CHECK(p.Brightness() > 0);
    }
}

TEST(pocket_alert_short_boot_after_the_answer_does_not_open_a_chat) {
    // Después de 'denegado', con el aviso todavía prendido: un BOOT corto no
    // abre una charla en el bolsillo ni lo saca.
    Pocket p;
    p.IntoPocket();
    p.RelayAsk();
    p.Advance(700);
    p.SwipeDown();
    CHECK(p.d.prompt_wake());
    p.d.OnBootDown(p.now);
    p.now += 150;
    p.d.OnBootUp(p.now);
    p.Pump();
    CHECK_EQ(p.toggles, 0);
    CHECK(p.d.pocket());
    p.Advance(2000);
    CHECK_EQ(p.Brightness(), 0);
    // Pasado el aviso, BOOT vuelve a ser lo de siempre: saca del bolsillo y charla.
    p.d.OnBootDown(p.now);
    p.now += 150;
    p.d.OnBootUp(p.now);
    p.Pump();
    CHECK_EQ(p.toggles, 1);
    CHECK(!p.d.pocket());
}

TEST(pocket_alert_without_local_time_only_the_screen) {
    // Sin hora (la OTA de xiaozhi no contestó) no se sabe si es de noche: sin pip.
    Pocket p;
    p.d.SetLocalTime(-1, 3, 0, 0);
    p.IntoPocket();
    p.RelayAsk();
    CHECK_EQ(p.chimes, 0);
    CHECK(p.d.prompt_wake());
    CHECK(p.Brightness() > 0);
}

TEST(pocket_alert_new_prompt_replaces_the_old_one_and_link_loss) {
    {
        // r-1 y r-2 sin ClearPrompt en el medio: sigue prendida, un solo pip.
        Pocket p;
        p.IntoPocket();
        p.RelayAsk();
        p.Advance(1000);
        p.adapter.ShowPrompt("r-2", "Bash", "ls");
        p.Pump();
        CHECK(p.d.prompt_open());
        CHECK_STR(p.d.open_prompt()->id, "r-2");
        CHECK(p.d.prompt_wake());
        CHECK(p.Brightness() > 0);
        CHECK_EQ(p.chimes, 1);
        p.Advance(DirectorConfig().prompt_chime_cooldown_ms);
        p.adapter.ShowPrompt("r-3", "Bash", "ls");
        p.Pump();
        CHECK_EQ(p.chimes, 2);
    }
    {
        // Se corta el enlace con el aviso prendido: vuelve a apagarse.
        Pocket p;
        p.IntoPocket();
        p.RelayAsk();
        p.Advance(1000);
        p.d.OnBuddyDisconnected(p.now);
        p.Pump();
        p.Advance(100);
        CHECK(!p.d.prompt_open());
        CHECK(!p.d.prompt_wake());
        CHECK_EQ(p.Brightness(), 0);
    }
}

TEST(pocket_alert_covered_banner_does_not_decide) {
    {
        // xiaozhi activándose (sin servidor de voz): el display dibuja su texto
        // en lugar del cartel. El giro no aprueba lo que no se ve.
        Pocket p;
        p.d.OnVoiceState(VoiceState::Activating, p.now);
        p.RelayAsk();
        p.Advance(700);
        CHECK(!p.d.prompt_visible());
        p.RingDrag();
        CHECK(p.decisions.empty());
        p.d.OnVoiceState(VoiceState::Idle, p.now);
        p.Advance(100);
        p.RingDrag();  // la guarda vuelve a contar desde que se ve
        CHECK(p.decisions.empty());
        p.Advance(700);
        p.RingDrag();
        CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::Approved);
    }
    {
        // La clave de emparejamiento BLE tapa el cartel.
        Pocket p;
        p.RelayAsk();
        p.d.SetBannerCovered(true);
        p.Advance(700);
        CHECK(!p.d.prompt_visible());
        p.RingDrag();
        CHECK(p.decisions.empty());
        p.d.SetBannerCovered(false);
        p.Advance(700);
        p.RingDrag();
        CHECK(!p.decisions.empty() && p.decisions[0].outcome == ApprovalOutcome::Approved);
    }
}

TEST(pocket_alert_user_brightness_zero_is_a_dark_screen) {
    Pocket p;
    p.d.SetUserBrightness(0);
    p.Advance(100);
    CHECK_EQ(p.Brightness(), 0);
    p.RelayAsk();
    CHECK_EQ(p.chimes, 1);
    CHECK_EQ(p.Brightness(), DirectorConfig().prompt_wake_brightness);
    p.Advance(700);
    p.RingDrag();
    p.Advance(2000);
    CHECK_EQ(p.Brightness(), 0);
}

TEST(pocket_alert_one_way_notices_do_not_wake_it) {
    Pocket p;
    p.IntoPocket();
    p.adapter.NeedsYou();
    p.Pump();
    p.Advance(500);
    CHECK_EQ(p.chimes, 0);
    CHECK_EQ(p.Brightness(), 0);
    p.adapter.TurnDone();
    p.Pump();
    p.Advance(500);
    CHECK_EQ(p.chimes, 0);
    CHECK_EQ(p.Brightness(), 0);
    // Al sacarlo (boca arriba), "te necesita" está ahí si no pasaron 45 s.
    p.adapter.NeedsYou();
    p.Pump();
    p.d.OnImu(ImuEvent::FaceUp, p.now);
    p.Advance(100);
    CHECK(p.Brightness() > 0);
    CHECK_STR(p.d.BannerText(), "Te esperan en la compu");
}

TEST(pocket_alert_chime_at_most_once_in_a_while) {
    Pocket p;
    p.IntoPocket();
    p.RelayAsk();
    p.adapter.ClearPrompt();
    p.Pump();
    p.Advance(1000);
    p.adapter.ShowPrompt("r-2", "Bash", "ls");
    p.Pump();
    CHECK_EQ(p.chimes, 1);  // otra vez la pantalla, pero sin otro pip
    CHECK(p.d.prompt_wake());
    p.adapter.ClearPrompt();
    p.Pump();
    p.Advance(DirectorConfig().prompt_chime_cooldown_ms);
    p.adapter.ShowPrompt("r-3", "Bash", "ls");
    p.Pump();
    CHECK_EQ(p.chimes, 2);
}

TEST(pocket_alert_taking_it_out_keeps_it_lit) {
    Pocket p;
    p.IntoPocket();
    p.RelayAsk();
    p.d.OnImu(ImuEvent::FaceUp, p.now);  // lo sacaste para mirarlo
    p.Pump();
    CHECK(!p.d.pocket());
    p.Advance(700);
    p.RingDrag();
    p.Advance(2000);
    CHECK(p.Brightness() > 0);  // fuera del bolsillo queda prendida, como siempre
}
