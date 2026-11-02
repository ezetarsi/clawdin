// Clawdin board: Waveshare ESP32-S3-Touch-AMOLED-1.75 running Clawdin's face.
//
// Adapted from main/boards/waveshare/esp32-s3-touch-amoled-1.75 (same pins,
// PMIC setup, CO5300 init sequence and audio codec). Differences:
//   - ClawdinFaceDisplay instead of the LVGL CustomLcdDisplay (no LVGL screen).
//   - Touch goes to the gesture director (ring approve, swipe deny, taps).
//   - BOOT: short press toggles the chat; held >= 1 s denies a pending prompt.
//   - QMI8658 accelerometer: shake, pickup and pocket (face down) gestures.
//   - AXP2101 VBUS sensing for the dock ('en_casa' / 'upa'), with reads that
//     do not abort on an I2C error (the bus is shared with touch, IMU, codec).
//   - No PowerSaveTimer auto shutdown: pocket mode keeps notifications alive.
//   - MCP tools for the pomodoro and the office/drama mode.
//   - BLE "Hardware Buddy" link with Claude Desktop (ble/buddy_ble.cc).
//   - A short sound (xiaozhi's popup.ogg) when a relay prompt lights the dark
//     screen (pocket, brightness 0): BoardAction::PromptChime.
#include "wifi_board.h"
#include "esp_lcd_co5300.h"

#include "codecs/box_audio_codec.h"
#include "application.h"
#include "assets/lang_config.h"
#include "button.h"
#include "mcp_server.h"
#include "config.h"
#include "axp2101.h"
#include "i2c_device.h"
#include "settings.h"
#include <ssid_manager.h>  // Studio: saved WiFi networks (esp-wifi-connect)

#include <esp_app_desc.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <esp_lcd_panel_vendor.h>
#include <driver/i2c_master.h>
#include <driver/spi_master.h>
#include "esp_io_expander_tca9554.h"

#include <esp_lcd_touch_cst9217.h>

#include "buddy_ble.h"
#include "clawdin_face_display.h"
#include "qmi8658.h"
#include "relay_esp.h"
#include "voice_commands.h"

#define TAG "ClawdinAmoled175"

// Hook for the BLE buddy layer: ble/buddy_ble.cc defines the non-weak version
// that sends the device's decision back to Claude Desktop (this one is only
// linked in builds without NimBLE). outcome is "approved", "denied",
// "no_decision" or "needs_pc".
extern "C" __attribute__((weak)) void clawdin_on_approval_decision(const char* prompt_id,
                                                                   const char* outcome) {
    ESP_LOGI(TAG, "Approval decision without a BLE layer: %s -> %s", prompt_id, outcome);
}

class ClawdinPmic : public Axp2101 {
public:
    ClawdinPmic(i2c_master_bus_handle_t i2c_bus, uint8_t addr) : Axp2101(i2c_bus, addr) {
        WriteReg(0x22, 0b110); // PWRON > OFFLEVEL as POWEROFF Source enable
        WriteReg(0x27, 0x10);  // hold 4s to power off

        // Disable All DCs but DC1
        WriteReg(0x80, 0x01);
        // Disable All LDOs
        WriteReg(0x90, 0x00);
        WriteReg(0x91, 0x00);

        // Set DC1 to 3.3V
        WriteReg(0x82, (3300 - 1500) / 100);

        // Set ALDO1 to 3.3V
        WriteReg(0x92, (3300 - 500) / 100);

        // Enable ALDO1(MIC)
        WriteReg(0x90, 0x01);

        WriteReg(0x64, 0x02); // CV charger voltage setting to 4.1V

        WriteReg(0x61, 0x02); // set Main battery precharge current to 50mA
        WriteReg(0x62, 0x08); // set Main battery charger current to 400mA ( 0x08-200mA, 0x09-300mA, 0x0A-400mA )
        WriteReg(0x63, 0x01); // set Main battery term charge current to 25mA
    }

