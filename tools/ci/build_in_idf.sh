#!/usr/bin/env bash
# Compila Clawdin con el scripts/build.py de xiaozhi. Corre con ESP-IDF cargado:
# en la CI, adentro del contenedor espressif/idf que levanta
# espressif/esp-idf-ci-action (su entrypoint ya hace "source export.sh").
#
#   tools/ci/build_in_idf.sh <árbol de xiaozhi> <variante> <idioma>
#
# <árbol de xiaozhi> es el que arma tools/ci/overlay.sh (en la CI,
# build/ci/xiaozhi-esp32). <variante> es clawdin-amoled-1.75 o
# clawdin-amoled-1.75c: cada una es una carpeta de main/boards con su
# config.json (y su BOARD_TYPE, el modelo que busca el OTA de xiaozhi-server).
# La versión, la URL de OTA y la firma que puso overlay.sh (archivo
# .clawdin-overlay) se verifican contra lo que quedó compilado.
#
# Deja build/merged-binary.bin (imagen completa, offset 0x0) y build/xiaozhi.bin
# (la app, para OTA) adentro del árbol, y el log en build/ci/idf-build.log.
#
# Caché (la CI las restaura y guarda con actions/cache):
#   build/ci/cache/ccache                   ccache del compilador (si el contenedor lo trae)
#   build/ci/cache/idf-component-manager    descargas del IDF Component Manager
set -euo pipefail

CI_TAG=build_in_idf
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[ $# -eq 3 ] || die "uso: $0 <árbol de xiaozhi> <variante> <idioma>"
[ -d "$1" ] || die "no existe $1"
TREE="$(cd "$1" && pwd)"
VARIANT="$2"
LANGUAGE="$3"

case "$VARIANT" in
    clawdin-amoled-1.75 | clawdin-amoled-1.75c) ;;
    *) die "variante desconocida: $VARIANT (clawdin-amoled-1.75 o clawdin-amoled-1.75c)" ;;
esac
# La carpeta de la placa se llama como la variante; su símbolo de Kconfig, también.
BOARD_DIR_NAME="$VARIANT"
BOARD_SYMBOL="CONFIG_BOARD_TYPE_$(printf '%s' "$VARIANT" | tr 'a-z.-' 'A-Z__')"
[[ "$LANGUAGE" =~ ^[A-Za-z]{2,3}-[A-Za-z]{2}$ ]] || die "idioma inválido: $LANGUAGE"
[ -f "$TREE/.clawdin-overlay" ] && [ -f "$TREE/main/boards/$BOARD_DIR_NAME/config.json" ] ||
    die "$TREE no lo armó tools/ci/overlay.sh"
command -v idf.py >/dev/null 2>&1 || die "no está idf.py en el PATH: cargá ESP-IDF (export.sh) primero"
[ -n "${IDF_PATH:-}" ] || die "falta IDF_PATH: cargá ESP-IDF (export.sh) primero"

overlay_value() {
    sed -n "s/^$1=//p" "$TREE/.clawdin-overlay" | tr -d '\r' | head -n 1
}
EXPECTED_VERSION="$(overlay_value version)"
EXPECTED_OTA_URL="$(overlay_value ota_url)"
EXPECTED_SIGNED="$(overlay_value signed)"

LOG_DIR="$REPO/build/ci"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/idf-build.log"

export IDF_COMPONENT_CACHE_PATH="${IDF_COMPONENT_CACHE_PATH:-$REPO/build/ci/cache/idf-component-manager}"
mkdir -p "$IDF_COMPONENT_CACHE_PATH"
HAVE_CCACHE=0
if command -v ccache >/dev/null 2>&1; then
    HAVE_CCACHE=1
    export IDF_CCACHE_ENABLE=1
    export CCACHE_DIR="${CCACHE_DIR:-$REPO/build/ci/cache/ccache}"
    export CCACHE_MAXSIZE="${CCACHE_MAXSIZE:-500M}"
    export CCACHE_UMASK="${CCACHE_UMASK:-022}"
    mkdir -p "$CCACHE_DIR"
    ccache --zero-stats >/dev/null || true
    say "ccache activado en $CCACHE_DIR"
else
    say "no hay ccache en este entorno: se compila sin caché"
fi

