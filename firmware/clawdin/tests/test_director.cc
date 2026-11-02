// Host tests for GestureDirector.
#include <cmath>
#include <cstring>
#include <string>
#include <vector>

#include "gesture_director.h"
#include "mini_test.h"

using namespace clawdin;

namespace {

constexpr float kPi = 3.14159265f;

struct Harness {
    GestureDirector d;
    uint32_t now = 1000;
    std::vector<FaceCommand> cmds;
    std::vector<ApprovalDecision> approvals;
    std::vector<BoardAction> actions;

    explicit Harness(const DirectorConfig& cfg = DirectorConfig(), uint32_t start_ms = 1000) : d(cfg) {
        now = start_ms;
        d.Tick(now);
        Drain();
    }

    bool BaseInterrupt(const char* id) const {
        for (const auto& c : cmds) {
            if (c.type == CommandType::SetBase && std::strcmp(c.id, id) == 0 && c.interrupt) return true;
        }
        return false;
    }

    const FaceCommand* LastPlay(const char* id) const {
        for (auto it = cmds.rbegin(); it != cmds.rend(); ++it) {
            if (it->type == CommandType::PlayOneShot && std::strcmp(it->id, id) == 0) return &*it;
        }
        return nullptr;
    }

    void Drain() {
        FaceCommand c;
        while (d.PollCommand(&c)) cmds.push_back(c);
        ApprovalDecision a;
        while (d.PollApproval(&a)) approvals.push_back(a);
        BoardAction b;
        while (d.PollAction(&b)) actions.push_back(b);
    }

    void Clear() {
        Drain();
        cmds.clear();
        approvals.clear();
        actions.clear();
    }

    void Advance(uint32_t ms, uint32_t step = 33) {
        uint32_t done = 0;
        while (done < ms) {
            uint32_t s = (ms - done) < step ? (ms - done) : step;
            now += s;
            done += s;
            d.Tick(now);
        }
        Drain();
    }

    bool Played(const char* id) const {
        for (const auto& c : cmds) {
            if (c.type == CommandType::PlayOneShot && c.id && std::strcmp(c.id, id) == 0) return true;
        }
        return false;
    }

    bool Tapped() const {
        for (const auto& c : cmds) {
            if (c.type == CommandType::Tap) return true;
        }
        return false;
    }

    const char* LastBase() const {
        for (auto it = cmds.rbegin(); it != cmds.rend(); ++it) {
            if (it->type == CommandType::SetBase) return it->id;
        }
        return "";
    }

    int CountOutcome(ApprovalOutcome o) const {
        int n = 0;
        for (const auto& a : approvals) n += a.outcome == o ? 1 : 0;
        return n;
    }

    void Heartbeat(int running, int waiting, const char* id = nullptr, const char* tool = "Bash",
                   const char* hint = "npm test") {
        BuddyHeartbeat hb;
        hb.total = running + waiting;
        hb.running = running;
        hb.waiting = waiting;
        if (id != nullptr) hb.SetPrompt(id, tool, hint);
        d.OnBuddyHeartbeat(hb, now);
        Drain();
    }

    // Drags along a circle of `radius` cells, starting at `start_deg`
    // (0 = 3 o'clock, 90 = 6 o'clock), sweeping `sweep_deg` (positive =
    // clockwise on screen) in `duration_ms`.
    void RingDrag(float start_deg, float sweep_deg, float radius, uint32_t duration_ms,
                  bool release = true) {
        auto pt = [&](float deg, float* x, float* y) {
            *x = 12.0f + radius * std::cos(deg * kPi / 180.0f);
            *y = 12.0f + radius * std::sin(deg * kPi / 180.0f);
        };
        float x, y;
        pt(start_deg, &x, &y);
        d.OnTouchDown(x, y, now);
        const int steps = 30;
        for (int i = 1; i <= steps; i++) {
            now += duration_ms / steps;
            pt(start_deg + sweep_deg * i / steps, &x, &y);
            d.OnTouchMove(x, y, now);
            d.Tick(now);
        }
        if (release) {
            now += 10;
            d.OnTouchUp(x, y, now);
        }
        Drain();
    }

    void Swipe(float x0, float y0, float x1, float y1, uint32_t duration_ms) {
        d.OnTouchDown(x0, y0, now);
        const int steps = 8;
        for (int i = 1; i <= steps; i++) {
            now += duration_ms / steps;
            d.OnTouchMove(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, now);
        }
        d.OnTouchUp(x1, y1, now);
        Drain();
    }

    void Tap(float x, float y) {
        d.OnTouchDown(x, y, now);
        now += 80;
        d.OnTouchUp(x, y, now);
        Drain();
    }
};

}  // namespace

// ---------------------------------------------------------------------------
// Base states

TEST(director_starts_in_reposo) {
    Harness h;
    CHECK_STR(h.d.base_id(), gid::kReposo);
    CHECK(h.d.base_layer() == Layer::Ambient);
}

TEST(director_voice_states) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Listening, h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kEscuchando);
    h.d.OnChatMessage("user", "hola clawdin", h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kPensando);
    h.d.OnVoiceState(VoiceState::Speaking, h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kHablando);
    h.d.OnVoiceState(VoiceState::Idle, h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kReposo);
}

TEST(director_emotion_hold_office_vs_drama) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Listening, h.now);
    h.d.OnChatMessage("user", "contame algo", h.now);
    h.d.OnEmotion("happy", h.now);  // arrives before TTS starts
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kPensando);
    h.Advance(1000);
    h.d.OnVoiceState(VoiceState::Speaking, h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kContento);
    h.Advance(2000);
    CHECK_STR(h.d.base_id(), gid::kContento);
    h.Advance(700);
    CHECK_STR(h.d.base_id(), gid::kHablando);  // office: 2.5 s hold

    Harness g;
    g.d.SetMode(Mode::Drama, g.now);
    g.d.OnVoiceState(VoiceState::Speaking, g.now);
    g.d.OnEmotion("sad", g.now);
    g.Advance(10000);
    CHECK_STR(g.d.base_id(), gid::kTriste);  // drama: whole turn
}