    // I2cDevice::ReadReg wraps the transfer in ESP_ERROR_CHECK: one NACK or
    // timeout on the shared bus (touch and IMU at 30 Hz, codec, IO expander)
    // would reboot the pet. These return false instead, like Qmi8658 does.
    bool TryReadReg(uint8_t reg, uint8_t* value) {
        return i2c_master_transmit_receive(i2c_device_, &reg, 1, value, 1, 100) == ESP_OK;
    }

    // PMU status 1 (0x00), bit 5: VBUS good (USB / dock power present).
    bool TryReadVbusGood(bool* present) {
        uint8_t status = 0;
        if (!TryReadReg(0x00, &status)) return false;
        *present = (status & 0x20) != 0;
        return true;
    }

    // Battery percent (0xA4) and current direction (0x01 bits 5-6: 1 charging,
    // 2 discharging), same registers as Axp2101.
    bool TryReadBattery(int* percent, bool* charging, bool* discharging) {
        uint8_t level = 0;
        uint8_t status = 0;
        if (!TryReadReg(0xA4, &level) || !TryReadReg(0x01, &status)) return false;
        const int direction = (status & 0b01100000) >> 5;
        *percent = level;
        *charging = direction == 1;
        *discharging = direction == 2;
        return true;
    }
};

#define LCD_OPCODE_WRITE_CMD (0x02ULL)
#define LCD_OPCODE_READ_CMD (0x03ULL)
#define LCD_OPCODE_WRITE_COLOR (0x32ULL)

static const co5300_lcd_init_cmd_t vendor_specific_init[] = {
    // set display to qspi mode
    {0xFE, (uint8_t[]){0x20}, 1, 0},
    {0x19, (uint8_t[]){0x10}, 1, 0},
    {0x1C, (uint8_t[]){0xA0}, 1, 0},

    {0xFE, (uint8_t[]){0x00}, 1, 0},
    {0xC4, (uint8_t[]){0x80}, 1, 0},
    {0x3A, (uint8_t[]){0x55}, 1, 0},
    {0x35, (uint8_t[]){0x00}, 1, 0},
    {0x53, (uint8_t[]){0x20}, 1, 0},
    // Brightness 0: the panel RAM holds garbage after reset and the display is
    // turned on below; ClawdinFaceDisplay clears it and fades in.
    {0x51, (uint8_t[]){0x00}, 1, 0},
    {0x63, (uint8_t[]){0xFF}, 1, 0},
    {0x2A, (uint8_t[]){0x00, 0x06, 0x01, 0xD7}, 4, 0},
    {0x2B, (uint8_t[]){0x00, 0x00, 0x01, 0xD1}, 4, 600},
    {0x11, NULL, 0, 600},
    {0x29, NULL, 0, 0},
};

// xiaozhi's Backlight keeps the user's brightness (settings, MCP tool, fades).
// The face display applies it to the CO5300 from its own task, capped by the
// director (night 10 %, sleeping 20 %, pocket 0 %), so only one task ever
// talks to the panel over QSPI.
class ClawdinBacklight : public Backlight {
public:
    explicit ClawdinBacklight(clawdin::ClawdinFaceDisplay* display) : Backlight(), display_(display) {}

protected:
    void SetBrightnessImpl(uint8_t brightness) override {
        display_->SetUserBrightness(brightness);
    }

private:
    clawdin::ClawdinFaceDisplay* display_;
};

class ClawdinAmoled175Board : public WifiBoard {
private:
    i2c_master_bus_handle_t i2c_bus_ = nullptr;
    ClawdinPmic* pmic_ = nullptr;
    Button boot_button_;
    clawdin::ClawdinFaceDisplay* display_ = nullptr;
    ClawdinBacklight* backlight_ = nullptr;
    esp_io_expander_handle_t io_expander = NULL;
    clawdin::Qmi8658* imu_ = nullptr;

