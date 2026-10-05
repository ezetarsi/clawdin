"""Stubs de ESP-IDF para chequear el relay (firmware/clawdin/relay) en fw-esp.

check_esp_sources.py los suma a los suyos: esp-mqtt (mqtt_client.h, la API de
ESP-IDF 5.x/6.x: config anidada, eventos, enqueue y subscribe_single), PSA
crypto (HMAC), el bundle de certificados, esp_console (REPL por UART o por
USB-Serial-JTAG), NVS, esp_netif y una cola de FreeRTOS. Firmas copiadas de
los headers de ESP-IDF hasta donde las conocemos; no prueba que enlace.

Las APIs de la REPL llevan los mismos #if que en ESP-IDF 6.1: la de
USB-Serial-JTAG sólo existe con CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG (la consola
primaria; como secundaria es sólo de salida) y la de UART sólo con
CONFIG_ESP_CONSOLE_UART_DEFAULT o _CUSTOM. Con la consola de la placa el relay
no usa la REPL: instala el driver de USB-Serial-JTAG (driver/usb_serial_jtag.h
y driver/usb_serial_jtag_vfs.h, en la carpeta aparte USJ_INCLUDE) y lee con su
tarea; sin esos headers vuelve a la REPL de ESP-IDF (esp_console_new_repl_stdio
desde 6.1, la de USB-Serial-JTAG antes). Por eso relay_esp.cc se compila
además con la consola de la placa (con y sin los headers del driver, y con
ESP-IDF 5.5), con la de fábrica de ESP-IDF en el S3 (UART0 primaria +
USB-Serial-JTAG secundaria) y sin mqtt_client.h (el plan B). La compilación de
siempre no define ninguna consola (sin REPL).
"""

from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
CLAWDIN = os.path.dirname(HERE)