TEST(director_risa_when_laughing_or_funny) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Speaking, h.now);
    h.Clear();
    h.d.OnEmotion("laughing", h.now);
    h.Drain();
    CHECK(h.Played(gid::kRisa));

    Harness g;  // emotion before speaking: plays when the answer starts
    g.d.OnVoiceState(VoiceState::Listening, g.now);
    g.d.OnChatMessage("user", "sabes por que el cangrejo camina de costado?", g.now);
    g.d.OnEmotion("funny", g.now);
    g.Drain();
    CHECK(!g.Played(gid::kRisa));
    g.Advance(500);
    g.d.OnVoiceState(VoiceState::Speaking, g.now);
    g.Drain();
    CHECK(g.Played(gid::kRisa));
}

TEST(director_surprised_one_shot) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Speaking, h.now);
    h.Clear();
    h.d.OnEmotion("shocked", h.now);
    h.Drain();
    CHECK(h.Played(gid::kSorprendido));
}

TEST(director_no_entendi_on_empty_listen) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Listening, h.now);
    h.Advance(2500);
    h.Clear();
    h.d.OnVoiceState(VoiceState::Idle, h.now);
    h.Drain();
    CHECK(h.Played(gid::kNoEntendi));

    Harness g;  // cancelled with BOOT: no shrug
    g.d.OnVoiceState(VoiceState::Listening, g.now);
    g.Advance(2500);
    g.d.OnBootDown(g.now);
    g.now += 100;
    g.d.OnBootUp(g.now);
    g.Clear();
    g.d.OnVoiceState(VoiceState::Idle, g.now);
    g.Drain();
    CHECK(!g.Played(gid::kNoEntendi));
}

// ---------------------------------------------------------------------------
// Prompt and approval

TEST(director_prompt_shows_esperando_and_banner) {
    Harness h;
    h.Heartbeat(1, 1, "p1", "Bash", "npm test");
    CHECK(h.d.prompt_open());
    CHECK_STR(h.LastBase(), gid::kEsperando);
    CHECK(h.d.base_layer() == Layer::Prompt);
    CHECK_STR(h.d.BannerText(), "Bash: npm test");
}

TEST(director_approve_with_clockwise_ring_drag) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
    CHECK_STR(h.approvals.empty() ? "" : h.approvals[0].prompt_id, "p1");
    CHECK(h.Played(gid::kAprobado));
    CHECK(!h.d.prompt_open());
    // after 'aprobado' it goes back to work
    h.Heartbeat(1, 0);
    h.Advance(2000);
    CHECK_STR(h.d.base_id(), gid::kTrabajando);
}

TEST(director_approval_fires_during_drag_not_on_release) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.RingDrag(0.0f, 185.0f, 10.0f, 600, /*release=*/false);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
    h.d.OnTouchUp(12.0f, 22.0f, h.now);
    h.Drain();
    CHECK_EQ(static_cast<int>(h.approvals.size()), 1);
}

TEST(director_ring_drag_counterclockwise_or_short_does_nothing) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.RingDrag(90.0f, -270.0f, 10.5f, 900);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    h.RingDrag(90.0f, 170.0f, 10.5f, 900);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK(h.d.prompt_open());
}

TEST(director_ring_drag_must_stay_outside_radius_9) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.RingDrag(0.0f, 300.0f, 8.5f, 900);  // inner circle
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);

    // 120 deg on the ring, dip inside, then 120 more: accumulation restarts.
    auto at = [](float deg, float r, float* x, float* y) {
        *x = 12.0f + r * std::cos(deg * kPi / 180.0f);
        *y = 12.0f + r * std::sin(deg * kPi / 180.0f);
    };
    float x, y;
    at(0, 10.5f, &x, &y);
    h.d.OnTouchDown(x, y, h.now);
    for (int deg = 10; deg <= 120; deg += 10) {
        h.now += 20;
        at(static_cast<float>(deg), 10.5f, &x, &y);
        h.d.OnTouchMove(x, y, h.now);
    }
    h.now += 20;
    at(125, 7.0f, &x, &y);
    h.d.OnTouchMove(x, y, h.now);  // left the ring
    for (int deg = 130; deg <= 250; deg += 10) {
        h.now += 20;
        at(static_cast<float>(deg), 10.5f, &x, &y);
        h.d.OnTouchMove(x, y, h.now);
    }
    h.Drain();
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    for (int deg = 260; deg <= 320; deg += 10) {  // 190 deg since re-entry
        h.now += 20;
        at(static_cast<float>(deg), 10.5f, &x, &y);
        h.d.OnTouchMove(x, y, h.now);
    }
    h.Drain();
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
}

TEST(director_ignores_touch_that_began_before_guard) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(300);  // only 300 ms after arrival
    h.Clear();
    h.RingDrag(0.0f, 360.0f, 10.5f, 900);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);

    // A finger already resting on the screen when the prompt arrives.
    Harness g;
    g.d.OnTouchDown(22.0f, 12.0f, g.now);
    g.Heartbeat(1, 1, "p2");
    g.Advance(1000);
    for (int deg = 0; deg <= 270; deg += 10) {
        g.now += 20;
        g.d.OnTouchMove(12.0f + 10.5f * std::cos(deg * kPi / 180.0f),
                        12.0f + 10.5f * std::sin(deg * kPi / 180.0f), g.now);
    }
    g.Drain();
    CHECK_EQ(static_cast<int>(g.approvals.size()), 0);

    // Exactly at the guard boundary it counts.
    Harness k;
    k.Heartbeat(1, 1, "p3");
    k.Advance(600);
    k.RingDrag(-90.0f, 190.0f, 10.5f, 600);
    CHECK_EQ(k.CountOutcome(ApprovalOutcome::Approved), 1);
}

