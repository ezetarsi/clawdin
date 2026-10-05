"""Que la capa BLE esté bien enchufada: UUIDs y nombre iguales en el firmware y en
el simulador, el Bluetooth prendido igual en las dos placas, las fuentes en el
build y en los tests, y lugar en la partición de la app."""

from __future__ import annotations

import csv
import json
import re

import pytest

import buddy_proto as bp
from conftest import REPO

CLAWDIN = REPO / "firmware" / "clawdin"
BLE_SRC = CLAWDIN / "ble"
BOARDS = ("clawdin-amoled-1.75", "clawdin-amoled-1.75c")
XIAOZHI = REPO / "third_party" / "xiaozhi-esp32"

# Una estimación de lo que pesaba la app de Clawdin antes del BLE (no sale de
# un build de este repo: la CI todavía no corrió) y lo que se le reserva a
# NimBLE (sólo periférico, SC, sin legacy) más la coexistencia con el WiFi.
# OJO: son constantes, no se mide nada; es sólo una cota para no quedarse sin
# lugar. El número de verdad sale de la primera compilación de main en GitHub
# Actions, con el BLE y el relay juntos (docs/ble.md, "En la primera
# compilación"); cuando exista, poné acá ese tamaño en vez de la suma.
APP_BYTES_BEFORE_BLE = 2_494_464
BLE_BUDGET_BYTES = 600 * 1024

REQUIRED_SDKCONFIG = {
    "CONFIG_BT_ENABLED=y",
    "CONFIG_BT_NIMBLE_ENABLED=y",
    "CONFIG_BT_NIMBLE_NVS_PERSIST=y",
    "CONFIG_BT_NIMBLE_SM_SC=y",
    "CONFIG_BT_NIMBLE_SM_LEGACY=n",
    "CONFIG_BT_NIMBLE_ROLE_PERIPHERAL=y",
    "CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL=y",
    "CONFIG_ESP_COEX_SW_COEXIST_ENABLE=y",
    # Una publicidad y una conexión: cada instancia de más son 828 bytes de
    # RAM interna del controlador.
    "CONFIG_BT_CTRL_BLE_MAX_ACT=2",
    # Coexistencia en el S3: el Bluetooth en el otro núcleo que el WiFi y
    # audio_input (núcleo 0), como recomienda la guía de ESP-IDF.
    "CONFIG_BT_CTRL_PINNED_TO_CORE_1=y",
    "CONFIG_BT_NIMBLE_PINNED_TO_CORE_1=y",
}
DEFAULT_ON = {"CONFIG_BT_NIMBLE_ROLE_PERIPHERAL=y"}  # ya viene así en ESP-IDF


def uuid_from_init(source: str, name: str) -> str:
    match = re.search(rf"{name}\s*=\s*BLE_UUID128_INIT\(([^)]*)\)", source)
    assert match, name
    values = [int(v, 16) for v in re.findall(r"0x([0-9a-fA-F]{2})", match.group(1))]
    assert len(values) == 16
    h = bytes(reversed(values)).hex()  # NimBLE los guarda al revés
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def board_bt_lines(board: str) -> list[str]:
    cfg = json.loads((CLAWDIN / "boards" / board / "config.json").read_text(encoding="utf-8"))
    (build,) = cfg["builds"]
    return [line for line in build["sdkconfig_append"] if line.startswith(("CONFIG_BT_", "CONFIG_ESP_COEX_"))]


def test_uuids_and_name_match_the_simulator():
    source = (BLE_SRC / "buddy_ble.cc").read_text(encoding="utf-8")
    assert uuid_from_init(source, "kNusService") == bp.NUS_SERVICE
    assert uuid_from_init(source, "kNusRx") == bp.NUS_RX
    assert uuid_from_init(source, "kNusTx") == bp.NUS_TX
    assert re.search(r'kDeviceName = "([^"]+)"', source).group(1) == bp.DEVICE_NAME == "Claude Clawdin"
    assert bp.DEVICE_NAME.startswith(bp.NAME_PREFIX)


def test_security_settings_in_the_glue():
    source = (BLE_SRC / "buddy_ble.cc").read_text(encoding="utf-8")
    for needle in ("BLE_SM_IO_CAP_DISP_ONLY", "sm_bonding = 1", "sm_mitm = 1", "sm_sc = 1", "sm_sc_only = 1",
                   "BLE_GATT_CHR_F_WRITE_ENC", "BLE_GATT_CHR_F_WRITE_AUTHEN", "BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC",
                   "BLE_GATT_CHR_F_NOTIFY_INDICATE_AUTHEN", "min_key_size = 16", "ble_store_clear"):
        assert needle in source, needle
    # Nada de leer: el aparato no expone nada que se pueda leer sin notificaciones.
    assert "BLE_GATT_CHR_F_READ" not in source.replace("BLE_GATT_CHR_F_READ_", "")


