"""Pone design/3d en el path para importar parametros, piezas, analisis y generar,
y arma el fixture ``estilo``: el test corre una vez por cada estilo del dock."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CARPETA = Path(__file__).resolve().parents[1]
REPO = CARPETA.parents[1]
sys.path.insert(0, str(CARPETA))

import parametros as P  # noqa: E402


@pytest.fixture(params=P.ESTILOS)
def estilo(request):
    """Calcula el dock con ese estilo (P.ESTILO) mientras dura el test."""
    anterior = P.ESTILO
    P.ESTILO = request.param
    try:
        yield request.param
    finally:
        P.ESTILO = anterior
