# Funciones compartidas por los scripts de tools/ci. Se carga con ". lib.sh".
# shellcheck shell=bash

CI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$CI_DIR/../.." && pwd)"
export CI_DIR REPO

# Prefijo de los mensajes (cada script lo pisa con su nombre).
CI_TAG="${CI_TAG:-ci}"

die() {
    echo "$CI_TAG: $*" >&2
    exit 1
}

say() {
    echo "$CI_TAG: $*"
}

# Carga tools/ci/upstream.env sin usar "source": así no importa si el archivo
# quedó con finales CRLF (core.autocrlf en Windows) y sólo se aceptan claves
# conocidas con valores sin espacios.
load_pins() {
    local file="$CI_DIR/upstream.env" line key value
    [ -f "$file" ] || die "falta $file"
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        case "$line" in
            '' | '#'*) continue ;;
        esac
        key="${line%%=*}"
        value="${line#*=}"
        case "$key" in
            XIAOZHI_ESP32_URL | XIAOZHI_ESP32_COMMIT | XIAOZHI_SERVER_URL | XIAOZHI_SERVER_COMMIT | ESP_IDF_VERSION) ;;
            *) die "clave desconocida en $file: $key" ;;
        esac
        case "$value" in
            '' | *[[:space:]]* | *\"* | *\'*) die "valor inválido para $key en $file" ;;
        esac
        printf -v "$key" '%s' "$value"
        export "${key?}"
    done <"$file"
    : "${XIAOZHI_ESP32_URL:?falta en upstream.env}" "${XIAOZHI_ESP32_COMMIT:?falta en upstream.env}"
    : "${XIAOZHI_SERVER_URL:?falta en upstream.env}" "${XIAOZHI_SERVER_COMMIT:?falta en upstream.env}"
    : "${ESP_IDF_VERSION:?falta en upstream.env}"
}

# Un Python 3.9+ de verdad: $PYTHON, el venv del repo, python3 o python. Se
# prueba cada uno porque en Windows "python3" puede ser el atajo de la Store.
find_python() {
    local candidate
    for candidate in "${PYTHON:-}" "$REPO/.venv/bin/python" "$REPO/.venv/Scripts/python.exe" python3 python; do
        [ -n "$candidate" ] || continue
        if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

# Ruta absoluta (estilo de esta shell) de una carpeta que puede no existir
# todavía. No crea nada: sube hasta el primer ancestro que existe.
abs_path() {
    local path="${1//\\//}" suffix=""  # D:\x\y (Windows) -> D:/x/y
    while [ ! -d "$path" ]; do
        suffix="/$(basename "$path")$suffix"
        path="$(dirname "$path")"
    done
    echo "$(cd "$path" && pwd)$suffix"
}

# True si la ruta absoluta cae dentro de $REPO/third_party.
in_third_party() {
    case "$1/" in
        "$REPO/third_party/"*) return 0 ;;
    esac
    return 1
}
