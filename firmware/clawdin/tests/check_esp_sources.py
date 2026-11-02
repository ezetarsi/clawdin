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
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NOT_FOUND 0x105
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
#include <stdint.h>
#include "esp_err.h"
[[noreturn]] void esp_system_abort(const char* details);
void esp_restart(void);
uint32_t esp_get_free_heap_size(void);
""",
    "esp_heap_caps.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_8BIT (1 << 2)
#define MALLOC_CAP_DMA (1 << 3)
#define MALLOC_CAP_SPIRAM (1 << 10)
#define MALLOC_CAP_INTERNAL (1 << 11)
#define MALLOC_CAP_DEFAULT (1 << 12)
void* heap_caps_malloc(size_t size, uint32_t caps);
void heap_caps_free(void* ptr);
size_t heap_caps_get_free_size(uint32_t caps);
size_t heap_caps_get_largest_free_block(uint32_t caps);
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
TaskHandle_t xTaskGetHandle(const char* name);
UBaseType_t uxTaskGetStackHighWaterMark(TaskHandle_t task);
""",
    "freertos/semphr.h": """#pragma once
#include "FreeRTOS.h"
typedef struct QueueDefinition* SemaphoreHandle_t;
SemaphoreHandle_t xSemaphoreCreateRecursiveMutex(void);
BaseType_t xSemaphoreTakeRecursive(SemaphoreHandle_t sem, TickType_t ticks);
BaseType_t xSemaphoreGiveRecursive(SemaphoreHandle_t sem);
void vSemaphoreDelete(SemaphoreHandle_t sem);
SemaphoreHandle_t xSemaphoreCreateBinary(void);
BaseType_t xSemaphoreTake(SemaphoreHandle_t sem, TickType_t ticks);
BaseType_t xSemaphoreGive(SemaphoreHandle_t sem);
""",
    "freertos/event_groups.h": """#pragma once
typedef struct EventGroupDef_t* EventGroupHandle_t;
""",
    "freertos/queue.h": """#pragma once
#include "FreeRTOS.h"
typedef struct QueueDefinition* QueueHandle_t;
QueueHandle_t xQueueCreate(UBaseType_t length, UBaseType_t item_size);
BaseType_t xQueueSend(QueueHandle_t queue, const void* item, TickType_t ticks);
BaseType_t xQueueReceive(QueueHandle_t queue, void* item, TickType_t ticks);
""",
    # La config de ESP-IDF: con Bluetooth y NimBLE, como el config.json de las
    # placas. -DCLAWDIN_STUB_WITHOUT_BT prueba el firmware sin BLE.
    "sdkconfig.h": """#pragma once
#define CONFIG_OTA_URL "https://clawdin.example.com/xiaozhi/ota/"
#ifndef CLAWDIN_STUB_WITHOUT_BT
#define CONFIG_BT_ENABLED 1
#define CONFIG_BT_NIMBLE_ENABLED 1
#endif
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
    "esp_app_desc.h": """#pragma once
#include <stdint.h>
typedef struct {
    uint32_t magic_word;
    uint32_t secure_version;
    uint32_t reserv1[2];
    char version[32];
    char project_name[32];
    char time[16];
    char date[16];
    char idf_ver[32];
    uint8_t app_elf_sha256[32];
} esp_app_desc_t;
const esp_app_desc_t* esp_app_get_description(void);
""",
    # esp_http_client de ESP-IDF 5.x (el long-poll del Studio, sync/studio_sync_esp.cc).
    "esp_http_client.h": """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
