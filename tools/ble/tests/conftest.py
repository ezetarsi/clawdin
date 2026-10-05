"""Tests de tools/ble (suite "ble" de tools/run_tests.py). Ninguno usa la radio."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLE_DIR = HERE.parent
REPO = BLE_DIR.parents[1]

if str(BLE_DIR) not in sys.path:
    sys.path.insert(0, str(BLE_DIR))