TEST(director_deny_with_swipe_down) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.Swipe(12.0f, 6.0f, 12.5f, 14.0f, 300);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 1);
    CHECK(h.Played(gid::kDenegado));
    CHECK(!h.d.prompt_open());

    Harness g;  // too slow, sideways or upwards: nothing
    g.Heartbeat(1, 1, "p1");
    g.Advance(700);
    g.Swipe(12.0f, 6.0f, 12.0f, 14.0f, 1500);
    g.Swipe(6.0f, 12.0f, 16.0f, 14.0f, 300);
    g.Swipe(12.0f, 16.0f, 12.0f, 6.0f, 300);
    CHECK_EQ(static_cast<int>(g.approvals.size()), 0);
}

TEST(director_swipe_before_guard_is_ignored) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(200);
    h.Swipe(12.0f, 6.0f, 12.0f, 14.0f, 300);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
}

TEST(director_deny_with_boot_long_press) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.Clear();
    h.d.OnBootDown(h.now);
    h.Advance(900);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    h.Advance(150);  // held >= 1 s: fires while still held
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 1);
    h.d.OnBootUp(h.now);
    h.Drain();
    CHECK_EQ(static_cast<int>(h.approvals.size()), 1);
    CHECK_EQ(static_cast<int>(h.actions.size()), 0);  // no chat toggle
}

TEST(director_boot_short_press_toggles_chat_but_not_over_prompt) {
    Harness h;
    h.d.OnBootDown(h.now);
    h.now += 120;
    h.d.OnBootUp(h.now);
    h.Drain();
    CHECK_EQ(static_cast<int>(h.actions.size()), 1);

    Harness g;
    g.Heartbeat(1, 1, "p1");
    g.Advance(700);
    g.d.OnBootDown(g.now);
    g.now += 120;
    g.d.OnBootUp(g.now);
    g.Drain();
    CHECK_EQ(static_cast<int>(g.actions.size()), 0);
    CHECK_EQ(static_cast<int>(g.approvals.size()), 0);
    CHECK(g.d.prompt_open());
}

TEST(director_boot_pressed_before_prompt_does_not_deny) {
    Harness h;
    h.d.OnBootDown(h.now);
    h.now += 100;
    h.Heartbeat(1, 1, "p1");
    h.Advance(1500);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK(h.d.prompt_open());
}

TEST(director_prompt_timeout_gives_no_decision) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(29900, 100);
    CHECK(h.d.prompt_open());
    h.Advance(200, 100);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::NoDecision), 1);
    CHECK(!h.d.prompt_open());
    // The PC keeps reporting the same prompt: the device does not reopen it.
    h.Heartbeat(1, 1, "p1");
    CHECK(!h.d.prompt_open());
    CHECK_STR(h.d.base_id(), gid::kEsperando);  // waiting, approve on the PC
    CHECK(h.d.base_layer() == Layer::Code);
    // A new prompt opens normally.
    h.Heartbeat(1, 1, "p2");
    CHECK(h.d.prompt_open());
}

TEST(director_destructive_prompt_needs_pc) {
    Harness h;
    h.Heartbeat(1, 1, "p1", "Bash", "rm -rf build && npm run build");
    CHECK(h.d.prompt_destructive());
    CHECK(std::strncmp(h.d.BannerText(), "En la compu", 11) == 0);
    h.Advance(700);
    h.Clear();
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 0);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::NeedsPc), 1);
    CHECK(h.Played(gid::kEnLaCompu));
    CHECK(h.d.prompt_open());
    // Denying from the device is still allowed.
    h.Advance(2000);
    h.Swipe(12.0f, 6.0f, 12.0f, 14.0f, 300);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 1);
}

TEST(director_destructive_patterns_case_insensitive_in_prompt) {
    const char* hints[] = {"RM -RF /tmp/x", "git push --force origin main", "git push -f",
                           "git reset --hard HEAD~3", "Remove-Item -Recurse C:\\temp",
                           "rd /s /q build", "del /f secrets.txt", "format D: /q",
                           "mkfs.ext4 /dev/sdb1", "dd if=/dev/zero of=/dev/sda", ":(){ :|:& };:",
                           "cat x > /dev/sda"};
    for (const char* hint : hints) {
        Harness h;
        h.Heartbeat(1, 1, "p", "Bash", hint);
        CHECK(h.d.prompt_destructive());
        if (!h.d.prompt_destructive()) std::printf("    (hint: %s)\n", hint);
    }
}

TEST(director_prompt_resolved_on_pc_closes_silently) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Heartbeat(1, 0);
    CHECK(!h.d.prompt_open());
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK_STR(h.d.base_id(), gid::kTrabajando);
}

TEST(director_prompt_hidden_by_system_state_cannot_be_decided) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.d.OnVoiceState(VoiceState::WifiConfiguring, h.now);
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK(h.d.base_layer() == Layer::System);
}

// ---------------------------------------------------------------------------
// Claude Code activity and celebrations

TEST(director_trabajando_and_tarea_lista) {
    Harness h;
    h.Heartbeat(2, 0);
    CHECK_STR(h.d.base_id(), gid::kTrabajando);
    h.Clear();
    h.d.OnBuddyTurnCompleted(h.now);
    h.Drain();
    CHECK(h.Played(gid::kTareaLista));
    // office cooldown: a second completion right away is skipped
    h.Advance(3000);
    h.Clear();
    h.d.OnBuddyTurnCompleted(h.now);
    h.Drain();
    CHECK(!h.Played(gid::kTareaLista));
}

