// The Studio long-poll, portable part: the plan the server sends, the report
// the board sends back, the URL and the back-off (sync/studio_sync_protocol.h).
#include <cstring>
#include <string>

#include "json_lite.h"
#include "mini_test.h"
#include "studio_sync_protocol.h"

using namespace clawdin::studio_sync;

namespace {

bool Parse(const std::string& body, Plan* plan, std::string* error) {
    return ParsePlan(body.data(), body.size(), plan, error);
}

}  // namespace

TEST(studio_sync_parses_a_full_plan) {
    const std::string body =
        R"({"rev": 1730000000123, "volume": 40, "brightness": 80, "drama_mode": true,)"
        R"( "night": {"start_hour": 22, "end_hour": 7},)"
        R"( "wifi": [{"id": 1730000000100, "op": "add", "ssid": "Casa Ñ", "password": "secreto-123"},)"
        R"(          {"id": 1730000000101, "op": "remove", "ssid": "Vieja"}],)"
        R"( "reboot": true, "update": "0.0.0.41", "algo_nuevo": [1, 2]})";
    Plan plan;
    std::string error;
    CHECK(Parse(body, &plan, &error));
    CHECK(plan.rev == 1730000000123LL);
    CHECK(plan.has_volume && plan.volume == 40);
    CHECK(plan.has_brightness && plan.brightness == 80);
    CHECK(plan.has_drama && plan.drama);
    CHECK(plan.has_night && plan.night_start == 22 && plan.night_end == 7);
    CHECK_EQ(static_cast<int>(plan.wifi.size()), 2);
    CHECK(plan.wifi[0].add && plan.wifi[0].id == 1730000000100LL);
    CHECK_STR(plan.wifi[0].ssid.c_str(), "Casa \xc3\x91");
    CHECK_STR(plan.wifi[0].password.c_str(), "secreto-123");
    CHECK(!plan.wifi[1].add && plan.wifi[1].password.empty());
    CHECK(plan.reboot);
    CHECK_STR(plan.update.c_str(), "0.0.0.41");
    CHECK(!plan.empty());
}

TEST(studio_sync_parses_a_partial_plan) {
    Plan plan;
    std::string error;
    CHECK(Parse(R"({"rev": 5, "volume": 0, "night": null, "wifi": []})", &plan, &error));
    CHECK(plan.has_volume && plan.volume == 0);
    CHECK(!plan.has_brightness && !plan.has_drama && !plan.has_night && !plan.reboot);
    CHECK(Parse(R"({"rev": 6})", &plan, &error));
    CHECK(plan.empty());
    // Only a new firmware to look for: that alone is a plan.
    CHECK(Parse(R"({"rev": 6, "update": "1.2"})", &plan, &error));
    CHECK(!plan.empty() && plan.update == "1.2");
    // An open network: empty password.
    CHECK(Parse(R"({"rev": 7, "wifi": [{"id": 3, "op": "add", "ssid": "Abierta", "password": ""}]})", &plan, &error));
    CHECK(plan.wifi[0].password.empty());
    // Night off: the same hour twice.
    CHECK(Parse(R"({"rev": 8, "night": {"start_hour": 0, "end_hour": 0}})", &plan, &error));
    CHECK(plan.has_night && plan.night_start == plan.night_end);
}

TEST(studio_sync_rejects_bad_plans_without_echoing_them) {
    const char* bad[] = {
        "",
        "no es json",
        "[1, 2]",
        R"({"volume": 40})",
        R"({"rev": -1})",
        R"({"rev": 1, "volume": 101})",
        R"({"rev": 1, "brightness": "mucho"})",
        R"({"rev": 1, "drama_mode": 1})",
        R"({"rev": 1, "night": {"start_hour": 24, "end_hour": 8}})",
        R"({"rev": 1, "night": {"start_hour": 23}})",
        R"({"rev": 1, "wifi": {"id": 1}})",
        R"({"rev": 1, "wifi": [{"id": 1, "op": "rename", "ssid": "x"}]})",
        R"({"rev": 1, "wifi": [{"id": 0, "op": "add", "ssid": "x"}]})",
        R"({"rev": 1, "wifi": [{"id": 1, "op": "add", "ssid": ""}]})",
        R"({"rev": 1, "wifi": [{"id": 1, "op": "add", "ssid": "123456789012345678901234567890123"}]})",
        R"({"rev": 1, "wifi": [{"id": 1, "op": "add", "ssid": "a\nb"}]})",
        R"({"rev": 1, "wifi": [{"id": 1, "op": "add", "ssid": "Casa", "password": "corta-1"}]})",
        R"({"rev": 1, "reboot": "sí"})",
        R"({"rev": 1, "update": 41})",
        R"({"rev": 1, "update": ""})",
        R"({"rev": 1, "update": "41"})",
        R"({"rev": 1, "update": "0.0.0.0.41"})",
        R"({"rev": 1, "update": "0..41"})",
        R"({"rev": 1, "update": "0.0.41-beta"})",
    };
    for (const char* body : bad) {
        Plan plan;
        std::string error;
        CHECK(!Parse(body, &plan, &error));
        CHECK(!error.empty());
    }
    std::string many = R"({"rev": 1, "wifi": [)";
    for (int i = 1; i <= 11; ++i) many += std::string(i > 1 ? "," : "") + R"({"id": )" + std::to_string(i) +
                                           R"(, "op": "remove", "ssid": "x"})";
    many += "]}";
    Plan plan;
    std::string error;
    CHECK(!Parse(many, &plan, &error));
    // A 65-character password does not fit; the reason never includes it.
    const std::string secret(65, 'z');
    CHECK(!Parse(R"({"rev": 1, "wifi": [{"id": 1, "op": "add", "ssid": "C", "password": ")" + secret + "\"}]}",
                 &plan, &error));
    CHECK(error.find("zzz") == std::string::npos);
}