FILES = {
    "esp_random.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
uint32_t esp_random(void);
void esp_fill_random(void* buf, size_t len);
""",
    "esp_event.h": """#pragma once
#include <stdint.h>
#include "esp_err.h"
typedef const char* esp_event_base_t;
typedef void (*esp_event_handler_t)(void* event_handler_arg, esp_event_base_t event_base,
                                    int32_t event_id, void* event_data);
""",
    "esp_crt_bundle.h": """#pragma once
#include "esp_err.h"
esp_err_t esp_crt_bundle_attach(void* conf);
""",
    "mqtt/mqtt_client.h": """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "esp_event.h"
typedef struct esp_mqtt_client* esp_mqtt_client_handle_t;
typedef enum esp_mqtt_event_id_t {
    MQTT_EVENT_ANY = -1,
    MQTT_EVENT_ERROR = 0,
    MQTT_EVENT_CONNECTED,
    MQTT_EVENT_DISCONNECTED,
    MQTT_EVENT_SUBSCRIBED,
    MQTT_EVENT_UNSUBSCRIBED,
    MQTT_EVENT_PUBLISHED,
    MQTT_EVENT_DATA,
    MQTT_EVENT_BEFORE_CONNECT,
    MQTT_EVENT_DELETED,
    MQTT_USER_EVENT,
} esp_mqtt_event_id_t;
typedef enum esp_mqtt_transport_t {
    MQTT_TRANSPORT_UNKNOWN = 0x0,
    MQTT_TRANSPORT_OVER_TCP,
    MQTT_TRANSPORT_OVER_SSL,
    MQTT_TRANSPORT_OVER_WS,
    MQTT_TRANSPORT_OVER_WSS
} esp_mqtt_transport_t;
typedef enum esp_mqtt_protocol_ver_t {
    MQTT_PROTOCOL_UNDEFINED = 0,
    MQTT_PROTOCOL_V_3_1,
    MQTT_PROTOCOL_V_3_1_1,
    MQTT_PROTOCOL_V_5,
} esp_mqtt_protocol_ver_t;
typedef struct esp_mqtt_error_codes esp_mqtt_error_codes_t;
typedef struct esp_mqtt_event_t {
    esp_mqtt_event_id_t event_id;
    esp_mqtt_client_handle_t client;
    char* data;
    int data_len;
    int total_data_len;
    int current_data_offset;
    char* topic;
    int topic_len;
    int msg_id;
    int session_present;
    esp_mqtt_error_codes_t* error_handle;
    bool retain;
    int qos;
    bool dup;
    esp_mqtt_protocol_ver_t protocol_ver;
} esp_mqtt_event_t;
typedef esp_mqtt_event_t* esp_mqtt_event_handle_t;
typedef struct esp_mqtt_client_config_t {
    struct broker_t {
        struct address_t {
            const char* uri;
            const char* hostname;
            esp_mqtt_transport_t transport;
            const char* path;
            uint32_t port;
        } address;
        struct verification_t {
            bool use_global_ca_store;
            esp_err_t (*crt_bundle_attach)(void* conf);
            const char* certificate;
            size_t certificate_len;
            const void* psk_hint_key;
            bool skip_cert_common_name_check;
            const char** alpn_protos;
            const char* common_name;
        } verification;
    } broker;
    struct credentials_t {
        const char* username;
        const char* client_id;
        bool set_null_client_id;
        struct authentication_t {
            const char* password;
            const char* certificate;
            size_t certificate_len;
            const char* key;
            size_t key_len;
            const char* key_password;
            int key_password_len;
            bool use_secure_element;
            void* ds_data;
        } authentication;
    } credentials;
    struct session_t {
        struct last_will_t {
            const char* topic;
            const char* msg;
            int msg_len;
            int qos;
            int retain;
        } last_will;
        bool disable_clean_session;
        int keepalive;
        bool disable_keepalive;
        esp_mqtt_protocol_ver_t protocol_ver;
        int message_retransmit_timeout;
    } session;
    struct network_t {
        int reconnect_timeout_ms;
        int timeout_ms;
        int refresh_connection_after_ms;
        bool disable_auto_reconnect;
        void* transport;
        void* if_name;
    } network;
    struct task_t {
        int priority;
        int stack_size;
    } task;
    struct buffer_t {
        int size;
        int out_size;
    } buffer;
    struct outbox_config_t {
        uint64_t limit;
    } outbox;
} esp_mqtt_client_config_t;
esp_mqtt_client_handle_t esp_mqtt_client_init(const esp_mqtt_client_config_t* config);
esp_err_t esp_mqtt_client_start(esp_mqtt_client_handle_t client);
esp_err_t esp_mqtt_client_stop(esp_mqtt_client_handle_t client);
int esp_mqtt_client_subscribe_single(esp_mqtt_client_handle_t client, const char* topic, int qos);
int esp_mqtt_client_enqueue(esp_mqtt_client_handle_t client, const char* topic, const char* data, int len,
                            int qos, int retain, bool store);
esp_err_t esp_mqtt_client_register_event(esp_mqtt_client_handle_t client, esp_mqtt_event_id_t event,
                                         esp_event_handler_t event_handler, void* event_handler_arg);
""",
    "psa/crypto.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
typedef int32_t psa_status_t;
typedef uint32_t psa_key_id_t;
typedef uint32_t psa_algorithm_t;
typedef uint16_t psa_key_type_t;
typedef uint32_t psa_key_usage_t;
typedef struct psa_key_attributes_s { uint32_t opaque[8]; } psa_key_attributes_t;
#define PSA_SUCCESS ((psa_status_t)0)
#define PSA_KEY_ATTRIBUTES_INIT {{0}}
#define PSA_KEY_USAGE_SIGN_MESSAGE ((psa_key_usage_t)0x00000400)
#define PSA_KEY_USAGE_ENCRYPT ((psa_key_usage_t)0x00000100)
#define PSA_KEY_USAGE_DECRYPT ((psa_key_usage_t)0x00000200)
#define PSA_ALG_SHA_256 ((psa_algorithm_t)0x02000009)
#define PSA_ALG_HMAC(hash_alg) ((psa_algorithm_t)(0x03800000 | ((hash_alg) & 0x000000ff)))
#define PSA_ALG_CTR ((psa_algorithm_t)0x04c01000)
#define PSA_KEY_TYPE_HMAC ((psa_key_type_t)0x1100)
#define PSA_KEY_TYPE_AES ((psa_key_type_t)0x2400)
#define PSA_KEY_ID_NULL ((psa_key_id_t)0)
psa_status_t psa_crypto_init(void);
void psa_set_key_usage_flags(psa_key_attributes_t* attributes, psa_key_usage_t usage_flags);
void psa_set_key_algorithm(psa_key_attributes_t* attributes, psa_algorithm_t alg);
void psa_set_key_type(psa_key_attributes_t* attributes, psa_key_type_t type);
void psa_set_key_bits(psa_key_attributes_t* attributes, size_t bits);
void psa_reset_key_attributes(psa_key_attributes_t* attributes);
psa_status_t psa_import_key(const psa_key_attributes_t* attributes, const uint8_t* data, size_t data_length,
                            psa_key_id_t* key);
psa_status_t psa_destroy_key(psa_key_id_t key);
psa_status_t psa_mac_compute(psa_key_id_t key, psa_algorithm_t alg, const uint8_t* input, size_t input_length,
                             uint8_t* mac, size_t mac_size, size_t* mac_length);
""",
    "esp_idf_version.h": """#pragma once
#define ESP_IDF_VERSION_VAL(major, minor, patch) (((major) << 16) | ((minor) << 8) | (patch))
#ifdef CLAWDIN_STUB_IDF_5_5
#define ESP_IDF_VERSION ESP_IDF_VERSION_VAL(5, 5, 0)
#else
#define ESP_IDF_VERSION ESP_IDF_VERSION_VAL(6, 1, 0)
#endif
""",
    "usj/driver/usb_serial_jtag.h": """#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
typedef struct {
    uint32_t tx_buffer_size;
    uint32_t rx_buffer_size;
} usb_serial_jtag_driver_config_t;
esp_err_t usb_serial_jtag_driver_install(usb_serial_jtag_driver_config_t* usb_serial_jtag_config);
int usb_serial_jtag_read_bytes(void* buf, uint32_t length, uint32_t ticks_to_wait);
int usb_serial_jtag_write_bytes(const void* src, size_t size, uint32_t ticks_to_wait);
esp_err_t usb_serial_jtag_wait_tx_done(uint32_t ticks_to_wait);
esp_err_t usb_serial_jtag_driver_uninstall(void);
bool usb_serial_jtag_is_connected(void);
bool usb_serial_jtag_is_driver_installed(void);
""",
    "usj/driver/usb_serial_jtag_vfs.h": """#pragma once
#include "esp_err.h"
esp_err_t usb_serial_jtag_vfs_register(void);
void usb_serial_jtag_vfs_use_driver(void);
void usb_serial_jtag_vfs_use_nonblocking(void);
""",
    "esp_console.h": """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "esp_heap_caps.h"
typedef struct {
    size_t max_cmdline_length;
    size_t max_cmdline_args;
    uint32_t heap_alloc_caps;
    int hint_color;
    int hint_bold;
} esp_console_config_t;
#define ESP_CONSOLE_CONFIG_DEFAULT() \\
    { .max_cmdline_length = 256, .max_cmdline_args = 32, .heap_alloc_caps = MALLOC_CAP_DEFAULT, \\
      .hint_color = 39, .hint_bold = 0 }
esp_err_t esp_console_init(const esp_console_config_t* config);
esp_err_t esp_console_run(const char* cmdline, int* cmd_ret);
typedef int (*esp_console_cmd_func_t)(int argc, char** argv);
typedef int (*esp_console_cmd_func_with_context_t)(void* context, int argc, char** argv);
typedef struct {
    const char* command;
    const char* help;
    const char* hint;
    esp_console_cmd_func_t func;
    void* argtable;
    esp_console_cmd_func_with_context_t func_w_context;
    void* context;
} esp_console_cmd_t;
esp_err_t esp_console_cmd_register(const esp_console_cmd_t* cmd);
typedef struct esp_console_repl_s esp_console_repl_t;
struct esp_console_repl_s { esp_err_t (*del)(esp_console_repl_t* repl); };
typedef struct {
    uint32_t max_history_len;
    const char* history_save_path;
    uint32_t task_stack_size;
    uint32_t task_priority;
    int task_core_id;
    const char* prompt;
    size_t max_cmdline_length;
} esp_console_repl_config_t;
#define ESP_CONSOLE_REPL_CONFIG_DEFAULT() \\
    { .max_history_len = 32, .history_save_path = NULL, .task_stack_size = 4096, .task_priority = 2, \\
      .task_core_id = 0x7FFFFFFF, .prompt = NULL, .max_cmdline_length = 0 }
typedef struct {
    int channel;
    int baud_rate;
    int tx_gpio_num;
    int rx_gpio_num;
} esp_console_dev_uart_config_t;
#define ESP_CONSOLE_DEV_UART_CONFIG_DEFAULT() \\
    { .channel = 0, .baud_rate = 115200, .tx_gpio_num = -1, .rx_gpio_num = -1 }
#if CONFIG_ESP_CONSOLE_UART_DEFAULT || CONFIG_ESP_CONSOLE_UART_CUSTOM
esp_err_t esp_console_new_repl_uart(const esp_console_dev_uart_config_t* dev_config,
                                    const esp_console_repl_config_t* repl_config, esp_console_repl_t** ret_repl);
#endif
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
typedef struct { int dummy; } esp_console_dev_usb_serial_jtag_config_t;
#define ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT() {}
esp_err_t esp_console_new_repl_usb_serial_jtag(const esp_console_dev_usb_serial_jtag_config_t* dev_config,
                                               const esp_console_repl_config_t* repl_config,
                                               esp_console_repl_t** ret_repl);
#endif
esp_err_t esp_console_new_repl_stdio(const esp_console_repl_config_t* repl_config, esp_console_repl_t** ret_repl);
esp_err_t esp_console_start_repl(esp_console_repl_t* repl);
""",
    "nvs.h": """#pragma once
#include <stddef.h>
#include "esp_err.h"
#include "nvs_flash.h"
#define ESP_ERR_NVS_BASE 0x1100
#define ESP_ERR_NVS_NOT_FOUND (ESP_ERR_NVS_BASE + 0x02)
typedef enum { NVS_READONLY, NVS_READWRITE } nvs_open_mode_t;
esp_err_t nvs_open(const char* namespace_name, nvs_open_mode_t open_mode, nvs_handle_t* out_handle);
esp_err_t nvs_get_str(nvs_handle_t handle, const char* key, char* out_value, size_t* length);
esp_err_t nvs_set_str(nvs_handle_t handle, const char* key, const char* value);
esp_err_t nvs_erase_key(nvs_handle_t handle, const char* key);
esp_err_t nvs_commit(nvs_handle_t handle);
void nvs_close(nvs_handle_t handle);
""",
    "esp_netif.h": """#pragma once
#include <stdint.h>
#include "esp_err.h"
typedef struct esp_netif_obj esp_netif_t;
typedef struct { uint32_t addr; } esp_ip4_addr_t;
typedef struct { esp_ip4_addr_t ip; esp_ip4_addr_t netmask; esp_ip4_addr_t gw; } esp_netif_ip_info_t;
esp_netif_t* esp_netif_get_handle_from_ifkey(const char* if_key);
esp_err_t esp_netif_get_ip_info(esp_netif_t* esp_netif, esp_netif_ip_info_t* ip_info);
""",
    "freertos/queue.h": """#pragma once
#include "FreeRTOS.h"
typedef struct QueueDefinition* QueueHandle_t;
QueueHandle_t xQueueCreate(UBaseType_t length, UBaseType_t item_size);
BaseType_t xQueueSend(QueueHandle_t queue, const void* item, TickType_t ticks);
BaseType_t xQueueReceive(QueueHandle_t queue, void* buffer, TickType_t ticks);
""",
}