def test_both_boards_turn_on_the_same_bluetooth():
    lines = {board: board_bt_lines(board) for board in BOARDS}
    assert lines[BOARDS[0]] == lines[BOARDS[1]]
    present = set(lines[BOARDS[0]]) | DEFAULT_ON
    assert REQUIRED_SDKCONFIG <= present, REQUIRED_SDKCONFIG - present
    for board in BOARDS:
        cfg = (CLAWDIN / "boards" / board / "config.json").read_text(encoding="utf-8")
        assert "BLUFI" not in cfg  # BluFi usa el mismo stack: el WiFi se configura por el AP
        assert "CONFIG_PARTITION_TABLE" not in cfg


def test_blufi_is_off_by_default_in_xiaozhi():
    kconfig = XIAOZHI / "main" / "Kconfig.projbuild"
    if not kconfig.is_file():
        pytest.skip("falta third_party/xiaozhi-esp32")
    text = kconfig.read_text(encoding="utf-8")
    block = text[text.index("config USE_HOTSPOT_WIFI_PROVISIONING"):text.index("config USE_ESP_BLUFI_WIFI_PROVISIONING")]
    assert "default y" in block  # el hotspot es el método de fábrica
    blufi = text[text.index("config USE_ESP_BLUFI_WIFI_PROVISIONING"):]
    blufi = blufi[:blufi.index("endmenu")]
    assert "default y" not in blufi


def test_the_app_still_fits_in_the_ota_partition():
    defaults = XIAOZHI / "sdkconfig.defaults"
    if not defaults.is_file():
        pytest.skip("falta third_party/xiaozhi-esp32")
    table = re.search(r'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="([^"]+)"', defaults.read_text(encoding="utf-8")).group(1)
    rows = [r for r in csv.reader((XIAOZHI / table).read_text(encoding="utf-8").splitlines())
            if r and not r[0].lstrip().startswith("#")]
    sizes = {r[0].strip(): int(r[4].strip(), 0) for r in rows if len(r) >= 5 and r[1].strip() == "app"}
    assert set(sizes) == {"ota_0", "ota_1"}
    assert sizes["ota_0"] == sizes["ota_1"] == 0x3F0000
    margin = sizes["ota_0"] - (APP_BYTES_BEFORE_BLE + BLE_BUDGET_BYTES)
    assert margin > 512 * 1024, margin


def test_the_glue_waits_for_ram_and_keeps_bonds_safe():
    source = (BLE_SRC / "buddy_ble.cc").read_text(encoding="utf-8")
    start = source[source.index("void BuddyBleService::Start("):source.index("void BuddyBleService::WaitAndStartStack(")]
    # El constructor de la placa no prende el controlador: eso pasa en
    # clawdin_ble, después del audio y el WiFi, y sólo si sobra RAM interna.
    assert "nimble_port_init" not in start
    assert "heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)" in source
    assert "kMinInternalFreeToStart" in source
    # Volver a emparejar una compu conocida sólo en la ventana del arranque.
    assert "BLE_GAP_REPEAT_PAIRING_IGNORE" in source
    # Un pedazo que no entra en la cola deja un hueco (no se pega) y la PC
    # se entera si escribió con respuesta.
    assert "MarkLost" in source and "BLE_ATT_ERR_INSUFFICIENT_RES" in source
    assert "DrainRing" in source and "NotifyChunker" in source
    # "heap" del status: la RAM interna, no la PSRAM.
    assert "esp_get_free_heap_size" not in source


def test_ble_sources_are_built_tested_and_installed():
    portable = sorted(p.name for p in BLE_SRC.glob("*.cc") if p.name != "buddy_ble.cc")
    assert portable == ["buddy_protocol.cc", "json_lite.cc", "line_assembler.cc", "pairing_overlay.cc"]
    cmake = (CLAWDIN / "cmake" / "clawdin.cmake").read_text(encoding="utf-8")
    host = (CLAWDIN / "tests" / "run_host_tests.py").read_text(encoding="utf-8")
    esp = (CLAWDIN / "tests" / "check_esp_sources.py").read_text(encoding="utf-8")
    for name in portable + ["buddy_ble.cc"]:
        assert f"ble/{name}" in cmake, name
        assert f'"ble", "{name}"' in esp, name
    for name in portable:
        assert f'"ble", "{name}"' in host, name
    assert '"${CLAWDIN_DIR}/ble"' in cmake
    installer = (CLAWDIN / "tools" / "install_into_xiaozhi.py").read_text(encoding="utf-8")
    assert '"ble"' in installer
    board = (CLAWDIN / "boards" / "clawdin-amoled-1.75" / "clawdin_amoled_1_75.cc").read_text(encoding="utf-8")
    assert "clawdin::StartBuddyBle(display_)" in board
