"""Syntax/type check of the ESP-IDF parts of firmware/clawdin on the PC.

ESP-IDF is not installed here, so this cannot build the firmware. What it does:
  - writes minimal stub headers for the ESP-IDF / component APIs we call
    (build/clawdin-firmware/esp_stubs), with the signatures of ESP-IDF 5.x/6.x
    as far as we know them;
  - compiles to throwaway objects (gnu++23 like xiaozhi's main component, for
    a POSIX target):
      display/clawdin_face_display.cc, drivers/qmi8658.cc and the board file,
    against the REAL xiaozhi headers where possible (display.h, settings.h,
    backlight.h, axp2101.h, i2c_device.h, mcp_server.h, device_state.h) and
    stubs for the rest (application.h, board.h, wifi_board.h, button.h, codecs).

A pass means: our code matches the real xiaozhi interfaces it overrides/uses
and the stubbed ESP-IDF signatures. It does NOT prove it links or runs.

    D:\\clawdin\\.venv\\Scripts\\python.exe check_esp_sources.py
"""

from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLAWDIN = os.path.dirname(HERE)
FIRMWARE = os.path.dirname(CLAWDIN)
REPO = os.path.dirname(FIRMWARE)
XIAOZHI_MAIN = os.path.join(REPO, "third_party", "xiaozhi-esp32", "main")
OUT = os.path.join(REPO, "build", "clawdin-firmware")
STUBS = os.path.join(OUT, "esp_stubs")

GPIO_ENUM = "\n".join(f"    GPIO_NUM_{i} = {i}," for i in range(49))