# El contenedor corre como root; el runner tiene que poder leer lo que quede
# (artefactos y cachés), pase lo que pase con la compilación.
share_outputs() {
    chmod -R a+rX "$IDF_COMPONENT_CACHE_PATH" "$LOG_DIR" 2>/dev/null || true
    if [ "$HAVE_CCACHE" -eq 1 ]; then chmod -R a+rX "$CCACHE_DIR" 2>/dev/null || true; fi
    chmod -R a+rX "$TREE" 2>/dev/null || true
}
trap share_outputs EXIT

say "$(idf.py --version 2>/dev/null || echo 'ESP-IDF ?') en $IDF_PATH"
say "compilando $VARIANT ($LANGUAGE) en $TREE; versión ${EXPECTED_VERSION:-(la de xiaozhi)}"
cd "$TREE"
# Siempre de cero: la caché útil es la de ccache, no un build/ viejo.
rm -rf build sdkconfig sdkconfig.old
set +e
python scripts/build.py "$BOARD_DIR_NAME" --name "$VARIANT" --language "$LANGUAGE" 2>&1 | tee "$LOG"
status=${PIPESTATUS[0]}
set -e
if [ "$HAVE_CCACHE" -eq 1 ]; then
    ccache --show-stats || true
fi
[ "$status" -eq 0 ] || die "scripts/build.py falló (código $status); el log completo está en $LOG"

for file in build/merged-binary.bin build/xiaozhi.bin build/project_description.json sdkconfig; do
    [ -s "$file" ] || die "la compilación no dejó $file"
done

grep -q "^$BOARD_SYMBOL=y" sdkconfig || die "sdkconfig no tiene la placa $VARIANT seleccionada ($BOARD_SYMBOL)"
# Relay de Claude Code (docs/relay.md): se configura por la consola del USB-C,
# que sólo lee con USB-Serial-JTAG como consola primaria; y sin esp-mqtt
# compila pero no se conecta nunca. Ninguna de las dos tiene que salir así.
grep -q "^CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y" sdkconfig ||
    die "sdkconfig no tiene CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y: la consola del relay no leería el USB"
if grep -q "the relay is built without MQTT" "$LOG"; then
    die "el relay se compiló sin esp-mqtt (mqtt_client.h): sumá mqtt a los requisitos de main"
fi
# Con la REPL de ESP-IDF la línea del relay llega cortada (su buffer de 256
# bytes por USB-Serial-JTAG) y vuelve con eco: tiene que salir con la consola
# propia del relay (relay_esp.cc, StartConsole).
if grep -q "the console runs on ESP-IDF's REPL" "$LOG"; then
    die "el relay se compiló sin driver/usb_serial_jtag.h: sumá esp_driver_usb_serial_jtag a los requisitos de main"
fi
# La versión que el aparato informa (y compara) en el OTA sale de PROJECT_VER.
if [ -n "$EXPECTED_VERSION" ]; then
    built_version="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["project_version"])' build/project_description.json)"
    [ "$built_version" = "$EXPECTED_VERSION" ] || die "la app quedó con versión '$built_version' y esperaba '$EXPECTED_VERSION'"
    say "versión de la app: $built_version"
fi
if [ -n "$EXPECTED_OTA_URL" ]; then
    grep -qF "CONFIG_OTA_URL=\"$EXPECTED_OTA_URL\"" sdkconfig || die "sdkconfig no tiene CONFIG_OTA_URL=\"$EXPECTED_OTA_URL\""
    say "URL de OTA: $EXPECTED_OTA_URL"
else
    say "URL de OTA: $(sed -n 's/^CONFIG_OTA_URL=//p' sdkconfig) (la de fábrica)"
fi
# Si overlay.sh pidió firmar, que Kconfig lo haya aceptado (un símbolo que no
# existe se ignora en silencio y la app saldría sin firma).
if [ "$EXPECTED_SIGNED" = "1" ]; then
    for symbol in CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME \
                  CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES; do
        grep -q "^$symbol=y" sdkconfig || die "sdkconfig no tiene $symbol=y: la app no quedaría firmada"
    done
    say "app firmada (RSA-3072, verificada al actualizar por OTA)"
fi

ls -l build/merged-binary.bin build/xiaozhi.bin
say "listo"