TEST(studio_sync_report_has_results_and_no_password) {
    Plan plan;
    std::string error;
    CHECK(Parse(R"({"rev": 42, "volume": 10, "wifi": [{"id": 7, "op": "add", "ssid": "Casa", "password": "secreto-123"}], "reboot": true})",
                &plan, &error));
    Results results;
    results.volume = "ok";
    results.night = "error: \"raro\"\n";
    results.wifi.push_back({7, "ok"});
    results.reboot = "ok";
    results.update = "0.0.0.41";
    const std::string report =
        BuildReport(plan, results, R"({"version":"0.0.0.37","wifi_saved":["Casa"]})", R"({"audio_speaker":{"volume":10}})");
    CHECK(report.find("secreto") == std::string::npos);
    clawdin::json::Value root;
    CHECK(clawdin::json::Parse(report.data(), report.size(), &root));
    int64_t rev = 0;
    CHECK(clawdin::json::AsInt64(clawdin::json::Get(root, "rev"), &rev) && rev == 42);
    const auto results_json = clawdin::json::Get(root, "results");
    CHECK(clawdin::json::StringEquals(clawdin::json::Get(results_json, "volume"), "ok"));
    CHECK(clawdin::json::StringEquals(clawdin::json::Get(results_json, "night"), "error: \"raro\"\n"));
    CHECK(!clawdin::json::Get(results_json, "brightness").valid());
    CHECK(clawdin::json::StringEquals(clawdin::json::Get(root, "reboot"), "ok"));
    CHECK(clawdin::json::StringEquals(clawdin::json::Get(root, "update"), "0.0.0.41"));
    CHECK_EQ(static_cast<int>(clawdin::json::ArraySize(clawdin::json::Get(root, "wifi"))), 1);
    CHECK(clawdin::json::Get(clawdin::json::Get(root, "settings"), "version").valid());
    CHECK(clawdin::json::Get(clawdin::json::Get(root, "device"), "audio_speaker").valid());
    // Broken pieces go as null; the report stays valid JSON.
    const std::string broken = BuildReport(plan, Results(), "{roto", "");
    CHECK(clawdin::json::Parse(broken.data(), broken.size(), &root));
    CHECK(clawdin::json::Get(root, "settings").is(clawdin::json::Type::Null));
    CHECK(clawdin::json::Get(root, "device").is(clawdin::json::Type::Null));
    CHECK(!clawdin::json::Get(root, "reboot").valid());
    CHECK(!clawdin::json::Get(root, "update").valid());
}

TEST(studio_sync_url_comes_from_the_ota_url) {
    std::string url;
    CHECK(DeriveSyncUrl("https://clawdin.example.com/xiaozhi/ota/", &url));
    CHECK_STR(url.c_str(), "https://clawdin.example.com/xiaozhi/clawdin/sync");
    CHECK(DeriveSyncUrl("http://192.168.1.20:8003/xiaozhi/ota/", &url));
    CHECK_STR(url.c_str(), "http://192.168.1.20:8003/xiaozhi/clawdin/sync");
    CHECK(DeriveSyncUrl("https://x.test/xiaozhi/ota", &url));
    CHECK_STR(url.c_str(), "https://x.test/xiaozhi/clawdin/sync");
    CHECK(!DeriveSyncUrl("https://api.tenclass.net/ota/", &url));
    CHECK(!DeriveSyncUrl("ftp://x.test/xiaozhi/ota/", &url));
    CHECK(!DeriveSyncUrl("https:///xiaozhi/ota/", &url));
    CHECK(!DeriveSyncUrl("", &url));
    const std::string poll = PollUrl("https://x.test/xiaozhi/clawdin/sync", 17, 23);
    CHECK_STR(poll.c_str(), "https://x.test/xiaozhi/clawdin/sync?rev=17&wait=23");
}

TEST(studio_sync_waits_and_back_off) {
    for (uint32_t r = 0; r < 50; ++r) {
        const int wait = PollWaitSeconds(r * 7919u);
        CHECK(wait >= 20 && wait <= 25);
    }
    uint32_t base = 0;
    const uint32_t expected[] = {5000, 10000, 20000, 40000, 80000, 160000, 300000, 300000};
    for (uint32_t step : expected) {
        base = NextBackoffMs(base);
        CHECK_EQ(base, step);
    }
    CHECK_EQ(BackoffDelayMs(5000, 0), 5000u);
    CHECK(BackoffDelayMs(5000, 0xffffffffu) <= 6000u);
    CHECK(BackoffDelayMs(kMaxBackoffMs, 123456789u) <= kMaxBackoffMs + kMaxBackoffMs / 5);
}

TEST(studio_sync_json_strings) {
    CHECK_STR(JsonString("a\"b\\c\n\x01").c_str(), "\"a\\\"b\\\\c\\n\\u0001\"");
    CHECK_STR(JsonString("ñ").c_str(), "\"ñ\"");
}