FILES = {
    "esp_err.h": """#pragma once
#include <stdint.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NOT_SUPPORTED 0x106
const char* esp_err_to_name(esp_err_t code);
#define ESP_ERROR_CHECK(x) do { esp_err_t err_rc_ = (x); (void)err_rc_; } while (0)
""",
    "esp_log.h": """#pragma once
#include "esp_err.h"
int esp_log_stub(const char* tag, const char* fmt, ...) __attribute__((format(printf, 2, 3)));
#define ESP_LOGE(tag, fmt, ...) esp_log_stub(tag, fmt, ##__VA_ARGS__)
#define ESP_LOGW(tag, fmt, ...) esp_log_stub(tag, fmt, ##__VA_ARGS__)
#define ESP_LOGI(tag, fmt, ...) esp_log_stub(tag, fmt, ##__VA_ARGS__)
#define ESP_LOGD(tag, fmt, ...) esp_log_stub(tag, fmt, ##__VA_ARGS__)
#define ESP_LOGV(tag, fmt, ...) esp_log_stub(tag, fmt, ##__VA_ARGS__)
""",
    "esp_system.h": """#pragma once
#include "esp_err.h"
[[noreturn]] void esp_system_abort(const char* details);
void esp_restart(void);
""",
    "esp_heap_caps.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_8BIT (1 << 2)
#define MALLOC_CAP_DMA (1 << 3)
#define MALLOC_CAP_SPIRAM (1 << 10)
#define MALLOC_CAP_INTERNAL (1 << 11)
void* heap_caps_malloc(size_t size, uint32_t caps);
void heap_caps_free(void* ptr);
""",
    "esp_random.h": """#pragma once
#include <stdint.h>
uint32_t esp_random(void);
""",
    "esp_timer.h": """#pragma once
#include <stdint.h>
typedef struct esp_timer* esp_timer_handle_t;
int64_t esp_timer_get_time(void);
""",
    "esp_pm.h": """#pragma once
typedef struct esp_pm_lock* esp_pm_lock_handle_t;
""",
    "nvs_flash.h": """#pragma once
#include <stdint.h>
typedef uint32_t nvs_handle_t;
""",
    "freertos/FreeRTOS.h": """#pragma once
#include <stdint.h>
typedef uint32_t TickType_t;
typedef int BaseType_t;
typedef unsigned int UBaseType_t;
#define pdTRUE 1
#define pdFALSE 0
#define pdPASS 1
#define portMAX_DELAY ((TickType_t)0xffffffffUL)
/* xiaozhi keeps the ESP-IDF default tick rate (CONFIG_FREERTOS_HZ=100). */
#define configTICK_RATE_HZ 100
#define portTICK_PERIOD_MS ((TickType_t)1000 / configTICK_RATE_HZ)
#define pdMS_TO_TICKS(ms) ((TickType_t)(((uint64_t)(ms) * configTICK_RATE_HZ) / 1000u))
""",
    "freertos/task.h": """#pragma once
#include "FreeRTOS.h"
typedef struct tskTaskControlBlock* TaskHandle_t;
typedef void (*TaskFunction_t)(void*);
BaseType_t xTaskCreatePinnedToCore(TaskFunction_t fn, const char* name, uint32_t stack, void* arg,
                                   UBaseType_t priority, TaskHandle_t* handle, BaseType_t core);
BaseType_t xTaskCreate(TaskFunction_t fn, const char* name, uint32_t stack, void* arg,
                       UBaseType_t priority, TaskHandle_t* handle);
void vTaskDelete(TaskHandle_t task);
TickType_t xTaskGetTickCount(void);
BaseType_t xTaskDelayUntil(TickType_t* previous_wake, TickType_t increment);
void vTaskDelay(TickType_t ticks);
""",
    "freertos/semphr.h": """#pragma once
#include "FreeRTOS.h"
typedef struct QueueDefinition* SemaphoreHandle_t;
SemaphoreHandle_t xSemaphoreCreateRecursiveMutex(void);
BaseType_t xSemaphoreTakeRecursive(SemaphoreHandle_t sem, TickType_t ticks);
BaseType_t xSemaphoreGiveRecursive(SemaphoreHandle_t sem);
void vSemaphoreDelete(SemaphoreHandle_t sem);
""",
    "freertos/event_groups.h": """#pragma once
typedef struct EventGroupDef_t* EventGroupHandle_t;
""",
    "driver/gpio.h": """#pragma once
typedef enum {
    GPIO_NUM_NC = -1,
""" + GPIO_ENUM + """
} gpio_num_t;
""",
    "driver/i2c_master.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "driver/gpio.h"
typedef struct i2c_master_bus_t* i2c_master_bus_handle_t;
typedef struct i2c_master_dev_t* i2c_master_dev_handle_t;
typedef int i2c_port_num_t;
enum { I2C_NUM_0 = 0, I2C_NUM_1 = 1 };
typedef enum { I2C_CLK_SRC_DEFAULT = 0 } i2c_clock_source_t;
typedef enum { I2C_ADDR_BIT_LEN_7 = 0, I2C_ADDR_BIT_LEN_10 = 1 } i2c_addr_bit_len_t;
typedef struct {
    i2c_port_num_t i2c_port;
    gpio_num_t sda_io_num;
    gpio_num_t scl_io_num;
    i2c_clock_source_t clk_source;
    uint8_t glitch_ignore_cnt;
    int intr_priority;
    size_t trans_queue_depth;
    struct { uint32_t enable_internal_pullup : 1; uint32_t allow_pd : 1; } flags;
} i2c_master_bus_config_t;
typedef struct {
    i2c_addr_bit_len_t dev_addr_length;
    uint16_t device_address;
    uint32_t scl_speed_hz;
    uint32_t scl_wait_us;
    struct { uint32_t disable_ack_check : 1; } flags;
} i2c_device_config_t;
esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t* cfg, i2c_master_bus_handle_t* ret);
esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t bus, const i2c_device_config_t* cfg,
                                    i2c_master_dev_handle_t* ret);
esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t dev);
esp_err_t i2c_master_probe(i2c_master_bus_handle_t bus, uint16_t address, int xfer_timeout_ms);
esp_err_t i2c_master_transmit(i2c_master_dev_handle_t dev, const uint8_t* write_buffer,
                              size_t write_size, int xfer_timeout_ms);
esp_err_t i2c_master_transmit_receive(i2c_master_dev_handle_t dev, const uint8_t* write_buffer,
                                      size_t write_size, uint8_t* read_buffer, size_t read_size,
                                      int xfer_timeout_ms);
esp_err_t i2c_master_bus_reset(i2c_master_bus_handle_t bus);
""",
    "driver/spi_master.h": """#pragma once
#include <stdint.h>
#include "esp_err.h"
typedef enum { SPI1_HOST = 0, SPI2_HOST = 1, SPI3_HOST = 2 } spi_host_device_t;
typedef enum { SPI_DMA_DISABLED = 0, SPI_DMA_CH_AUTO = 3 } spi_dma_chan_t;
#define SPICOMMON_BUSFLAG_QUAD (1u << 9)
typedef struct {
    union { int mosi_io_num; int data0_io_num; };
    union { int miso_io_num; int data1_io_num; };
    int sclk_io_num;
    union { int quadwp_io_num; int data2_io_num; };
    union { int quadhd_io_num; int data3_io_num; };
    int max_transfer_sz;
    uint32_t flags;
} spi_bus_config_t;
esp_err_t spi_bus_initialize(spi_host_device_t host, const spi_bus_config_t* cfg, spi_dma_chan_t dma);
""",
    "esp_lcd_panel_io.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
typedef struct esp_lcd_panel_io_t* esp_lcd_panel_io_handle_t;
typedef int esp_lcd_spi_bus_handle_t;
typedef struct {
    gpio_num_t cs_gpio_num;
    gpio_num_t dc_gpio_num;
    int spi_mode;
    unsigned int pclk_hz;
    size_t trans_queue_depth;
    void* on_color_trans_done;
    void* user_ctx;
    int lcd_cmd_bits;
    int lcd_param_bits;
    struct {
        unsigned int dc_high_on_cmd : 1;
        unsigned int dc_low_on_data : 1;
        unsigned int dc_low_on_param : 1;
        unsigned int octal_mode : 1;
        unsigned int quad_mode : 1;
        unsigned int sio_mode : 1;
        unsigned int lsb_first : 1;
        unsigned int cs_high_active : 1;
    } flags;
} esp_lcd_panel_io_spi_config_t;
typedef struct {
    uint32_t dev_addr;
    void* on_color_trans_done;
    void* user_ctx;
    size_t control_phase_bytes;
    unsigned int dc_bit_offset;
    int lcd_cmd_bits;
    int lcd_param_bits;
    struct { unsigned int dc_low_on_data : 1; unsigned int disable_control_phase : 1; } flags;
    uint32_t scl_speed_hz;
} esp_lcd_panel_io_i2c_config_t;
esp_err_t esp_lcd_new_panel_io_spi(esp_lcd_spi_bus_handle_t bus, const esp_lcd_panel_io_spi_config_t* cfg,
                                   esp_lcd_panel_io_handle_t* ret_io);
esp_err_t esp_lcd_new_panel_io_i2c(i2c_master_bus_handle_t bus, const esp_lcd_panel_io_i2c_config_t* cfg,
                                   esp_lcd_panel_io_handle_t* ret_io);
esp_err_t esp_lcd_panel_io_tx_param(esp_lcd_panel_io_handle_t io, int lcd_cmd, const void* param,
                                    size_t param_size);
esp_err_t esp_lcd_panel_io_del(esp_lcd_panel_io_handle_t io);
""",
    "esp_lcd_panel_ops.h": """#pragma once
#include <stdbool.h>
#include "esp_err.h"
typedef struct esp_lcd_panel_t* esp_lcd_panel_handle_t;
esp_err_t esp_lcd_panel_reset(esp_lcd_panel_handle_t panel);
esp_err_t esp_lcd_panel_init(esp_lcd_panel_handle_t panel);
esp_err_t esp_lcd_panel_del(esp_lcd_panel_handle_t panel);
esp_err_t esp_lcd_panel_draw_bitmap(esp_lcd_panel_handle_t panel, int x_start, int y_start, int x_end,
                                    int y_end, const void* color_data);
esp_err_t esp_lcd_panel_mirror(esp_lcd_panel_handle_t panel, bool mirror_x, bool mirror_y);
esp_err_t esp_lcd_panel_swap_xy(esp_lcd_panel_handle_t panel, bool swap_axes);
esp_err_t esp_lcd_panel_set_gap(esp_lcd_panel_handle_t panel, int x_gap, int y_gap);
esp_err_t esp_lcd_panel_invert_color(esp_lcd_panel_handle_t panel, bool invert);
esp_err_t esp_lcd_panel_disp_on_off(esp_lcd_panel_handle_t panel, bool on_off);
""",
    "esp_lcd_panel_vendor.h": """#pragma once
#include <stdint.h>
#include "driver/gpio.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_io.h"
typedef enum { LCD_RGB_ELEMENT_ORDER_RGB = 0, LCD_RGB_ELEMENT_ORDER_BGR = 1 } lcd_rgb_element_order_t;
typedef struct {
    gpio_num_t reset_gpio_num;
    lcd_rgb_element_order_t rgb_ele_order;
    int data_endian;
    uint32_t bits_per_pixel;
    struct { uint32_t reset_active_high : 1; } flags;
    void* vendor_config;
} esp_lcd_panel_dev_config_t;
""",
    "esp_lcd_co5300.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_lcd_panel_vendor.h"
typedef struct {
    int cmd;
    const void* data;
    size_t data_bytes;
    unsigned int delay_ms;
} co5300_lcd_init_cmd_t;
typedef struct {
    const co5300_lcd_init_cmd_t* init_cmds;
    uint16_t init_cmds_size;
    struct { unsigned int use_qspi_interface : 1; } flags;
} co5300_vendor_config_t;
esp_err_t esp_lcd_new_panel_co5300(const esp_lcd_panel_io_handle_t io,
                                   const esp_lcd_panel_dev_config_t* panel_dev_config,
                                   esp_lcd_panel_handle_t* ret_panel);
""",
    "esp_lcd_touch.h": """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "driver/gpio.h"
#include "esp_lcd_panel_io.h"
typedef struct esp_lcd_touch_s* esp_lcd_touch_handle_t;
typedef void (*esp_lcd_touch_interrupt_callback_t)(esp_lcd_touch_handle_t tp);
typedef struct {
    uint16_t x_max;
    uint16_t y_max;
    gpio_num_t rst_gpio_num;
    gpio_num_t int_gpio_num;
    struct { unsigned int reset : 1; unsigned int interrupt : 1; } levels;
    struct { unsigned int swap_xy : 1; unsigned int mirror_x : 1; unsigned int mirror_y : 1; } flags;
    void (*process_coordinates)(esp_lcd_touch_handle_t tp, uint16_t* x, uint16_t* y,
                                uint16_t* strength, uint8_t* point_num, uint8_t max_point_num);
    esp_lcd_touch_interrupt_callback_t interrupt_callback;
    void* user_data;
    void* driver_data;
} esp_lcd_touch_config_t;
esp_err_t esp_lcd_touch_read_data(esp_lcd_touch_handle_t tp);
__attribute__((deprecated("use esp_lcd_touch_get_data()")))
bool esp_lcd_touch_get_coordinates(esp_lcd_touch_handle_t tp, uint16_t* x, uint16_t* y,
                                   uint16_t* strength, uint8_t* point_num, uint8_t max_point_num);
""",
    "esp_lcd_touch_cst9217.h": """#pragma once
#include "esp_lcd_touch.h"
#define ESP_LCD_TOUCH_IO_I2C_CST9217_CONFIG()      \\
    {                                              \\
        .dev_addr = 0x5A,                          \\
        .control_phase_bytes = 1,                  \\
        .dc_bit_offset = 0,                        \\
        .lcd_cmd_bits = 16,                        \\
        .lcd_param_bits = 8,                       \\
        .flags = { .disable_control_phase = 1, }   \\
    }
esp_err_t esp_lcd_touch_new_i2c_cst9217(const esp_lcd_panel_io_handle_t io,
                                        const esp_lcd_touch_config_t* config,
                                        esp_lcd_touch_handle_t* out_touch);
""",
    "esp_io_expander_tca9554.h": """#pragma once
#include <stdint.h>
#include "esp_err.h"
#include "driver/i2c_master.h"
typedef struct esp_io_expander_s* esp_io_expander_handle_t;
#define ESP_IO_EXPANDER_I2C_TCA9554_ADDRESS_000 (0x20)
typedef enum { IO_EXPANDER_PIN_NUM_4 = (1U << 4) } esp_io_expander_pin_num_t;
typedef enum { IO_EXPANDER_INPUT = 0, IO_EXPANDER_OUTPUT = 1 } esp_io_expander_dir_t;
esp_err_t esp_io_expander_new_i2c_tca9554(i2c_master_bus_handle_t i2c_bus, uint32_t dev_addr,
                                          esp_io_expander_handle_t* handle_ret);
esp_err_t esp_io_expander_set_dir(esp_io_expander_handle_t handle, uint32_t pin_num_mask,
                                  esp_io_expander_dir_t direction);
""",
    "lvgl.h": """#pragma once
#include <stdbool.h>
bool lv_is_initialized(void);
void lv_init(void);
""",
    "emoji_collection.h": """#pragma once
class EmojiCollection {};
""",
    "cJSON.h": """#pragma once
#include <stddef.h>
typedef int cJSON_bool;
typedef struct cJSON {
    struct cJSON* next;
    struct cJSON* prev;
    struct cJSON* child;
    int type;
    char* valuestring;
    int valueint;
    double valuedouble;
    char* string;
} cJSON;
cJSON* cJSON_CreateObject(void);
cJSON* cJSON_CreateArray(void);
cJSON* cJSON_CreateString(const char* s);
cJSON* cJSON_Parse(const char* value);
cJSON* cJSON_AddStringToObject(cJSON* object, const char* name, const char* string);
cJSON* cJSON_AddBoolToObject(cJSON* object, const char* name, cJSON_bool boolean);
cJSON* cJSON_AddNumberToObject(cJSON* object, const char* name, double number);
cJSON_bool cJSON_AddItemToObject(cJSON* object, const char* string, cJSON* item);
cJSON_bool cJSON_AddItemToArray(cJSON* array, cJSON* item);
char* cJSON_PrintUnformatted(const cJSON* item);
void cJSON_Delete(cJSON* item);
void cJSON_free(void* object);
""",
    "mbedtls/base64.h": """#pragma once
#include <stddef.h>
int mbedtls_base64_encode(unsigned char* dst, size_t dlen, size_t* olen, const unsigned char* src,
                          size_t slen);
""",
    # ---- xiaozhi stubs (only what Clawdin uses, signatures copied from the real headers) ----
    "application.h": """#pragma once
#include <functional>
#include "device_state.h"
class Application {
public:
    static Application& GetInstance();
    DeviceState GetDeviceState() const;
    void Schedule(std::function<void()>&& callback);
    void ToggleChatState();
};
""",
    "audio_codec.h": """#pragma once
class AudioCodec {
public:
    virtual ~AudioCodec() = default;
    virtual void SetOutputVolume(int volume);
    inline int output_volume() const { return output_volume_; }
protected:
    int output_volume_ = 70;
};
""",
    "codecs/box_audio_codec.h": """#pragma once
#include <stdint.h>
#include "driver/gpio.h"
#include "audio_codec.h"
#define ES8311_CODEC_DEFAULT_ADDR (0x30)
#define ES7210_CODEC_DEFAULT_ADDR (0x80)
class BoxAudioCodec : public AudioCodec {
public:
    BoxAudioCodec(void* i2c_master_handle, int input_sample_rate, int output_sample_rate,
                  gpio_num_t mclk, gpio_num_t bclk, gpio_num_t ws, gpio_num_t dout, gpio_num_t din,
                  gpio_num_t pa_pin, uint8_t es8311_addr, uint8_t es7210_addr, bool input_reference,
                  float input_gain = 30.0f, int reference_gain_channel = -1,
                  float reference_gain = 0.0f);
};
""",
    "board.h": """#pragma once
#include <string>
#include "backlight.h"
class AudioCodec;
class Display;
enum class PowerSaveLevel { LOW_POWER, BALANCED, PERFORMANCE };
void* create_board();
class Board {
protected:
    Board();
public:
    static Board& GetInstance() {
        static Board* instance = static_cast<Board*>(create_board());
        return *instance;
    }
    virtual ~Board() = default;
    virtual std::string GetBoardType() = 0;
    virtual Backlight* GetBacklight() { return nullptr; }
    virtual AudioCodec* GetAudioCodec() = 0;
    virtual Display* GetDisplay();
    virtual bool GetBatteryLevel(int &level, bool& charging, bool& discharging);
    virtual void SetPowerSaveLevel(PowerSaveLevel level) = 0;
};
#define DECLARE_BOARD(BOARD_CLASS_NAME) \\
void* create_board() { \\
    return new BOARD_CLASS_NAME(); \\
}
""",
    "wifi_board.h": """#pragma once
#include "board.h"
class WifiBoard : public Board {
public:
    WifiBoard();
    virtual std::string GetBoardType() override;
    virtual void SetPowerSaveLevel(PowerSaveLevel level) override;
    virtual AudioCodec* GetAudioCodec() override { return nullptr; }
    void EnterWifiConfigMode();
};
""",
    "button.h": """#pragma once
#include <stdint.h>
#include <functional>
#include "driver/gpio.h"
class Button {
public:
    Button(gpio_num_t gpio_num, bool active_high = false, uint16_t long_press_time = 0,
           uint16_t short_press_time = 0, bool enable_power_save = false);
    void OnPressDown(std::function<void()> callback);
    void OnPressUp(std::function<void()> callback);
    void OnLongPress(std::function<void()> callback);
    void OnClick(std::function<void()> callback);
    void OnDoubleClick(std::function<void()> callback);
};
""",
}