    // Battery level is read every few seconds; VBUS on every poll (250 ms).
    // A failed read keeps the last value.
    int cached_battery_ = -1;
    bool cached_charging_ = false;
    bool cached_vbus_ = false;
    int64_t battery_read_us_ = 0;

    void InitializeCodecI2c() {
        // Initialize I2C peripheral
        i2c_master_bus_config_t i2c_bus_cfg = {
            .i2c_port = I2C_NUM_0,
            .sda_io_num = AUDIO_CODEC_I2C_SDA_PIN,
            .scl_io_num = AUDIO_CODEC_I2C_SCL_PIN,
            .clk_source = I2C_CLK_SRC_DEFAULT,
            .flags = {
                .enable_internal_pullup = 1,
            },
        };
        ESP_ERROR_CHECK(i2c_new_master_bus(&i2c_bus_cfg, &i2c_bus_));
    }

    void InitializeTca9554(void) {
        esp_err_t ret = esp_io_expander_new_i2c_tca9554(i2c_bus_, I2C_ADDRESS, &io_expander);
        if (ret != ESP_OK)
            ESP_LOGE(TAG, "TCA9554 create returned error");
        ret = esp_io_expander_set_dir(io_expander, IO_EXPANDER_PIN_NUM_4, IO_EXPANDER_INPUT);
        ESP_ERROR_CHECK(ret);
    }

    void InitializeAxp2101() {
        ESP_LOGI(TAG, "Init AXP2101");
        pmic_ = new ClawdinPmic(i2c_bus_, 0x34);
    }