# relay_esp.cc incluye <mqtt_client.h>: el stub vive en una carpeta aparte para
# poder compilar también sin él. Lo mismo los headers del driver de
# USB-Serial-JTAG (la consola propia del relay).
MQTT_INCLUDE = "mqtt"
USJ_INCLUDE = "usj"

TARGETS = [
    os.path.join(CLAWDIN, "relay", "relay_codec.cc"),
    os.path.join(CLAWDIN, "relay", "relay_protocol.cc"),
    os.path.join(CLAWDIN, "relay", "relay_core.cc"),
    os.path.join(CLAWDIN, "relay", "relay_config.cc"),
    os.path.join(CLAWDIN, "relay", "relay_buddy_adapter.cc"),
    os.path.join(CLAWDIN, "relay", "relay_esp.cc"),
]

INCLUDES = [os.path.join(CLAWDIN, "relay")]

GLUE = os.path.join(CLAWDIN, "relay", "relay_esp.cc")


def extra_variants(stubs_dir: str) -> list[tuple[str, list[str], list[str], bool]]:
    """(nombre, flags, fuentes, con el stub de esp-mqtt)."""
    usj = ["-I", os.path.join(stubs_dir, USJ_INCLUDE)]
    return [
        ("relay con la consola de la placa (USB-Serial-JTAG primaria, lector propio)",
         ["-DCONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=1"] + usj, [GLUE], True),
        ("relay con USB-Serial-JTAG primaria sin los headers del driver (REPL de ESP-IDF 6.1)",
         ["-DCONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=1"], [GLUE], True),
        ("relay con USB-Serial-JTAG primaria sin los headers del driver (REPL de ESP-IDF 5.5)",
         ["-DCONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=1", "-DCLAWDIN_STUB_IDF_5_5=1"], [GLUE], True),
        ("relay con la consola de fábrica del S3 (UART0 + USB-Serial-JTAG secundaria)",
         ["-DCONFIG_ESP_CONSOLE_UART_DEFAULT=1", "-DCONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG=1"], [GLUE], True),
        ("relay sin esp-mqtt (plan B)", ["-DCONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=1"] + usj, [GLUE], False),
    ]