TEST(director_no_celebration_while_prompt_pending) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Clear();
    h.d.OnBuddyTurnCompleted(h.now);
    h.d.OnBuddyTokens(60000, h.now);
    h.Drain();
    CHECK(!h.Played(gid::kTareaLista));
    CHECK(!h.Played(gid::kSubirNivel));
    // The level-up waits for the prompt to be resolved.
    h.Heartbeat(1, 0);
    h.Advance(100);
    CHECK(h.Played(gid::kSubirNivel));
}

TEST(director_level_thresholds_and_daily_cap) {
    Harness h;
    h.d.SetLocalTime(100, 10, 0, 0);
    h.d.OnBuddyTokens(49999, h.now);
    h.Advance(100);
    CHECK(!h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.level(), 0);
    h.d.OnBuddyTokens(50000, h.now);  // level 1 = 50000 * 1
    h.Advance(4000);
    CHECK(h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.level(), 1);
    h.Clear();
    h.d.OnBuddyTokens(100000, h.now);  // level 2 = 50000 * 2
    h.Advance(4000);
    CHECK(h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.progress().celebrations_today, 2);
    h.Clear();
    h.d.OnBuddyTokens(150000, h.now);  // third of the day: compact
    h.Advance(4000);
    CHECK(!h.Played(gid::kSubirNivel));
    CHECK(h.Played(gid::kSubirNivelCompacto));
    // Next day: full celebrations again.
    h.d.SetLocalTime(101, 10, 0, 0);
    h.Clear();
    h.d.OnBuddyTokens(200000, h.now);
    h.Advance(4000);
    CHECK(h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.progress().celebrations_today, 1);
}

TEST(director_level_up_skipped_at_night) {
    Harness h;
    h.d.SetLocalTime(100, 23, 30, 0);
    CHECK(h.d.IsNight());
    h.d.OnBuddyTokens(120000, h.now);
    h.Advance(4000);
    CHECK(!h.Played(gid::kSubirNivel));
    CHECK(!h.Played(gid::kSubirNivelCompacto));
    CHECK_EQ(h.d.level(), 2);
    h.d.OnBuddyTurnCompleted(h.now);
    h.Drain();
    CHECK(!h.Played(gid::kTareaLista));
}

TEST(director_token_counter_reset_is_handled) {
    Harness h;
    h.d.OnBuddyTokens(30000, h.now);
    h.d.OnBuddyTokens(40000, h.now);
    CHECK(h.d.progress().lifetime_output_tokens == 40000ull);
    h.d.OnBuddyTokens(5000, h.now);  // the PC restarted its counter
    CHECK(h.d.progress().lifetime_output_tokens == 45000ull);
    CHECK(h.d.progress_dirty());
}

TEST(director_restore_progress_does_not_celebrate_old_levels) {
    Harness h;
    DirectorProgress p;
    p.lifetime_output_tokens = 500000;
    p.last_reported_total = 500000;
    p.has_last_reported = true;
    p.born = true;
    h.d.RestoreProgress(p);
    h.d.OnBuddyTokens(500100, h.now);
    h.Advance(100);
    CHECK(!h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.level(), 10);
}

TEST(director_command_failed_gesture) {
    Harness h;
    h.Heartbeat(1, 0);
    h.Clear();
    h.d.OnCommandFailed(h.now);
    h.Drain();
    CHECK(h.Played(gid::kFallo));
    bool has_fallback = false;
    for (const auto& c : h.cmds) {
        if (c.type == CommandType::PlayOneShot && std::strcmp(c.id, gid::kFallo) == 0) {
            has_fallback = c.fallback != nullptr && std::strcmp(c.fallback, gid::kUps) == 0;
        }
    }
    CHECK(has_fallback);
}

TEST(director_heartbeat_goes_stale) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(46000, 500);
    CHECK(!h.d.prompt_open());
    CHECK_STR(h.d.base_id(), gid::kReposo);
}

// ---------------------------------------------------------------------------
// Priorities and one-shots

TEST(director_tap_ignored_while_working_double_tap_shows_mirada) {
    Harness h;
    h.Heartbeat(1, 0);
    h.Clear();
    h.Tap(12.0f, 15.0f);
    CHECK(!h.Tapped());
    h.now += 100;
    h.Tap(12.0f, 15.0f);
    CHECK(h.Played(gid::kMirada));
}

TEST(director_tap_plays_toque_when_idle) {
    Harness h;
    h.Tap(12.0f, 16.0f);
    CHECK(h.Tapped());
}

TEST(director_prompt_interrupts_celebration) {
    Harness h;
    h.d.OnBuddyTokens(50000, h.now);
    h.Drain();
    CHECK(h.Played(gid::kSubirNivel));
    h.Clear();
    h.now += 300;
    h.Heartbeat(1, 1, "p1");
    CHECK_STR(h.LastBase(), gid::kEsperando);  // emitted right away
    bool interrupt = false;
    for (const auto& c : h.cmds) {
        if (c.type == CommandType::SetBase && std::strcmp(c.id, gid::kEsperando) == 0) interrupt = c.interrupt;
    }
    CHECK(interrupt);  // the display cuts the running celebration
}

TEST(director_base_change_during_one_shot_is_sent_without_interrupt) {
    Harness h;
    h.Tap(12.0f, 16.0f);
    h.Clear();
    h.d.OnVoiceState(VoiceState::Listening, h.now);
    h.Drain();
    CHECK_STR(h.LastBase(), gid::kEscuchando);  // the engine shows it after 'toque'
    CHECK(!h.cmds.empty() && !h.cmds.back().interrupt);
    CHECK(h.d.one_shot_active());
}