    void InitializeSpi() {
        spi_bus_config_t buscfg = {};
        buscfg.sclk_io_num = EXAMPLE_PIN_NUM_LCD_PCLK;
        buscfg.data0_io_num = EXAMPLE_PIN_NUM_LCD_DATA0;
        buscfg.data1_io_num = EXAMPLE_PIN_NUM_LCD_DATA1;
        buscfg.data2_io_num = EXAMPLE_PIN_NUM_LCD_DATA2;
        buscfg.data3_io_num = EXAMPLE_PIN_NUM_LCD_DATA3;
        buscfg.max_transfer_sz = DISPLAY_WIDTH * DISPLAY_HEIGHT * sizeof(uint16_t);
        buscfg.flags = SPICOMMON_BUSFLAG_QUAD;
        ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &buscfg, SPI_DMA_CH_AUTO));
    }

    void InitializeDisplay() {
        esp_lcd_panel_io_handle_t panel_io = nullptr;
        esp_lcd_panel_handle_t panel = nullptr;

        ESP_LOGD(TAG, "Install panel IO");
        esp_lcd_panel_io_spi_config_t io_config = {};
        io_config.cs_gpio_num = EXAMPLE_PIN_NUM_LCD_CS;
        io_config.dc_gpio_num = GPIO_NUM_NC;
        io_config.spi_mode = 0;
        io_config.pclk_hz = 40 * 1000 * 1000;
        io_config.trans_queue_depth = 10;
        io_config.lcd_cmd_bits = 32;
        io_config.lcd_param_bits = 8;
        io_config.flags.quad_mode = true;
        ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi(SPI2_HOST, &io_config, &panel_io));

        ESP_LOGD(TAG, "Install LCD driver");
        const co5300_vendor_config_t vendor_config = {
            .init_cmds = &vendor_specific_init[0],
            .init_cmds_size = sizeof(vendor_specific_init) / sizeof(co5300_lcd_init_cmd_t),
            .flags = {
                .use_qspi_interface = 1,
            }};

        esp_lcd_panel_dev_config_t panel_config = {};
        panel_config.reset_gpio_num = EXAMPLE_PIN_NUM_LCD_RST;
        panel_config.rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB;
        panel_config.bits_per_pixel = 16;
        panel_config.vendor_config = (void* )&vendor_config;
        ESP_ERROR_CHECK(esp_lcd_new_panel_co5300(panel_io, &panel_config, &panel));
        esp_lcd_panel_set_gap(panel, 0x06, 0);
        esp_lcd_panel_reset(panel);
        esp_lcd_panel_init(panel);
        esp_lcd_panel_invert_color(panel, false);
        esp_lcd_panel_mirror(panel, DISPLAY_MIRROR_X, DISPLAY_MIRROR_Y);
        esp_lcd_panel_disp_on_off(panel, true);

        clawdin::ClawdinDisplayConfig face_config;
        face_config.width = DISPLAY_WIDTH;
        face_config.height = DISPLAY_HEIGHT;
        face_config.target_fps = CLAWDIN_DISPLAY_FPS;
        display_ = new clawdin::ClawdinFaceDisplay(panel_io, panel, face_config);
        backlight_ = new ClawdinBacklight(display_);
        backlight_->RestoreBrightness();
    }

    void InitializeTouch() {
        esp_lcd_touch_handle_t tp = nullptr;
        esp_lcd_touch_config_t tp_cfg = {};
        tp_cfg.x_max = DISPLAY_WIDTH - 1;
        tp_cfg.y_max = DISPLAY_HEIGHT - 1;
        tp_cfg.rst_gpio_num = PIN_NUM_TOUCH_RST;
        tp_cfg.int_gpio_num = PIN_NUM_TOUCH_INT;
        tp_cfg.levels.reset = 0;
        tp_cfg.levels.interrupt = 0;
        tp_cfg.flags.swap_xy = 0;
        tp_cfg.flags.mirror_x = 1;
        tp_cfg.flags.mirror_y = 1;
        esp_lcd_panel_io_handle_t tp_io_handle = NULL;
        esp_lcd_panel_io_i2c_config_t tp_io_config = ESP_LCD_TOUCH_IO_I2C_CST9217_CONFIG();
        tp_io_config.scl_speed_hz = 400 * 1000;
        ESP_ERROR_CHECK(esp_lcd_new_panel_io_i2c(i2c_bus_, &tp_io_config, &tp_io_handle));
        ESP_LOGI(TAG, "Initialize touch controller");
        ESP_ERROR_CHECK(esp_lcd_touch_new_i2c_cst9217(tp_io_handle, &tp_cfg, &tp));
        // Polled by the face task (no LVGL input device).
        display_->SetTouch(tp);
        ESP_LOGI(TAG, "Touch panel initialized successfully");
    }

    void InitializeImu() {
        imu_ = new clawdin::Qmi8658(i2c_bus_);
        if (!imu_->Init()) {
            delete imu_;
            imu_ = nullptr;
            return;
        }
        clawdin::MotionConfig motion;
        motion.screen_up_sign = CLAWDIN_IMU_SCREEN_UP_SIGN;
        display_->SetAccelReader(
            [this](float& x, float& y, float& z) { return imu_->ReadAccel(&x, &y, &z); }, motion);
    }

    void InitializePowerSensing() {
        display_->SetPowerReader([this](clawdin::PowerReading& reading) {
            bool vbus = false;
            if (!pmic_->TryReadVbusGood(&vbus)) {
                return false;  // keep the last value; try again on the next poll
            }
            cached_vbus_ = vbus;
            const int64_t now_us = esp_timer_get_time();
            if (cached_battery_ < 0 || now_us - battery_read_us_ > 5 * 1000 * 1000) {
                int level = 0;
                bool charging = false;
                bool discharging = false;
                if (pmic_->TryReadBattery(&level, &charging, &discharging)) {
                    cached_battery_ = level;
                    cached_charging_ = charging;
                }
                battery_read_us_ = now_us;
            }
            reading.vbus_present = cached_vbus_;
            reading.battery_percent = cached_battery_;
            reading.charging = cached_charging_;
            return true;
        });
    }

    void InitializeButtons() {
        // The director measures the press: short = toggle chat (or nothing over
        // a prompt), held >= 1 s = deny the pending permission prompt. These
        // run on the esp_timer task: they only queue the edge (no lock), the
        // face task hands it to the director.
        boot_button_.OnPressDown([this]() { display_->OnBootButtonDown(); });
        boot_button_.OnPressUp([this]() { display_->OnBootButtonUp(); });

        display_->SetActionCallback([this](clawdin::BoardAction action) {
            if (action == clawdin::BoardAction::PromptChime) {
                PlayPromptChime();
                return;
            }
            if (action != clawdin::BoardAction::ToggleChat) {
                return;
            }
            auto& app = Application::GetInstance();
            if (app.GetDeviceState() == kDeviceStateStarting) {
                app.Schedule([this]() { EnterWifiConfigMode(); });
                return;
            }
            app.ToggleChatState();
        });

        display_->SetApprovalCallback([](const clawdin::ApprovalDecision& decision) {
            const char* outcome = clawdin::ApprovalOutcomeName(decision.outcome);
            // Relay prompts ("r-...") go back to the PC over MQTT (docs/relay.md).
            if (clawdin_relay_on_approval_decision(decision.prompt_id, outcome)) return;
            clawdin_on_approval_decision(decision.prompt_id, outcome);
        });
    }

    // The "pip" of a relay prompt that lit the dark screen (the director already
    // checked: by day, xiaozhi idle). It runs on xiaozhi's main task, like the
    // low-battery sound of its LVGL display: that task is the one that changes
    // the audio state, so this cannot land in the middle of a conversation
    // that just started. There it looks again: only idle (never over the
    // wake word or a reply) and only with the volume above 0. PlaySound plays
    // at the device's volume.
    void PlayPromptChime() {
        Application::GetInstance().Schedule([this]() {
            auto& app = Application::GetInstance();
            if (app.GetDeviceState() != kDeviceStateIdle) {
                ESP_LOGI(TAG, "Prompt chime skipped: not idle");
                return;
            }
            AudioCodec* codec = GetAudioCodec();
            if (codec == nullptr || codec->output_volume() <= 0) {
                ESP_LOGI(TAG, "Prompt chime skipped: volume 0");
                return;
            }
            app.PlaySound(Lang::Sounds::OGG_POPUP);
        });
    }

    void InitializeTools() {
        auto &mcp_server = McpServer::GetInstance();
        mcp_server.AddTool("self.system.reconfigure_wifi",
            "End this conversation and enter WiFi configuration mode.\n"
            "**CAUTION** You must ask the user to confirm this action.",
            PropertyList(), [this](const PropertyList& properties) -> ReturnValue {
                EnterWifiConfigMode();
                return true;
            });

        mcp_server.AddTool("self.clawdin.start_pomodoro",
            "Start a focus timer (pomodoro) on Clawdin's face. Use it when the user asks for a "
            "pomodoro, a focus session or a timer to concentrate (for example 'arrancá un "
            "pomodoro'). Default 25 minutes.",
            PropertyList({Property("minutes", kPropertyTypeInteger, 25, 1, 120)}),
            [this](const PropertyList& properties) -> ReturnValue {
                display_->StartPomodoro(properties["minutes"].value<int>());
                return true;
            });

        mcp_server.AddTool("self.clawdin.stop_pomodoro",
            "Stop the running pomodoro / focus timer.",
            PropertyList(), [this](const PropertyList& properties) -> ReturnValue {
                display_->StopPomodoro();
                return true;
            });

        mcp_server.AddTool("self.clawdin.set_drama_mode",
            "Switch Clawdin between office mode (calm motion, no sounds; the default) and drama "
            "mode (bigger reactions). Use it when the user asks for 'modo oficina' or "
            "'modo drama'.",
            PropertyList({Property("enabled", kPropertyTypeBoolean)}),
            [this](const PropertyList& properties) -> ReturnValue {
                display_->SetDramaMode(properties["enabled"].value<bool>());
                return true;
            });

        mcp_server.AddTool("self.game.start",
            "Start a game on Clawdin's touch screen. The only game is 'snake' (la viborita): use "
            "it when the user asks to play la viborita / snake. The user plays by swiping on the "
            "screen or saying arriba / abajo / izquierda / derecha; BOOT or the wake word ends it.",
            PropertyList({Property("name", kPropertyTypeString, std::string("snake"))}),
            [this](const PropertyList& properties) -> ReturnValue {
                return display_->StartGame(properties["name"].value<std::string>().c_str());
            });

        // ---- Clawdin Studio settings (server/clawdin/device_sync) -------------
        // The Studio cannot reach Clawdin live: xiaozhi-server calls these when the
        // device connects. User-only, so the LLM never sees them. The night hours
        // live in NVS and apply at boot.
        {
            Settings settings("clawdin", false);
            clawdin::DirectorConfig defaults;
            display_->SetNightHours(settings.GetInt("night_start", defaults.night_start_hour),
                                    settings.GetInt("night_end", defaults.night_end_hour));
        }

        mcp_server.AddUserOnlyTool("self.clawdin.get_settings",
            "Clawdin's settings for the Studio: firmware version, office/drama mode, night hours "
            "and the saved WiFi networks (names only).",
            PropertyList(), [this](const PropertyList& properties) -> ReturnValue {
                clawdin::DirectorConfig defaults;
                Settings settings("clawdin", false);
                cJSON* root = cJSON_CreateObject();
                cJSON_AddStringToObject(root, "version", esp_app_get_description()->version);
                cJSON_AddBoolToObject(root, "drama_mode", display_->drama_mode());
                cJSON* night = cJSON_CreateObject();
                cJSON_AddNumberToObject(night, "start_hour", settings.GetInt("night_start", defaults.night_start_hour));
                cJSON_AddNumberToObject(night, "end_hour", settings.GetInt("night_end", defaults.night_end_hour));
                cJSON_AddItemToObject(root, "night", night);
                cJSON* saved = cJSON_CreateArray();
                for (const auto& item : SsidManager::GetInstance().GetSsidList()) {
                    cJSON_AddItemToArray(saved, cJSON_CreateString(item.ssid.c_str()));
                }
                cJSON_AddItemToObject(root, "wifi_saved", saved);
                return root;
            });

        mcp_server.AddUserOnlyTool("self.clawdin.set_night_hours",
            "Set the night hours (local time): dim screen, early nap, no celebrations. "
            "start_hour == end_hour turns the night off.",
            PropertyList({Property("start_hour", kPropertyTypeInteger, 0, 23),
                          Property("end_hour", kPropertyTypeInteger, 0, 23)}),
            [this](const PropertyList& properties) -> ReturnValue {
                const int start = properties["start_hour"].value<int>();
                const int end = properties["end_hour"].value<int>();
                {
                    Settings settings("clawdin", true);
                    settings.SetInt("night_start", start);
                    settings.SetInt("night_end", end);
                }
                display_->SetNightHours(start, end);
                return true;
            });

        mcp_server.AddUserOnlyTool("self.clawdin.wifi_add",
            "Save a WiFi network (or update its password). Used on the next connection attempt.",
            PropertyList({Property("ssid", kPropertyTypeString),
                          Property("password", kPropertyTypeString, std::string(""))}),
            [](const PropertyList& properties) -> ToolResult {
                const auto ssid = properties["ssid"].value<std::string>();
                const auto password = properties["password"].value<std::string>();
                if (ssid.empty() || ssid.size() > 32) {
                    return std::unexpected(std::string("the network name must have 1 to 32 bytes"));
                }
                if (!password.empty() && (password.size() < 8 || password.size() > 64)) {
                    return std::unexpected(std::string("the password must have 8 to 64 characters"));
                }
                SsidManager::GetInstance().AddSsid(ssid, password);
                return true;
            });

        mcp_server.AddUserOnlyTool("self.clawdin.wifi_remove",
            "Forget a saved WiFi network. The current connection stays up until a reboot.",
            PropertyList({Property("ssid", kPropertyTypeString)}),
            [](const PropertyList& properties) -> ToolResult {
                const auto ssid = properties["ssid"].value<std::string>();
                auto& ssid_manager = SsidManager::GetInstance();
                const auto& list = ssid_manager.GetSsidList();
                for (size_t i = 0; i < list.size(); ++i) {
                    if (list[i].ssid == ssid) {
                        ssid_manager.RemoveSsid(static_cast<int>(i));
                        return true;
                    }
                }
                return std::unexpected(std::string("that network is not saved"));
            });
        // ---- end of Clawdin Studio settings ------------------------------------
    }

    // More MultiNet phrases (game/voice_commands.h), spelled for the English model
    // (mn7_en): other ways to say the wake word, with the stress of "Claudín", and
    // la viborita's directions in Spanish and in English.
    void InitializeVoiceCommands() {
        static constexpr const char* kWakeText = "Hola Clawdin";  // what the server gets
        // Eze's "Hola Claudín" scored 0.11 to 0.15 (the notebook's voice, 0.24).
        clawdin::SetVoiceThreshold(0.08f);
        clawdin::AddVoiceCommand("ola claudeen", kWakeText, "wake");
        clawdin::AddVoiceCommand("claudito", kWakeText, "wake");
        static constexpr const char* kDirections[][2] = {
            {"ah ree bah", "up"},     {"up", "up"},       // arriba
            {"ah bah ho", "down"},    {"down", "down"},   // abajo
            {"ees kee er dah", "left"}, {"left", "left"},  // izquierda
            {"deh reh chah", "right"}, {"right", "right"},  // derecha
        };
        for (const auto& d : kDirections) clawdin::AddVoiceCommand(d[0], "", d[1]);
        clawdin::SetVoiceCommandHandler([this](const std::string& action) {
            display_->OnVoiceCommand(action);
        });
    }