typedef struct esp_http_client* esp_http_client_handle_t;
typedef enum { HTTP_METHOD_GET = 0, HTTP_METHOD_POST } esp_http_client_method_t;
typedef enum {
    HTTP_EVENT_ERROR = 0, HTTP_EVENT_ON_CONNECTED, HTTP_EVENT_HEADERS_SENT, HTTP_EVENT_ON_HEADER,
    HTTP_EVENT_ON_DATA, HTTP_EVENT_ON_FINISH, HTTP_EVENT_DISCONNECTED, HTTP_EVENT_REDIRECT
} esp_http_client_event_id_t;
typedef struct esp_http_client_event {
    esp_http_client_event_id_t event_id;
    esp_http_client_handle_t client;
    void* data;
    int data_len;
    void* user_data;
    char* header_key;
    char* header_value;
} esp_http_client_event_t;
typedef esp_err_t (*http_event_handle_cb)(esp_http_client_event_t* evt);
typedef struct {
    const char* url;
    int timeout_ms;
    bool disable_auto_redirect;
    http_event_handle_cb event_handler;
    int buffer_size;
    int buffer_size_tx;
    void* user_data;
    bool keep_alive_enable;
    esp_err_t (*crt_bundle_attach)(void* conf);
} esp_http_client_config_t;
esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t* config);
esp_err_t esp_http_client_perform(esp_http_client_handle_t client);
esp_err_t esp_http_client_set_url(esp_http_client_handle_t client, const char* url);
esp_err_t esp_http_client_set_method(esp_http_client_handle_t client, esp_http_client_method_t method);
esp_err_t esp_http_client_set_header(esp_http_client_handle_t client, const char* key, const char* value);
esp_err_t esp_http_client_set_post_field(esp_http_client_handle_t client, const char* data, int len);
esp_err_t esp_http_client_set_timeout_ms(esp_http_client_handle_t client, int timeout_ms);
int esp_http_client_get_status_code(esp_http_client_handle_t client);
esp_err_t esp_http_client_cleanup(esp_http_client_handle_t client);
""",
    # esp-wifi-connect (78/esp-wifi-connect 3.x): las redes guardadas en NVS.
    "ssid_manager.h": """#pragma once
#include <string>
#include <vector>
struct SsidItem {
    std::string ssid;
    std::string password;
};
class SsidManager {
public:
    static SsidManager& GetInstance();
    void AddSsid(const std::string& ssid, const std::string& password);
    void RemoveSsid(int index);
    void SetDefaultSsid(int index);
    void Clear();
    const std::vector<SsidItem>& GetSsidList();
};
""",
    "mbedtls/base64.h": """#pragma once
#include <stddef.h>
int mbedtls_base64_encode(unsigned char* dst, size_t dlen, size_t* olen, const unsigned char* src,
                          size_t slen);
""",
    # ---- NimBLE (esp-nimble 139cada0, el de ESP-IDF v6.1): sólo lo que usa ble/buddy_ble.cc,
    # con los mismos nombres, tipos y orden de campos que los headers de verdad ----
    "nimble/ble.h": """#pragma once
#include <stdint.h>
typedef struct { uint8_t type; uint8_t val[6]; } ble_addr_t;
enum ble_error_codes { BLE_ERR_REM_USER_CONN_TERM = 0x13 };
""",
    "host/ble_uuid.h": """#pragma once
#include <stdint.h>
enum { BLE_UUID_TYPE_16 = 16, BLE_UUID_TYPE_32 = 32, BLE_UUID_TYPE_128 = 128 };
typedef struct { uint8_t type; } ble_uuid_t;
typedef struct { ble_uuid_t u; uint16_t value; } ble_uuid16_t;
typedef struct { ble_uuid_t u; uint32_t value; } ble_uuid32_t;
typedef struct { ble_uuid_t u; uint8_t value[16]; } ble_uuid128_t;
#define BLE_UUID128_INIT(uuid128...)    \\
    {                                   \\
        .u = {                          \\
            .type = BLE_UUID_TYPE_128,  \\
        },                              \\
        .value = { uuid128 },           \\
    }
