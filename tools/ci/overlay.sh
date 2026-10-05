#!/usr/bin/env bash
# Arma un árbol de xiaozhi-esp32 listo para compilar Clawdin.
#
#   tools/ci/overlay.sh [--dest CARPETA] [--from CHECKOUT] [--version X.Y.Z]
#                       [--ota-url URL] [--allow-http] [--signing-key ARCHIVO] [--force]
#
# Pasos (los mismos de firmware/clawdin/README.md, "Instalación en un checkout"):
#   1. xiaozhi-esp32 en el commit fijado de tools/ci/upstream.env: lo clona de
#      GitHub o, con --from, lo exporta (git archive) de un checkout local que
#      esté en ese commit, por ejemplo third_party/xiaozhi-esp32. El checkout de
#      --from sólo se lee.
#   2. firmware/clawdin/tools/install_into_xiaozhi.py: copia el director, el
#      dibujo, el display, los drivers, el motor de caras (firmware/face) y las
#      placas clawdin-amoled-1.75 y clawdin-amoled-1.75c (cada una con su
#      carpeta y su BOARD_TYPE), y las registra en main/CMakeLists.txt y
#      main/Kconfig.projbuild.
#   3. --version: pone PROJECT_VER en el CMakeLists.txt raíz. Es la versión que el
#      aparato informa y compara en el OTA (sólo números separados por puntos).
#   4. --ota-url (o la variable CLAWDIN_OTA_URL): agrega CONFIG_OTA_URL a
#      sdkconfig.defaults. Sin eso, el aparato consulta la nube de xiaozhi (y el
#      Studio no acepta ese firmware). Tiene que ser https://; http:// sólo con
#      --allow-http (o CLAWDIN_OTA_ALLOW_HTTP=true), para probar en la red local.
#   5. --signing-key (o la variable CLAWDIN_SIGNING_KEY_FILE): la clave RSA-3072
#      (PEM) con la que se firma la app. Se copia al árbol y sdkconfig.defaults
#      pide apps firmadas: el firmware sólo acepta por OTA apps firmadas con la
#      misma clave (sin secure boot por hardware: no quema eFuses).
#
# Por defecto deja el árbol en build/ci/xiaozhi-esp32. --force borra el destino
# sólo si lo armó este script antes (tiene el archivo .clawdin-overlay). Nunca
# escribe en third_party.
#
# Después: python scripts/build.py clawdin-amoled-1.75 --name clawdin-amoled-1.75
# --language es-ES desde el destino, con ESP-IDF 6.1 cargado (en la CI lo hace
# tools/ci/build_in_idf.sh adentro del contenedor de Espressif).
set -euo pipefail

CI_TAG=overlay
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

BOARD_DIRS="clawdin-amoled-1.75 clawdin-amoled-1.75c"
MARKER_FILE=".clawdin-overlay"
SIGNING_KEY_NAME="clawdin_signing_key.pem"

usage() {
    # El comentario del principio, hasta la primera línea que no es comentario.
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
    exit "${1:-0}"
}

DEST="$REPO/build/ci/xiaozhi-esp32"
FROM=""
VERSION=""
OTA_URL="${CLAWDIN_OTA_URL:-}"
SIGNING_KEY="${CLAWDIN_SIGNING_KEY_FILE:-}"
ALLOW_HTTP=0
case "${CLAWDIN_OTA_ALLOW_HTTP:-}" in true | 1) ALLOW_HTTP=1 ;; esac
FORCE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dest) DEST="${2:?--dest necesita una carpeta}"; shift 2 ;;
        --from) FROM="${2:?--from necesita una carpeta}"; shift 2 ;;
        --version) VERSION="${2:?--version necesita un valor}"; shift 2 ;;
        --ota-url) OTA_URL="${2?--ota-url necesita un valor}"; shift 2 ;;
        --allow-http) ALLOW_HTTP=1; shift ;;
        --signing-key) SIGNING_KEY="${2:?--signing-key necesita un archivo}"; shift 2 ;;
        --force) FORCE=1; shift ;;
        -h | --help) usage 0 ;;
        *) echo "overlay: opción desconocida: $1" >&2; usage 2 ;;
    esac
done

load_pins
PY="$(find_python)" || die "no encontré Python 3.9 o posterior (probá con PYTHON=/ruta/a/python)"

# --- validaciones, antes de tocar nada -------------------------------------

if [ -n "$VERSION" ]; then
    # Ota::ParseVersion del firmware sólo acepta números separados por puntos y
    # esp_app_desc_t.version tiene 32 bytes (31 caracteres y el cero final).
    if ! [[ "$VERSION" =~ ^[0-9]+(\.[0-9]+)*$ ]] || [ "${#VERSION}" -gt 31 ]; then
        die "versión inválida '$VERSION': tienen que ser números separados por puntos (por ejemplo 0.2.0), hasta 31 caracteres"
    fi