TEST(director_face_feedback_ends_one_shot) {
    Harness h;
    h.d.OnFaceStatus(false, h.now);  // the display reports status every frame
    h.d.OnBuddyTokens(50000, h.now);  // 'subir_nivel', code layer
    h.d.OnFaceStatus(true, h.now);
    h.Drain();
    CHECK(h.Played(gid::kSubirNivel));
    h.Advance(5000);  // no estimate when feedback exists: still playing
    CHECK(h.d.one_shot_active());
    h.Clear();
    h.d.OnImu(ImuEvent::Shake, h.now);  // lower layer: rejected
    h.Drain();
    CHECK(!h.Played(gid::kMareado));
    h.d.OnFaceStatus(false, h.now);
    CHECK(!h.d.one_shot_active());
    h.d.OnImu(ImuEvent::Shake, h.now);
    h.Drain();
    CHECK(h.Played(gid::kMareado));
}

TEST(director_lower_layer_one_shot_rejected_during_higher_one_shot) {
    Harness h;
    h.d.OnBuddyTokens(50000, h.now);  // subir_nivel (code layer)
    h.Clear();
    h.now += 100;
    h.d.OnImu(ImuEvent::Shake, h.now);  // mareado (one-shot layer)
    h.Drain();
    CHECK(!h.Played(gid::kMareado));
}

TEST(director_stroke_shows_mimos) {
    Harness h;
    h.d.OnTouchDown(10.0f, 14.0f, h.now);
    for (int i = 0; i < 50; i++) {
        h.now += 33;
        h.d.OnTouchMove(10.0f + 3.0f * std::sin(i * 0.3f), 14.0f, h.now);
        h.d.Tick(h.now);
    }
    h.Drain();
    CHECK_STR(h.d.base_id(), gid::kMimos);
    h.d.OnTouchUp(10.0f, 14.0f, h.now);
    h.Advance(400);
    CHECK_STR(h.d.base_id(), gid::kMimos);  // lingers a bit
    h.Advance(600);
    CHECK_STR(h.d.base_id(), gid::kReposo);
    CHECK(!h.Tapped());
}

// ---------------------------------------------------------------------------
// Dock, battery, IMU, pocket

TEST(director_vbus_debounce) {
    Harness h;
    h.d.OnVbus(false, h.now);
    h.Advance(1200);  // initial state: silent
    CHECK(!h.Played(gid::kUpa));
    h.d.OnVbus(true, h.now);
    h.Advance(300);
    h.d.OnVbus(false, h.now);  // glitch
    h.Advance(300);
    h.d.OnVbus(true, h.now);
    h.Advance(400);
    CHECK(!h.Played(gid::kEnCasa));
    h.Advance(200);
    CHECK(h.Played(gid::kEnCasa));
    CHECK(h.d.docked());
    h.Clear();
    h.Advance(5000);
    h.d.OnVbus(false, h.now);
    h.Advance(900);
    CHECK(!h.Played(gid::kUpa));
    h.Advance(200);
    CHECK(h.Played(gid::kUpa));
    CHECK(!h.d.docked());
}

TEST(director_low_battery_hambre) {
    Harness h;
    h.d.OnVbus(false, h.now);
    h.Advance(1200);
    h.d.OnBattery(12, false, h.now);
    h.Drain();
    CHECK_STR(h.d.base_id(), gid::kHambre);
    h.d.OnBattery(12, true, h.now);
    h.Drain();
    CHECK_STR(h.d.base_id(), gid::kReposo);
}

TEST(director_shake_and_cooldown) {
    Harness h;
    h.d.OnImu(ImuEvent::Shake, h.now);
    h.Drain();
    CHECK(h.Played(gid::kMareado));
    h.Advance(4000);
    h.Clear();
    h.d.OnImu(ImuEvent::Shake, h.now);
    h.Drain();
    CHECK(!h.Played(gid::kMareado));
    h.Advance(5000);
    h.d.OnImu(ImuEvent::Shake, h.now);
    h.Drain();
    CHECK(h.Played(gid::kMareado));
}

TEST(director_pocket_mode) {
    Harness h;
    CHECK_EQ(h.d.BrightnessPercent(h.now), 75);
    h.d.OnImu(ImuEvent::FaceDown, h.now);
    h.Drain();
    CHECK(h.Played(gid::kSiesta));
    CHECK(h.d.pocket());
    h.Advance(1000);
    CHECK(h.d.BrightnessPercent(h.now) > 0);
    h.Advance(400);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 0);
    // Notifications stay alive: a prompt is tracked while in the pocket.
    h.Heartbeat(1, 1, "p1");
    CHECK(h.d.prompt_open());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 0);
    h.Clear();
    h.d.OnImu(ImuEvent::FaceUp, h.now);
    h.Drain();
    CHECK(!h.d.pocket());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 75);
    CHECK_STR(h.d.base_id(), gid::kEsperando);
}

TEST(director_pickup_plays_upa_when_not_docked) {
    Harness h;
    h.d.OnImu(ImuEvent::Pickup, h.now);
    h.Drain();
    CHECK(h.Played(gid::kUpa));
}

// ---------------------------------------------------------------------------
// Ambient, night, brightness

TEST(director_sleep_after_inactivity) {
    Harness h;
    h.d.OnVbus(false, h.now);
    h.d.SetLocalTime(100, 15, 0, 0);
    h.Advance(4 * 60000, 1000);
    CHECK_STR(h.d.base_id(), gid::kReposo);
    h.Advance(61000, 1000);
    CHECK_STR(h.d.base_id(), gid::kDurmiendo);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 20);
    h.Tap(12.0f, 15.0f);  // wakes up
    CHECK_STR(h.d.base_id(), gid::kReposo);
}

TEST(director_dock_shows_clock_then_sleeps_at_night) {
    Harness h;
    h.d.SetLocalTime(100, 15, 0, 0);
    h.d.OnVbus(true, h.now);
    h.Advance(1000);
    h.Advance(61000, 1000);
    CHECK_STR(h.d.base_id(), gid::kReloj);
    h.Advance(10 * 60000, 5000);
    CHECK_STR(h.d.base_id(), gid::kReloj);  // daytime dock: no sleep
    h.d.SetLocalTime(100, 23, 10, 0);
    h.Advance(1000);
    CHECK_STR(h.d.base_id(), gid::kDurmiendo);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 10);
}