TARGETS = [
    os.path.join(CLAWDIN, "display", "clawdin_face_display.cc"),
    os.path.join(CLAWDIN, "display", "face_bridge.cc"),
    os.path.join(CLAWDIN, "drivers", "qmi8658.cc"),
    os.path.join(CLAWDIN, "boards", "clawdin-amoled-1.75", "clawdin_amoled_1_75.cc"),
    os.path.join(CLAWDIN, "director", "gesture_director.cc"),
    os.path.join(CLAWDIN, "director", "destructive_command.cc"),
    os.path.join(CLAWDIN, "director", "motion_classifier.cc"),
    os.path.join(CLAWDIN, "render", "frame_compositor.cc"),
    os.path.join(CLAWDIN, "render", "pixel_font.cc"),
]

# Relay MQTT (docs/relay.md): sus stubs (esp-mqtt, PSA, consola, NVS...) y sus fuentes.
sys.path.insert(0, HERE)
import relay_esp_stubs  # noqa: E402

FILES.update(relay_esp_stubs.FILES)
TARGETS += relay_esp_stubs.TARGETS


def write_stubs() -> None:
    for rel, content in FILES.items():
        path = os.path.join(STUBS, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("// STUB for check_esp_sources.py: declarations only, not ESP-IDF.\n")
            f.write(content)


def main() -> int:
    if not os.path.isdir(XIAOZHI_MAIN):
        print(f"Falta la referencia de xiaozhi en {XIAOZHI_MAIN}")
        return 2
    write_stubs()
    includes = [
        STUBS,
        os.path.join(CLAWDIN, "director"),
        os.path.join(CLAWDIN, "render"),
        os.path.join(CLAWDIN, "display"),
        os.path.join(CLAWDIN, "drivers"),
        os.path.join(FIRMWARE, "face", "include"),
        XIAOZHI_MAIN,
        os.path.join(XIAOZHI_MAIN, "display"),
        os.path.join(XIAOZHI_MAIN, "boards", "common"),
    ] + relay_esp_stubs.INCLUDES
    mqtt_stub = ["-I", os.path.join(STUBS, relay_esp_stubs.MQTT_INCLUDE)]
    objdir = os.path.join(OUT, "esp_check_obj")
    os.makedirs(objdir, exist_ok=True)
    # zig does not handle -fsyntax-only well: compile to throwaway objects for a
    # POSIX target (newlib on the ESP32 is POSIX-like: localtime_r, etc.).
    base = [sys.executable, "-m", "ziglang", "c++", "-target", "x86_64-linux-gnu",
            "-std=gnu++23", "-c", "-fno-exceptions", "-fno-rtti",
            "-Wall", "-Wextra", "-Wno-unused-parameter", "-Werror=format",
            "-Wno-c99-designator", "-Wno-gnu-anonymous-struct", "-Wno-nested-anon-types",
            "-Wno-address-of-temporary", "-Wno-missing-field-initializers",
            "-DCONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75=1"]
    for inc in includes:
        base += ["-I", inc]
    failed = 0
    for name, flags, sources, with_mqtt in relay_esp_stubs.extra_variants(STUBS):
        print(f"== {name}")
        for src in sources:
            obj = os.path.join(objdir, "relay_variant.o")
            rc = subprocess.run(base + (mqtt_stub if with_mqtt else []) + flags + [src, "-o", obj]).returncode
            print(f"  {'OK   ' if rc == 0 else 'FALLO'} {os.path.relpath(src, CLAWDIN)}")
            failed += rc != 0
    base += mqtt_stub
    for variant, extra in (("con LVGL (estilo por defecto)", []),
                           ("sin LVGL (CONFIG_USE_EMOTE_MESSAGE_STYLE)",
                            ["-DCONFIG_USE_EMOTE_MESSAGE_STYLE=1"])):
        print(f"== {variant}")
        for src in TARGETS:
            obj = os.path.join(objdir, os.path.splitext(os.path.basename(src))[0] + ".o")
            rc = subprocess.run(base + extra + [src, "-o", obj]).returncode
            name = os.path.relpath(src, CLAWDIN)
            print(f"  {'OK   ' if rc == 0 else 'FALLO'} {name}")
            failed += rc != 0
    print("Todo compila (solo sintaxis y tipos)." if failed == 0 else f"{failed} fallas.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
