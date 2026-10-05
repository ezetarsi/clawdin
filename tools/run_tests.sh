#!/bin/sh
# Corre todos los tests de Clawdin (Python, mockup, motor de caras, firmware en la PC, Clawdin Studio, la CI, el relay, BLE y las piezas 3D).
#
#   tools/run_tests.sh
#   tools/run_tests.sh --only server,face
#   tools/run_tests.sh --list
#
# Sirve en Linux, macOS y Git Bash. Usa el python del venv del repo (.venv).
# La lógica está en tools/run_tests.py.
set -eu

REPO="$(cd "$(dirname "$0")/.." && pwd)"
if [ -x "$REPO/.venv/bin/python" ]; then
    PYTHON="$REPO/.venv/bin/python"
elif [ -x "$REPO/.venv/Scripts/python.exe" ]; then
    PYTHON="$REPO/.venv/Scripts/python.exe"
else
    echo "No encuentro el venv en $REPO/.venv. Crealo primero (ver README.md)." >&2
    exit 2
fi

exec "$PYTHON" "$REPO/tools/run_tests.py" "$@"
