#!/bin/sh
# Arranque del contenedor de Clawdin.
#
# 1. Arma data/.config.yaml desde la plantilla (server/config.example.yaml) y las
#    variables del .env. Si falta una clave, corta acá con un mensaje claro.
# 2. Verifica que los puentes y el parche de intents sigan instalados.
# 3. Arranca el server de xiaozhi (CMD).
set -eu

SERVER_DIR=/opt/xiaozhi-esp32-server
TEMPLATE="${CLAWDIN_CONFIG_TEMPLATE:-/opt/clawdin/config.template.yaml}"

mkdir -p "$SERVER_DIR/data" "$SERVER_DIR/tmp"

python -m clawdin.deploy.render_config \
    --template "$TEMPLATE" \
    --base "$SERVER_DIR/config.yaml" \
    --output "$SERVER_DIR/data/.config.yaml"

if ! python -m clawdin.deploy.install_into_server "$SERVER_DIR" --check; then
    echo "Los proveedores de Clawdin no están instalados en la imagen. Reconstruila: docker compose build" >&2
    exit 1
fi

exec "$@"