fi

if [ -n "$OTA_URL" ]; then
    # Va entre comillas en sdkconfig: nada de comillas, barras invertidas ni espacios.
    # Además, la CI la pasa por una línea de comandos: sólo caracteres de URL
    # comunes, sin $, `, ;, & ni similares.
    URL_RE='^https?://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/+=-]*)?$'
    if ! [[ "$OTA_URL" =~ $URL_RE ]]; then
        die "URL de OTA inválida: '$OTA_URL' (ejemplo: https://clawdin.example.com/xiaozhi/ota/; sin espacios, comillas, ? ni &)"
    fi
    # Por http, alguien en el medio puede cambiar la respuesta del chequeo de
    # versión (la URL del firmware y el token del websocket).
    case "$OTA_URL" in
        https://*) ;;
        *)
            [ "$ALLOW_HTTP" -eq 1 ] ||
                die "la URL de OTA tiene que ser https:// ('$OTA_URL'); http:// sólo para probar en la red local, con --allow-http"
            echo "overlay: AVISO: URL de OTA sin TLS (--allow-http): sólo para la red local" >&2
            ;;
    esac
    case "$OTA_URL" in
        */xiaozhi/ota/) ;;
        *) echo "overlay: AVISO: la URL de OTA no termina en /xiaozhi/ota/ (es la ruta del server de Clawdin): $OTA_URL" >&2 ;;
    esac
fi

if [ -n "$SIGNING_KEY" ]; then
    [ -f "$SIGNING_KEY" ] && [ -s "$SIGNING_KEY" ] || die "--signing-key: no existe o está vacío: $SIGNING_KEY"
    # Una clave privada en PEM (sin mostrarla).
    if ! head -n 1 "$SIGNING_KEY" | tr -d '\r' | grep -Eq '^-----BEGIN [A-Z ]*PRIVATE KEY-----$'; then
        die "--signing-key: $SIGNING_KEY no es una clave privada en PEM (generala con: openssl genrsa -out clave.pem 3072)"
    fi
fi

DEST_ABS="$(abs_path "$DEST")"
if in_third_party "$DEST_ABS"; then
    die "el destino $DEST_ABS está dentro de third_party (sólo lectura); usá otra carpeta"
fi
case "$DEST_ABS" in
    "$REPO" | "$REPO/build" | "$REPO/firmware"* | "/") die "destino peligroso: $DEST_ABS" ;;
esac

if [ -n "$FROM" ]; then
    FROM="$(abs_path "$FROM")"
    [ -d "$FROM" ] || die "--from: no existe $FROM"
    FROM_COMMIT="$(git -C "$FROM" rev-parse HEAD 2>/dev/null)" || die "--from: $FROM no es un checkout de git"
    if [ "$FROM_COMMIT" != "$XIAOZHI_ESP32_COMMIT" ]; then
        die "--from: $FROM está en $FROM_COMMIT y Clawdin está fijado a $XIAOZHI_ESP32_COMMIT (tools/ci/upstream.env)"
    fi
fi

if [ -e "$DEST_ABS" ] && [ -n "$(ls -A "$DEST_ABS" 2>/dev/null)" ]; then
    if [ "$FORCE" -ne 1 ]; then
        die "$DEST_ABS ya existe; usá --force para rehacerlo"
    fi
    if [ ! -f "$DEST_ABS/$MARKER_FILE" ]; then
        die "$DEST_ABS no lo armó este script (falta $MARKER_FILE); no lo borro"
    fi
    say "borrando el árbol anterior en $DEST_ABS"
    rm -rf "$DEST_ABS"
fi

# --- 1. xiaozhi-esp32 en el commit fijado ----------------------------------

if [ -n "$FROM" ]; then
    say "exportando $FROM ($FROM_COMMIT) a $DEST_ABS"
    mkdir -p "$DEST_ABS"
    git -C "$FROM" archive --format=tar HEAD | tar -x -C "$DEST_ABS"
else
    bash "$CI_DIR/fetch_upstream.sh" xiaozhi-esp32 "$DEST_ABS"
fi
[ -f "$DEST_ABS/main/CMakeLists.txt" ] || die "el árbol en $DEST_ABS no tiene main/CMakeLists.txt"

CLAWDIN_COMMIT="$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo desconocido)"
{
    echo "# Armado por tools/ci/overlay.sh; --force sólo borra carpetas con este archivo."
    echo "xiaozhi_commit=$XIAOZHI_ESP32_COMMIT"
    echo "clawdin_commit=$CLAWDIN_COMMIT"
    echo "version=${VERSION:-}"
    echo "ota_url=${OTA_URL:-}"
    echo "signed=$([ -n "$SIGNING_KEY" ] && echo 1 || echo 0)"
} >"$DEST_ABS/$MARKER_FILE"

# --- 2. el instalador de Clawdin -------------------------------------------