TEST(director_night_brightness_and_sounds) {
    Harness h;
    h.d.SetUserBrightness(80);
    h.d.SetLocalTime(100, 7, 59, 0);
    CHECK(h.d.IsNight());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 10);
    h.d.SetLocalTime(100, 8, 0, 0);
    CHECK(!h.d.IsNight());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 80);
    CHECK(!h.d.SoundsAllowed());  // office mode by default
    h.d.SetMode(Mode::Drama, h.now);
    CHECK(h.d.SoundsAllowed());
    h.d.SetLocalTime(100, 23, 0, 0);
    CHECK(!h.d.SoundsAllowed());
}

TEST(director_night_hours_from_the_studio) {
    Harness h;
    h.d.SetUserBrightness(80);
    h.d.SetNightHours(22, 7);
    CHECK_EQ(h.d.night_start_hour(), 22);
    CHECK_EQ(h.d.night_end_hour(), 7);
    h.d.SetLocalTime(100, 22, 0, 0);
    CHECK(h.d.IsNight());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 10);
    h.d.SetLocalTime(100, 7, 0, 0);
    CHECK(!h.d.IsNight());
    // Same start and end: no night at all.
    h.d.SetNightHours(0, 0);
    h.d.SetLocalTime(100, 3, 0, 0);
    CHECK(!h.d.IsNight());
    CHECK_EQ(h.d.BrightnessPercent(h.now), 80);
    // Daytime range and out-of-range hours (clamped to 0-23).
    h.d.SetNightHours(13, 15);
    h.d.SetLocalTime(100, 14, 0, 0);
    CHECK(h.d.IsNight());
    h.d.SetNightHours(-5, 99);
    CHECK_EQ(h.d.night_start_hour(), 0);
    CHECK_EQ(h.d.night_end_hour(), 23);
}

TEST(director_pomodoro) {
    Harness h;
    h.d.StartPomodoro(h.now);
    h.Drain();
    CHECK_STR(h.d.base_id(), gid::kFoco);
    h.Advance(25 * 60000 - 2000, 1000);
    CHECK(h.d.pomodoro_active());
    h.Clear();
    h.Advance(3000, 500);
    CHECK(!h.d.pomodoro_active());
    CHECK(h.Played(gid::kTareaLista));
    h.Advance(3000);
    CHECK_STR(h.d.base_id(), gid::kReposo);
}

TEST(director_system_states_and_alert_emotions) {
    Harness h;
    h.d.OnVoiceState(VoiceState::Upgrading, h.now);
    h.Drain();
    CHECK_STR(h.d.base_id(), gid::kActualizando);
    CHECK(h.d.base_layer() == Layer::System);

    Harness g;
    g.d.OnEmotion("cloud_download", g.now);
    g.Drain();
    CHECK_STR(g.d.base_id(), gid::kActualizando);
    g.d.OnEmotion("neutral", g.now);
    g.Drain();
    CHECK_STR(g.d.base_id(), gid::kReposo);
    g.d.OnEmotion("cloud_off", g.now);
    g.Drain();
    CHECK(g.Played(gid::kSinSenal));
}

TEST(director_volume_gesture) {
    Harness h;
    h.d.OnVolumeChanged(h.now);
    h.Drain();
    CHECK(h.Played(gid::kVolumen));
}

TEST(director_nacimiento_only_on_first_boot) {
    Harness h;
    h.d.OnBoot(h.now);
    h.Drain();
    CHECK(h.Played(gid::kNacimiento));
    CHECK(h.d.progress().born);

    Harness g;
    DirectorProgress p;
    p.born = true;
    g.d.RestoreProgress(p);
    g.d.OnBoot(g.now);
    g.Drain();
    CHECK(!g.Played(gid::kNacimiento));
}

TEST(director_clock_wraparound) {
    Harness h(DirectorConfig(), 0xFFFFFF00u);  // about 256 ms before the 32-bit clock wraps
    h.Heartbeat(1, 1, "pw");
    h.Advance(700);  // crosses zero
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);

    Harness g(DirectorConfig(), 0xFFFFF000u);
    g.Heartbeat(1, 1, "pw2");
    g.Advance(31000, 250);
    CHECK_EQ(g.CountOutcome(ApprovalOutcome::NoDecision), 1);
}


// ---------------------------------------------------------------------------
// Times stamped by other tasks (BLE, BOOT timer, MCP) can be a little newer
// than the render loop's `now`: they must never look like ~49 days elapsed.

TEST(director_stale_render_time_does_not_fire_timeouts) {
    Harness h;
    const uint32_t t = h.now;
    BuddyHeartbeat hb;
    hb.total = 1;
    hb.running = 1;
    hb.waiting = 1;
    hb.SetPrompt("p1", "Bash", "npm test");
    h.d.OnBuddyHeartbeat(hb, t + 35);  // BLE task, inside the lock
    h.d.Tick(t + 33);                  // render loop, `now` read before the I2C polls
    h.Drain();
    CHECK(h.d.prompt_open());
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK_EQ(h.d.BrightnessPercent(t + 33), 75);  // not 'durmiendo' (20 %)
    CHECK_STR(h.d.base_id(), gid::kEsperando);

    // A short BOOT tap over a prompt is not a 1 s hold.
    h.now = t + 1000;
    h.d.Tick(h.now);
    h.d.OnBootDown(h.now + 2);  // esp_timer task
    h.d.Tick(h.now);
    h.Drain();
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 0);
    h.d.OnBootUp(h.now + 90);
    h.Drain();
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK(h.d.prompt_open());

    // A pomodoro started by voice (MCP task) does not end at once.
    Harness g;
    const uint32_t u = g.now;
    g.d.StartPomodoro(u + 34);
    g.d.Tick(u + 33);
    g.Drain();
    CHECK(g.d.pomodoro_active());
    CHECK(!g.Played(gid::kTareaLista));
    CHECK(g.d.PomodoroRemainingMs(u + 33) > 25u * 60000u - 100u);
}

