"""Pone design/3d en el path para importar parametros, piezas, analisis y generar."""

from __future__ import annotations

import sys
from pathlib import Path

CARPETA = Path(__file__).resolve().parents[1]
REPO = CARPETA.parents[1]
sys.path.insert(0, str(CARPETA))