""",
    "host/ble_hs.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "nimble/ble.h"
#include "host/ble_uuid.h"
#ifdef __cplusplus
extern "C" {
#endif
#define BLE_HS_FOREVER INT32_MAX
#define BLE_HS_CONN_HANDLE_NONE 0xffff
#define BLE_HS_EALREADY 2
#define BLE_HS_ENOMEM 6
#define BLE_ATT_ERR_INSUFFICIENT_AUTHEN 0x05
#define BLE_ATT_ERR_UNLIKELY 0x0e
#define BLE_ATT_ERR_INSUFFICIENT_RES 0x11
struct os_mbuf;
/* os_mbuf.h: OS_MBUF_PKTLEN lee el header del paquete; acá alcanza con el tipo. */
uint16_t clawdin_stub_os_mbuf_pktlen(const struct os_mbuf* om);
#define OS_MBUF_PKTLEN(__om) clawdin_stub_os_mbuf_pktlen(__om)
int os_mbuf_copydata(const struct os_mbuf* m, int off, int len, void* dst);
struct os_mbuf* ble_hs_mbuf_from_flat(const void* buf, uint16_t len);
int ble_hs_mbuf_to_flat(const struct os_mbuf* om, void* flat, uint16_t max_len, uint16_t* out_copy_len);
/* ble_gatt.h */
#define BLE_GATT_ACCESS_OP_READ_CHR 0
#define BLE_GATT_ACCESS_OP_WRITE_CHR 1
#define BLE_GATT_CHR_F_READ 0x00000002
#define BLE_GATT_CHR_F_WRITE_NO_RSP 0x00000004
#define BLE_GATT_CHR_F_WRITE 0x00000008
#define BLE_GATT_CHR_F_NOTIFY 0x00000010
#define BLE_GATT_CHR_F_WRITE_ENC 0x00001000
#define BLE_GATT_CHR_F_WRITE_AUTHEN 0x00002000
#define BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC 0x00008000
#define BLE_GATT_CHR_F_NOTIFY_INDICATE_AUTHEN 0x00010000
#define BLE_GATT_SVC_TYPE_PRIMARY 1
struct ble_gatt_access_ctxt;
typedef int ble_gatt_access_fn(uint16_t conn_handle, uint16_t attr_handle,
                               struct ble_gatt_access_ctxt* ctxt, void* arg);
typedef uint32_t ble_gatt_chr_flags;
struct ble_gatt_dsc_def;
struct ble_gatt_cpfd;
struct ble_gatt_chr_def {
    const ble_uuid_t* uuid;
    ble_gatt_access_fn* access_cb;
    void* arg;
    struct ble_gatt_dsc_def* descriptors;
    ble_gatt_chr_flags flags;
    uint8_t min_key_size;
    uint16_t* val_handle;
    struct ble_gatt_cpfd* cpfd;
};
struct ble_gatt_svc_def {
    uint8_t type;
    const ble_uuid_t* uuid;
    const struct ble_gatt_svc_def** includes;
    const struct ble_gatt_chr_def* characteristics;
};
struct ble_gatt_access_ctxt {
    uint8_t op;
    struct os_mbuf* om;
    union { const struct ble_gatt_chr_def* chr; const struct ble_gatt_dsc_def* dsc; };
};
int ble_gatts_count_cfg(const struct ble_gatt_svc_def* defs);
int ble_gatts_add_svcs(const struct ble_gatt_svc_def* svcs);
int ble_gatts_notify_custom(uint16_t conn_handle, uint16_t att_handle, struct os_mbuf* om);
/* ble_sm.h */
#define BLE_SM_PAIR_KEY_DIST_ENC 0x01
#define BLE_SM_PAIR_KEY_DIST_ID 0x02
#define BLE_SM_IO_CAP_DISP_ONLY 0x00
#define BLE_SM_IOACT_DISP 3
struct ble_sm_sc_oob_data;
struct ble_sm_io {
    uint8_t action;
    union {
        uint32_t passkey;
        uint8_t oob[16];
        uint8_t numcmp_accept;
        struct { struct ble_sm_sc_oob_data* local; struct ble_sm_sc_oob_data* remote; } oob_sc_data;
    };
};
int ble_sm_inject_io(uint16_t conn_handle, struct ble_sm_io* pkey);
/* ble_gap.h */
#define BLE_GAP_EVENT_CONNECT 0
#define BLE_GAP_EVENT_DISCONNECT 1
#define BLE_GAP_EVENT_ADV_COMPLETE 9
#define BLE_GAP_EVENT_ENC_CHANGE 10
#define BLE_GAP_EVENT_PASSKEY_ACTION 11
#define BLE_GAP_EVENT_SUBSCRIBE 14
#define BLE_GAP_EVENT_MTU 15
#define BLE_GAP_EVENT_REPEAT_PAIRING 17
#define BLE_GAP_REPEAT_PAIRING_RETRY 1
#define BLE_GAP_REPEAT_PAIRING_IGNORE 2
#define BLE_GAP_CONN_MODE_UND 2
#define BLE_GAP_DISC_MODE_GEN 2
struct ble_gap_sec_state {
    unsigned encrypted : 1;
    unsigned authenticated : 1;
    unsigned bonded : 1;
    unsigned key_size : 5;
    unsigned authorize : 1;
};
struct ble_gap_adv_params {
    uint8_t conn_mode;
    uint8_t disc_mode;
    uint16_t itvl_min;
    uint16_t itvl_max;
    uint8_t channel_map;
    uint8_t filter_policy;
    uint8_t high_duty_cycle : 1;
};
struct ble_gap_conn_desc {
    struct ble_gap_sec_state sec_state;
    ble_addr_t our_id_addr;
    ble_addr_t peer_id_addr;
    ble_addr_t our_ota_addr;
    ble_addr_t peer_ota_addr;
    uint16_t conn_handle;
    uint16_t conn_itvl;
    uint16_t conn_latency;
    uint16_t supervision_timeout;
    uint8_t role;
    uint8_t master_clock_accuracy;
};
struct ble_gap_passkey_params { uint8_t action; uint32_t numcmp; };
struct ble_gap_repeat_pairing {
    uint16_t conn_handle;
    uint8_t cur_key_size;
    uint8_t cur_authenticated : 1;
    uint8_t cur_sc : 1;
    uint8_t new_key_size;
    uint8_t new_authenticated : 1;
    uint8_t new_sc : 1;
    uint8_t new_bonding : 1;
};
struct ble_gap_event {
    uint8_t type;
    union {
        struct { int status; uint16_t conn_handle; } connect;
        struct { int reason; struct ble_gap_conn_desc conn; } disconnect;
        struct { int reason; } adv_complete;
        struct { int status; uint16_t conn_handle; } enc_change;
        struct { struct ble_gap_passkey_params params; uint16_t conn_handle; } passkey;
        struct {
            uint16_t conn_handle;
            uint16_t attr_handle;
            uint8_t reason;
            uint8_t prev_notify : 1;
            uint8_t cur_notify : 1;
            uint8_t prev_indicate : 1;
            uint8_t cur_indicate : 1;
        } subscribe;
        struct { uint16_t conn_handle; uint16_t channel_id; uint16_t value; } mtu;
        struct ble_gap_repeat_pairing repeat_pairing;
    };
};
typedef int ble_gap_event_fn(struct ble_gap_event* event, void* arg);
struct ble_hs_adv_fields;
int ble_gap_conn_find(uint16_t handle, struct ble_gap_conn_desc* out_desc);
int ble_gap_adv_start(uint8_t own_addr_type, const ble_addr_t* direct_addr, int32_t duration_ms,
                      const struct ble_gap_adv_params* adv_params, ble_gap_event_fn* cb, void* cb_arg);
int ble_gap_adv_set_fields(const struct ble_hs_adv_fields* rsp_fields);
int ble_gap_adv_rsp_set_fields(const struct ble_hs_adv_fields* rsp_fields);
int ble_gap_terminate(uint16_t conn_handle, uint8_t hci_reason);
int ble_gap_security_initiate(uint16_t conn_handle);
struct ble_gap_upd_params {
    uint16_t itvl_min;
    uint16_t itvl_max;
    uint16_t latency;
    uint16_t supervision_timeout;
    uint16_t min_ce_len;
    uint16_t max_ce_len;
};
int ble_gap_update_params(uint16_t conn_handle, const struct ble_gap_upd_params* params);
/* ble_hs_adv.h (los primeros campos, en el mismo orden) */
#define BLE_HS_ADV_F_DISC_GEN 0x02
#define BLE_HS_ADV_F_BREDR_UNSUP 0x04
#define BLE_HS_ADV_TX_PWR_LVL_AUTO (-128)
struct ble_hs_adv_fields {
    uint8_t flags;
    const ble_uuid16_t* uuids16;
    uint8_t num_uuids16;
    unsigned uuids16_is_complete : 1;
    const ble_uuid32_t* uuids32;
    uint8_t num_uuids32;
    unsigned uuids32_is_complete : 1;
    const ble_uuid128_t* uuids128;
    uint8_t num_uuids128;
    unsigned uuids128_is_complete : 1;
    const uint8_t* name;
    uint8_t name_len;
    unsigned name_is_complete : 1;
    int8_t tx_pwr_lvl;
    unsigned tx_pwr_lvl_is_present : 1;
};
/* ble_store.h */
struct ble_store_status_event;
typedef int ble_store_status_fn(struct ble_store_status_event* event, void* arg);
int ble_store_clear(void);
int ble_store_util_status_rr(struct ble_store_status_event* event, void* arg);
int ble_store_util_delete_peer(const ble_addr_t* peer_id_addr);
/* ble_hs_id.h */
int ble_hs_id_infer_auto(int privacy, uint8_t* out_addr_type);
/* ble_hs.h (los campos que se usan; el struct real tiene más) */
typedef void ble_hs_reset_fn(int reason);
typedef void ble_hs_sync_fn(void);
struct ble_hs_cfg {
    void* gatts_register_cb;
    void* gatts_register_arg;
    uint8_t sm_io_cap;
    unsigned sm_oob_data_flag : 1;
    unsigned sm_bonding : 1;
    unsigned sm_mitm : 1;
    unsigned sm_sc : 1;
    unsigned sm_sc_only : 1;
    uint8_t sm_sec_lvl;
    unsigned sm_keypress : 1;
    uint8_t eatt;
    uint8_t sm_our_key_dist;
    uint8_t sm_their_key_dist;
    uint8_t gatt_use_cache;
    ble_hs_reset_fn* reset_cb;
    ble_hs_sync_fn* sync_cb;
    ble_store_status_fn* store_status_cb;
    void* store_status_arg;
};
extern struct ble_hs_cfg ble_hs_cfg;
#ifdef __cplusplus
}
#endif
""",
    "host/util/util.h": """#pragma once
#ifdef __cplusplus
extern "C" {
#endif
int ble_hs_util_ensure_addr(int prefer_random);
#ifdef __cplusplus
}
#endif
""",
    "nimble/nimble_port.h": """#pragma once
#include "esp_err.h"
#ifdef __cplusplus
extern "C" {
#endif
esp_err_t nimble_port_init(void);
esp_err_t nimble_port_deinit(void);
void nimble_port_run(void);
int nimble_port_stop(void);
#ifdef __cplusplus
}
#endif
""",
    "nimble/nimble_port_freertos.h": """#pragma once
#include "freertos/task.h"
#ifdef __cplusplus
extern "C" {
#endif
void nimble_port_freertos_init(TaskFunction_t host_task_fn);
void nimble_port_freertos_deinit(void);
#ifdef __cplusplus
}
#endif
""",
    "services/gap/ble_svc_gap.h": """#pragma once
#ifdef __cplusplus
extern "C" {
#endif
void ble_svc_gap_init(void);
int ble_svc_gap_device_name_set(const char* name);
#ifdef __cplusplus
}
#endif
""",
    "services/gatt/ble_svc_gatt.h": """#pragma once
#ifdef __cplusplus
extern "C" {
#endif
void ble_svc_gatt_init(void);
#ifdef __cplusplus
}
#endif
""",
    # ---- xiaozhi stubs (only what Clawdin uses, signatures copied from the real headers) ----
    "application.h": """#pragma once
#include <functional>
#include <string>
#include <string_view>
#include "device_state.h"
// audio/audio_service.h de xiaozhi: sólo lo que mira la capa BLE.
class AudioService {
public:
    bool IsWakeWordRunning() const;
    bool IsAudioProcessorRunning() const;
};
class Application {
public:
    static Application& GetInstance();
    DeviceState GetDeviceState() const;
    AudioService& GetAudioService();
    void Schedule(std::function<void()>&& callback);
    void ToggleChatState();
    void PlaySound(const std::string_view& sound);
    void Reboot();
    bool UpgradeFirmware(const std::string& url, const std::string& version = "");
};
""",
    # main/ota.h de xiaozhi (incluye network_error.h, de un componente): sólo lo
    # que usa el sync del Studio para buscar una actualización sin reiniciar.
    "ota.h": """#pragma once
#include <expected>
#include <string>
struct NetworkError {};
class Ota {
public:
    Ota();
    ~Ota();
    std::expected<void, NetworkError> CheckVersion();
    bool HasNewVersion();
    const std::string& GetFirmwareVersion() const;
    const std::string& GetFirmwareUrl() const;
};
""",
    # main/assets/lang_config.h lo genera scripts/gen_lang.py al compilar; los
    # sonidos de assets/common (popup.ogg) están en todos los idiomas.
    "assets/lang_config.h": """#pragma once
#include <string_view>
namespace Lang {
    namespace Sounds {
        extern const char ogg_popup_start[] asm("_binary_popup_ogg_start");
        extern const char ogg_popup_end[] asm("_binary_popup_ogg_end");
        static const std::string_view OGG_POPUP {
        static_cast<const char*>(ogg_popup_start),
        static_cast<size_t>(ogg_popup_end - ogg_popup_start)
        };
    }
}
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
    virtual std::string GetUuid() { return uuid_; }
    virtual std::string GetDeviceStatusJson() = 0;
    virtual void SetPowerSaveLevel(PowerSaveLevel level) = 0;
protected:
    std::string uuid_;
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
    virtual std::string GetDeviceStatusJson() override;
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
    os.path.join(CLAWDIN, "game", "snake_game.cc"),
    os.path.join(CLAWDIN, "game", "voice_commands.cc"),
    os.path.join(CLAWDIN, "sync", "studio_sync_protocol.cc"),
    os.path.join(CLAWDIN, "sync", "device_settings.cc"),
    os.path.join(CLAWDIN, "sync", "studio_sync_esp.cc"),
    os.path.join(CLAWDIN, "ble", "json_lite.cc"),
    os.path.join(CLAWDIN, "ble", "line_assembler.cc"),
    os.path.join(CLAWDIN, "ble", "buddy_protocol.cc"),
    os.path.join(CLAWDIN, "ble", "pairing_overlay.cc"),
    os.path.join(CLAWDIN, "ble", "buddy_ble.cc"),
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
    # Line by line: the compiler's warnings (stderr) land next to the file they
    # belong to, and the log ends with the summary.
    sys.stdout.reconfigure(line_buffering=True)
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
        os.path.join(CLAWDIN, "ble"),
        os.path.join(CLAWDIN, "game"),
        os.path.join(CLAWDIN, "sync"),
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
            "-DCONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75=1",
            # main/CMakeLists.txt de xiaozhi la define para el componente main.
            '-DBOARD_NAME="clawdin-amoled-1.75"']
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
    # La capa BLE y la placa en un firmware sin Bluetooth (sdkconfig sin NimBLE).
    print("== sin Bluetooth (CONFIG_BT_NIMBLE_ENABLED apagado)")
    for src in (os.path.join(CLAWDIN, "ble", "buddy_ble.cc"),
                os.path.join(CLAWDIN, "boards", "clawdin-amoled-1.75", "clawdin_amoled_1_75.cc")):
        obj = os.path.join(objdir, "sin_bt_" + os.path.splitext(os.path.basename(src))[0] + ".o")
        rc = subprocess.run(base + ["-DCLAWDIN_STUB_WITHOUT_BT=1", src, "-o", obj]).returncode
        print(f"  {'OK   ' if rc == 0 else 'FALLO'} {os.path.relpath(src, CLAWDIN)}")
        failed += rc != 0
    print("Todo compila (solo sintaxis y tipos)." if failed == 0 else f"{failed} fallas.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