TEST(director_boot_long_press_still_denies_with_mixed_times) {
    Harness h;
    h.Heartbeat(1, 1, "p1");
    h.Advance(700);
    h.d.OnBootDown(h.now + 3);
    h.Advance(1100);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 1);
}

// ---------------------------------------------------------------------------
// Destructive commands: fail closed

TEST(director_long_command_cannot_be_approved_from_the_device) {
    std::string cmd = "cd /proyecto && echo ";
    while (cmd.size() < 600) cmd += "aaaaaaaaaa";
    cmd += " ; rm -rf ~";
    Harness h;
    h.Heartbeat(1, 1, "p1", "Bash", cmd.c_str());
    CHECK(h.d.prompt_destructive());
    CHECK(std::strncmp(h.d.BannerText(), "En la compu", 11) == 0);
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 0);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::NeedsPc), 1);

    // Truncated but harmless-looking: the device cannot see the end, so no.
    std::string harmless = "npm run build -- ";
    while (harmless.size() < 600) harmless += "--flag ";
    Harness g;
    g.Heartbeat(1, 1, "p2", "Bash", harmless.c_str());
    CHECK(g.d.prompt_destructive());

    // A 300-character command arrives whole (not truncated), but the banner
    // shows one line: what is not seen whole goes to the PC (prompt_banner.h).
    std::string fits = "cd /proyecto && npm test -- ";
    while (fits.size() < 300) fits += "--watch=false ";
    Harness k;
    k.Heartbeat(1, 1, "p3", "Bash", fits.c_str());
    CHECK(k.d.open_prompt() != nullptr && !k.d.open_prompt()->hint_truncated);
    CHECK(k.d.prompt_destructive());
    // 300 characters ending in rm -rf: destructive.
    std::string tail = fits + " && rm -rf build";
    Harness m;
    m.Heartbeat(1, 1, "p4", "Bash", tail.c_str());
    CHECK(m.d.prompt_destructive());
}

TEST(director_destructive_check_covers_tool_and_pc_flag) {
    Harness h;  // command split between the fields
    h.Heartbeat(1, 1, "p1", "rm", "-rf /tmp/x");
    CHECK(h.d.prompt_destructive());

    Harness g;  // the command in the tool field
    g.Heartbeat(1, 1, "p2", "git push --force", "");
    CHECK(g.d.prompt_destructive());

    Harness k;  // the PC's verdict on the full command
    BuddyHeartbeat hb;
    hb.total = hb.waiting = 1;
    hb.SetPrompt("p3", "Bash", "./deploy.sh", /*pc_destructive=*/true);
    k.d.OnBuddyHeartbeat(hb, k.now);
    CHECK(k.d.prompt_destructive());

    // A long MCP tool name (64 characters) is not truncated, but it does not
    // fit the banner: to the PC. A short one with a short hint is approvable.
    const char* mcp = "mcp__github_enterprise_server__create_or_update_pull_request_v2";
    Harness m;
    m.Heartbeat(1, 1, "p4", mcp, "{\"title\": \"fix\"}");
    CHECK(m.d.prompt_destructive());
    CHECK(m.d.open_prompt() != nullptr && std::strcmp(m.d.open_prompt()->tool, mcp) == 0);
    CHECK(!m.d.open_prompt()->tool_truncated);
    Harness m2;
    m2.Heartbeat(1, 1, "p6", "mcp__gh__issue", "{\"title\": \"fix\"}");
    CHECK(!m2.d.prompt_destructive());

    // Same prompt id, the PC flags it later: it stays destructive.
    Harness n;
    n.Heartbeat(1, 1, "p5", "Bash", "./deploy.sh");
    CHECK(!n.d.prompt_destructive());
    BuddyHeartbeat later;
    later.total = later.waiting = 1;
    later.SetPrompt("p5", "Bash", "./deploy.sh", true);
    n.d.OnBuddyHeartbeat(later, n.now);
    CHECK(n.d.prompt_destructive());
    n.Heartbeat(1, 1, "p5", "Bash", "./deploy.sh");
    CHECK(n.d.prompt_destructive());
}

// ---------------------------------------------------------------------------
// The 600 ms guard counts from the moment the prompt is visible

TEST(director_new_prompt_cuts_previous_aprobado) {
    Harness h;
    h.d.OnFaceStatus(false, h.now);  // the display reports the engine every frame
    h.Heartbeat(1, 1, "a");
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
    h.d.OnFaceStatus(true, h.now);  // 'aprobado' playing on the engine
    CHECK(h.d.one_shot_active());
    h.Clear();
    h.now += 200;
    h.Heartbeat(1, 1, "b");  // burst: the next prompt arrives while the checkmark plays
    CHECK(h.d.prompt_open());
    CHECK(h.BaseInterrupt(gid::kEsperando));  // the display cuts 'aprobado'
    CHECK(!h.d.one_shot_active());
    CHECK(h.d.prompt_visible());
    // A second drag right away (meant for "a") does nothing...
    h.RingDrag(-90.0f, 200.0f, 10.5f, 400);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    // ...one that starts 600 ms after "b" is on screen approves "b".
    h.Advance(300);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
    CHECK_STR(h.approvals.empty() ? "" : h.approvals[0].prompt_id, "b");
}