say "instalando Clawdin con firmware/clawdin/tools/install_into_xiaozhi.py"
"$PY" "$REPO/firmware/clawdin/tools/install_into_xiaozhi.py" "$DEST_ABS"

# --- 3. versión del firmware -----------------------------------------------

ROOT_CMAKE="$DEST_ABS/CMakeLists.txt"
if [ -n "$VERSION" ]; then
    grep -Eq '^set\(PROJECT_VER "[^"]*"\)' "$ROOT_CMAKE" || die "no encontré set(PROJECT_VER ...) en $ROOT_CMAKE"
    sed -E "s/^set\(PROJECT_VER \"[^\"]*\"\)/set(PROJECT_VER \"$VERSION\")/" "$ROOT_CMAKE" >"$ROOT_CMAKE.tmp"
    mv "$ROOT_CMAKE.tmp" "$ROOT_CMAKE"
    grep -q "^set(PROJECT_VER \"$VERSION\")" "$ROOT_CMAKE" || die "no pude poner PROJECT_VER=$VERSION"
    say "PROJECT_VER = $VERSION"
else
    say "PROJECT_VER queda el de xiaozhi ($(sed -nE 's/^set\(PROJECT_VER "([^"]*)"\).*/\1/p' "$ROOT_CMAKE")); pasá --version para el de Clawdin"
fi

# --- 4. URL de OTA ---------------------------------------------------------

DEFAULTS="$DEST_ABS/sdkconfig.defaults"
[ -f "$DEFAULTS" ] || die "falta $DEFAULTS"
NL=$'\n'
# -U: en Git Bash grep no se come el \r del final de línea.
if grep -qU $'\r$' "$DEFAULTS"; then NL=$'\r\n'; fi
if [ -n "$OTA_URL" ]; then
    printf '%s# Clawdin (tools/ci/overlay.sh)%sCONFIG_OTA_URL="%s"%s' "$NL" "$NL" "$OTA_URL" "$NL" >>"$DEFAULTS"
    say "CONFIG_OTA_URL = $OTA_URL"
else
    echo "overlay: AVISO: sin --ota-url ni CLAWDIN_OTA_URL; el firmware va a usar la URL de OTA de fábrica de xiaozhi (el Studio no lo acepta)" >&2
fi

# --- 5. firma de la app ----------------------------------------------------

# RSA-3072 (el esquema de secure boot v2 del ESP32-S3) sin secure boot por
# hardware: no quema eFuses. La app firmada sólo acepta por OTA (esp_ota_end)
# apps firmadas con una clave del bloque de firma de la app que está corriendo.
if [ -n "$SIGNING_KEY" ]; then
    (umask 077 && cp "$SIGNING_KEY" "$DEST_ABS/$SIGNING_KEY_NAME")
    {
        printf '%s# Clawdin: apps firmadas (tools/ci/overlay.sh)%s' "$NL" "$NL"
        printf 'CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y%s' "$NL"
        printf 'CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y%s' "$NL"
        printf 'CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y%s' "$NL"
        printf 'CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=y%s' "$NL"
        printf 'CONFIG_SECURE_BOOT_SIGNING_KEY="%s"%s' "$SIGNING_KEY_NAME" "$NL"
    } >>"$DEFAULTS"
    say "app firmada con la clave de --signing-key (copiada como $SIGNING_KEY_NAME)"
else
    echo "overlay: AVISO: sin --signing-key; la app no va firmada y acepta cualquier firmware por OTA" >&2
fi

# --- verificación ----------------------------------------------------------

for board in $BOARD_DIRS; do
    for file in config.json config.h; do
        [ -f "$DEST_ABS/main/boards/$board/$file" ] || die "falta main/boards/$board/$file en el árbol armado"
    done
    grep -Eq "\"type\": *\"$board\"" "$DEST_ABS/main/boards/$board/config.json" ||
        die "main/boards/$board/config.json no reporta el tipo $board"
done
for path in \
    "main/clawdin/cmake/clawdin.cmake" \
    "main/clawdin/director/gesture_director.cc" \
    "main/clawdin/display/clawdin_face_display.cc" \
    "main/clawdin_face/include/clawdin_face.h"; do
    [ -f "$DEST_ABS/$path" ] || die "falta $path en el árbol armado"
done
for symbol in CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75 CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C; do
    grep -q "elseif($symbol)" "$DEST_ABS/main/CMakeLists.txt" || die "main/CMakeLists.txt no tiene la rama $symbol"
    grep -Eq "config ${symbol#CONFIG_}([^A-Za-z0-9_]|$)" "$DEST_ABS/main/Kconfig.projbuild" || die "main/Kconfig.projbuild no tiene ${symbol#CONFIG_}"
done

say "listo: $DEST_ABS (xiaozhi-esp32 $XIAOZHI_ESP32_COMMIT + Clawdin $CLAWDIN_COMMIT)"
