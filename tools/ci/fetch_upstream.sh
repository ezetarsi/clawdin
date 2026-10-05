#!/usr/bin/env bash
# Clona un upstream en el commit fijado de tools/ci/upstream.env.
#
#   tools/ci/fetch_upstream.sh xiaozhi-esp32 <carpeta>
#   tools/ci/fetch_upstream.sh xiaozhi-esp32-server <carpeta>
#
# Baja sólo ese commit (--depth 1). Del server baja únicamente
# main/xiaozhi-server (sparse checkout), que es lo que usan los tests.
#
# La carpeta de destino no tiene que existir o tiene que estar vacía. En la CI
# se usa para armar el third_party del runner, que arranca vacío. En una PC
# donde ya está la copia de referencia (D:\clawdin\third_party, sólo lectura),
# se niega a escribir adentro de third_party: sólo acepta si todo lo que hay ahí
# lo bajó este mismo script (marca .git/clawdin-fetch).
set -euo pipefail

CI_TAG=fetch_upstream
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[ $# -eq 2 ] || die "uso: $0 <xiaozhi-esp32|xiaozhi-esp32-server> <carpeta>"
NAME="$1"
DEST="$2"

load_pins
SPARSE=""
case "$NAME" in
    xiaozhi-esp32)
        URL="$XIAOZHI_ESP32_URL"
        COMMIT="$XIAOZHI_ESP32_COMMIT"
        ;;
    xiaozhi-esp32-server)
        URL="$XIAOZHI_SERVER_URL"
        COMMIT="$XIAOZHI_SERVER_COMMIT"
        SPARSE="main/xiaozhi-server"
        ;;
    *)
        die "upstream desconocido: $NAME (xiaozhi-esp32 o xiaozhi-esp32-server)"
        ;;
esac

if [ -e "$DEST" ] && [ -n "$(ls -A "$DEST" 2>/dev/null)" ]; then
    die "$DEST ya existe y no está vacía; borrala o elegí otra"
fi
DEST_ABS="$(abs_path "$DEST")"
# Cada clon que arma este script lleva la marca .git/clawdin-fetch. Si en
# third_party hay algo sin la marca, es la copia de referencia de alguien: no se toca.
FETCH_MARK="clawdin-fetch"
if in_third_party "$DEST_ABS"; then
    for existing in "$REPO"/third_party/*/; do
        [ -d "$existing" ] || continue
        if [ ! -f "$existing.git/$FETCH_MARK" ]; then
            die "no escribo en $REPO/third_party: ahí está la copia de referencia (sólo lectura)"
        fi
    done
fi

say "$NAME @ $COMMIT -> $DEST_ABS"
mkdir -p "$DEST_ABS"
git init -q "$DEST_ABS"
git -C "$DEST_ABS" remote add origin "$URL"

FETCH_ARGS=(--depth 1 --no-tags)
if [ -n "$SPARSE" ]; then
    git -C "$DEST_ABS" sparse-checkout set --cone "$SPARSE"
    FETCH_ARGS+=(--filter=blob:none)
fi

ok=0
for attempt in 1 2 3; do
    if git -C "$DEST_ABS" fetch -q "${FETCH_ARGS[@]}" origin "$COMMIT"; then
        ok=1
        break
    fi
    if [ "$attempt" -lt 3 ]; then
        echo "$CI_TAG: falló el intento $attempt, reintento en $((attempt * 5)) s" >&2
        sleep $((attempt * 5))
    fi
done
[ "$ok" -eq 1 ] || die "no pude bajar $URL @ $COMMIT"

git -C "$DEST_ABS" -c advice.detachedHead=false checkout -q FETCH_HEAD
ACTUAL="$(git -C "$DEST_ABS" rev-parse HEAD)"
[ "$ACTUAL" = "$COMMIT" ] || die "quedó en $ACTUAL y esperaba $COMMIT"
echo "$NAME $COMMIT (tools/ci/fetch_upstream.sh)" >"$DEST_ABS/.git/$FETCH_MARK"
say "listo ($NAME en $ACTUAL)"