TEST(director_prompt_covered_by_a_one_shot_is_not_visible) {
    Harness h;
    h.d.OnFaceStatus(false, h.now);
    h.Heartbeat(1, 1, "a", "Bash", "rm -rf build");  // destructive
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);  // -> en_la_compu (this prompt's own)
    h.d.OnFaceStatus(true, h.now);
    CHECK(h.Played(gid::kEnLaCompu));
    CHECK(h.d.prompt_visible());  // en_la_compu belongs to this prompt
    h.Clear();
    h.Advance(100);
    h.Swipe(12.0f, 6.0f, 12.0f, 14.0f, 300);  // deny still works during it
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Denied), 1);
}

TEST(director_touch_that_began_on_a_black_screen_does_not_decide) {
    // Prompt arrives in the pocket (screen off): the touch that wakes the
    // screen keeps going around the ring, but it began on a black screen.
    Harness h;
    h.d.OnImu(ImuEvent::FaceDown, h.now);
    h.Advance(2000);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 0);
    h.Heartbeat(1, 1, "p1");
    CHECK(h.d.prompt_open());
    CHECK(!h.d.prompt_visible());
    h.Advance(1500);
    h.RingDrag(-90.0f, 300.0f, 10.5f, 1500);
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK(!h.d.pocket());
    CHECK(h.d.prompt_visible());
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);  // a new touch, on a lit screen
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);

    // User brightness 0: never visible, never decided from the device.
    Harness g;
    g.d.SetUserBrightness(0);
    g.Heartbeat(1, 1, "p2");
    g.Advance(1000);
    CHECK(!g.d.prompt_visible());
    g.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    g.Swipe(12.0f, 6.0f, 12.0f, 14.0f, 300);
    CHECK_EQ(static_cast<int>(g.approvals.size()), 0);
}

TEST(director_hint_change_restarts_the_guard) {
    Harness h;
    h.Heartbeat(1, 1, "p1", "Bash", "npm test");
    h.Advance(700);
    // The drag starts on "npm test"...
    auto at = [](float deg, float* x, float* y) {
        *x = 12.0f + 10.5f * std::cos(deg * kPi / 180.0f);
        *y = 12.0f + 10.5f * std::sin(deg * kPi / 180.0f);
    };
    float x, y;
    at(-90.0f, &x, &y);
    h.d.OnTouchDown(x, y, h.now);
    for (int deg = -80; deg <= 0; deg += 10) {
        h.now += 30;
        at(static_cast<float>(deg), &x, &y);
        h.d.OnTouchMove(x, y, h.now);
    }
    // ...the PC updates the same prompt with another command mid-drag.
    h.Heartbeat(1, 1, "p1", "Bash", "npm publish");
    for (int deg = 10; deg <= 200; deg += 10) {
        h.now += 30;
        at(static_cast<float>(deg), &x, &y);
        h.d.OnTouchMove(x, y, h.now);
    }
    h.now += 10;
    h.d.OnTouchUp(x, y, h.now);
    h.Drain();
    CHECK_EQ(static_cast<int>(h.approvals.size()), 0);
    CHECK_STR(h.d.BannerText(), "Bash: npm publish");
    h.Advance(700);
    h.RingDrag(-90.0f, 200.0f, 10.5f, 900);
    CHECK_EQ(h.CountOutcome(ApprovalOutcome::Approved), 1);
}

// ---------------------------------------------------------------------------
// Celebrations and notices

TEST(director_compact_level_up_has_a_fallback) {
    Harness h;
    h.d.SetLocalTime(100, 10, 0, 0);
    for (uint64_t lvl = 1; lvl <= 3; lvl++) {
        h.d.OnBuddyTokens(50000 * lvl, h.now);
        h.Advance(4000);
    }
    const FaceCommand* c = h.LastPlay(gid::kSubirNivelCompacto);
    CHECK(c != nullptr);
    CHECK(c != nullptr && c->fallback != nullptr && std::strcmp(c->fallback, gid::kTeVi) == 0);
}

TEST(director_night_level_up_waits_for_the_morning) {
    Harness h;
    h.d.SetLocalTime(100, 23, 30, 0);
    h.d.OnBuddyTokens(60000, h.now);
    h.Advance(4000);
    CHECK(!h.Played(gid::kSubirNivel));
    h.d.SetLocalTime(101, 8, 0, 0);
    h.Advance(100);
    CHECK(h.Played(gid::kSubirNivel));
    CHECK_EQ(h.d.progress().celebrations_today, 1);
}

TEST(director_pomodoro_end_shows_at_night_and_after_a_prompt) {
    Harness h;
    h.d.SetLocalTime(100, 23, 30, 0);
    h.d.StartPomodoro(h.now, 60000);
    h.Advance(61000, 500);
    CHECK(!h.d.pomodoro_active());
    CHECK(h.Played(gid::kTareaLista));  // a notice, not a celebration

    Harness g;
    g.d.StartPomodoro(g.now, 60000);
    g.Advance(59000, 500);
    g.Heartbeat(1, 1, "p1");
    g.Clear();
    g.Advance(3000, 500);
    CHECK(!g.d.pomodoro_active());
    CHECK(!g.Played(gid::kTareaLista));  // not over the prompt
    g.Heartbeat(1, 0);                    // resolved on the PC
    g.Advance(500);
    CHECK(g.Played(gid::kTareaLista));
}

TEST(director_docked_idle_dims_the_screen) {
    Harness h;
    h.d.SetLocalTime(100, 15, 0, 0);
    h.d.OnVbus(true, h.now);
    h.Advance(1000);
    h.Advance(61000, 1000);
    CHECK_STR(h.d.base_id(), gid::kReloj);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 75);
    h.Advance(10 * 60000, 5000);
    CHECK_STR(h.d.base_id(), gid::kReloj);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 30);
    h.Tap(12.0f, 15.0f);
    CHECK_EQ(h.d.BrightnessPercent(h.now), 75);
}