public:
    ClawdinAmoled175Board() : boot_button_(BOOT_BUTTON_GPIO) {
        InitializeCodecI2c();
#if CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75
        InitializeTca9554();
#endif
        InitializeAxp2101();
        InitializeSpi();
        InitializeDisplay();
        InitializeTouch();
        InitializeImu();
        InitializePowerSensing();
        InitializeButtons();
        InitializeTools();
        InitializeVoiceCommands();
#if CLAWDIN_BUDDY_BLE
        clawdin::StartBuddyBle(display_);
#endif
        clawdin::relay::Start(display_);  // Claude Code over MQTT (docs/relay.md)
    }

    // ES7210 gain, up from xiaozhi's 30 dB: the wake word has to be heard from
    // across the desk (the chip goes up to 37.5).
    static constexpr float kMicGainDb = 36.0f;

    virtual AudioCodec* GetAudioCodec() override {
        static BoxAudioCodec audio_codec(
            i2c_bus_,
            AUDIO_INPUT_SAMPLE_RATE,
            AUDIO_OUTPUT_SAMPLE_RATE,
            AUDIO_I2S_GPIO_MCLK,
            AUDIO_I2S_GPIO_BCLK,
            AUDIO_I2S_GPIO_WS,
            AUDIO_I2S_GPIO_DOUT,
            AUDIO_I2S_GPIO_DIN,
            AUDIO_CODEC_PA_PIN,
            AUDIO_CODEC_ES8311_ADDR,
            AUDIO_CODEC_ES7210_ADDR,
            AUDIO_INPUT_REFERENCE,
            kMicGainDb);
        return &audio_codec;
    }

    virtual Display* GetDisplay() override {
        return display_;
    }

    virtual Backlight* GetBacklight() override {
        return backlight_;
    }

    virtual bool GetBatteryLevel(int &level, bool &charging, bool &discharging) override {
        // Non-aborting reads (see ClawdinPmic::TryReadReg).
        return pmic_->TryReadBattery(&level, &charging, &discharging);
    }
};

DECLARE_BOARD(ClawdinAmoled175Board);
