# Clawdin sources for xiaozhi-esp32's main/CMakeLists.txt.
#
# Include it from the board-type chain, inside each Clawdin branch (one
# CONFIG_BOARD_TYPE_* per elseif: scripts/build.py parses these lines):
#
#   elseif(CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75)
#       set(BOARD_DIR "clawdin-amoled-1.75")
#       set(BUILTIN_TEXT_FONT font_noto_sans_basic_30_4)
#       set(BUILTIN_ICON_FONT font_material_symbols_30_4)
#       set(DEFAULT_EMOJI_COLLECTION noto-color-emoji_64)
#       include("${CMAKE_CURRENT_SOURCE_DIR}/clawdin/cmake/clawdin.cmake")
#   elseif(CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C)
#       set(BOARD_DIR "clawdin-amoled-1.75c")
#       (the same four lines)
#
# Each board has its own BOARD_DIR: xiaozhi takes BOARD_TYPE (what the device
# reports and what xiaozhi-server's OTA matches) from that folder's config.json.
#
# Expected layout inside the xiaozhi checkout:
#   main/clawdin/        <- firmware/clawdin  (director, render, display, drivers, ble, relay, game)
#   main/clawdin_face/   <- firmware/face     (include/, src/)
#   main/boards/clawdin-amoled-1.75/   <- firmware/clawdin/boards/clawdin-amoled-1.75
#   main/boards/clawdin-amoled-1.75c/  <- the same files + boards/clawdin-amoled-1.75c/config.json
#
# It runs in the scope of main/CMakeLists.txt, so it can append to SOURCES and
# INCLUDE_DIRS before idf_component_register().

set(CLAWDIN_DIR "${CMAKE_CURRENT_SOURCE_DIR}/clawdin")
set(CLAWDIN_FACE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/clawdin_face")

if(NOT EXISTS "${CLAWDIN_FACE_DIR}/include/clawdin_face.h")
    message(FATAL_ERROR "Clawdin: missing ${CLAWDIN_FACE_DIR}/include/clawdin_face.h "
                        "(copy firmware/face to main/clawdin_face)")
endif()

file(GLOB CLAWDIN_FACE_SOURCES
    "${CLAWDIN_FACE_DIR}/src/*.cpp"
    "${CLAWDIN_FACE_DIR}/src/*.cc"
)

list(APPEND SOURCES
    "${CLAWDIN_DIR}/director/gesture_director.cc"
    "${CLAWDIN_DIR}/director/destructive_command.cc"
    "${CLAWDIN_DIR}/director/motion_classifier.cc"
    "${CLAWDIN_DIR}/render/frame_compositor.cc"
    "${CLAWDIN_DIR}/render/pixel_font.cc"
    "${CLAWDIN_DIR}/game/snake_game.cc"
    "${CLAWDIN_DIR}/game/voice_commands.cc"
    "${CLAWDIN_DIR}/display/face_bridge.cc"
    "${CLAWDIN_DIR}/display/clawdin_face_display.cc"
    "${CLAWDIN_DIR}/drivers/qmi8658.cc"
    # BLE with Claude Desktop: the portable protocol and the NimBLE glue
    # (buddy_ble.cc compiles to a no-op without CONFIG_BT_NIMBLE_ENABLED).
    "${CLAWDIN_DIR}/ble/json_lite.cc"
    "${CLAWDIN_DIR}/ble/line_assembler.cc"
    "${CLAWDIN_DIR}/ble/buddy_protocol.cc"
    "${CLAWDIN_DIR}/ble/pairing_overlay.cc"
    "${CLAWDIN_DIR}/ble/buddy_ble.cc"
    ${CLAWDIN_FACE_SOURCES}
)

# Relay de Claude Code por MQTT (docs/relay.md). esp-mqtt, PSA crypto, el
# bundle de certificados y esp_console ya están en el build de xiaozhi.
list(APPEND SOURCES
    "${CLAWDIN_DIR}/relay/relay_codec.cc"
    "${CLAWDIN_DIR}/relay/relay_protocol.cc"
    "${CLAWDIN_DIR}/relay/relay_core.cc"
    "${CLAWDIN_DIR}/relay/relay_config.cc"
    "${CLAWDIN_DIR}/relay/relay_buddy_adapter.cc"
    "${CLAWDIN_DIR}/relay/relay_esp.cc"
)

# Clawdin Studio al toque mientras está en línea (sync/): el long-poll con
# esp_http_client y los ajustes que comparte con las herramientas MCP.
list(APPEND SOURCES
    "${CLAWDIN_DIR}/sync/studio_sync_protocol.cc"
    "${CLAWDIN_DIR}/sync/device_settings.cc"
    "${CLAWDIN_DIR}/sync/studio_sync_esp.cc"
)

list(APPEND INCLUDE_DIRS
    "${CLAWDIN_DIR}/director"
    "${CLAWDIN_DIR}/render"
    "${CLAWDIN_DIR}/display"
    "${CLAWDIN_DIR}/drivers"
    "${CLAWDIN_DIR}/relay"
    "${CLAWDIN_DIR}/ble"
    "${CLAWDIN_DIR}/game"
    "${CLAWDIN_DIR}/sync"
    "${CLAWDIN_FACE_DIR}/include"
)
