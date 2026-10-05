"""Spanish number words -> digits (0..999), tolerant to ASR output.

Only operates on already-normalized text (lowercase, no accents). "un" and
"una" are intentionally left as words: they are articles far more often than
numbers, and the patterns that need them ("una hora", "a la una") handle them
explicitly.
"""

from __future__ import annotations

import re

UNITS = {
    "cero": 0,
    "uno": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "trece": 13,
    "catorce": 14,
    "quince": 15,
    "dieciseis": 16,
    "diecisiete": 17,
    "dieciocho": 18,
    "diecinueve": 19,
    "veinte": 20,
    "veintiun": 21,
    "veintiuno": 21,
    "veintiuna": 21,
    "veintidos": 22,
    "veintitres": 23,
    "veinticuatro": 24,
    "veinticinco": 25,
    "veintiseis": 26,
    "veintisiete": 27,
    "veintiocho": 28,
    "veintinueve": 29,
}

TENS = {
    "treinta": 30,
    "cuarenta": 40,
    "cincuenta": 50,
    "sesenta": 60,
    "setenta": 70,
    "ochenta": 80,
    "noventa": 90,
}

HUNDREDS = {
    "cien": 100,
    "ciento": 100,
    "doscientos": 200,
    "doscientas": 200,
    "trescientos": 300,
    "trescientas": 300,
    "cuatrocientos": 400,
    "quinientos": 500,
    "seiscientos": 600,
    "setecientos": 700,
    "ochocientos": 800,
    "novecientos": 900,
}

# Units that may follow "treinta y ..." etc. ("un"/"una" included: "treinta y un").
_SMALL_UNITS = {**{k: v for k, v in UNITS.items() if 1 <= v <= 9}, "un": 1, "una": 1}

_DIGITS_RE = re.compile(r"^\d+$")


def _parse_below_100(tokens: list[str], i: int) -> tuple[int | None, int]:
    """Parse a number < 100 starting at tokens[i]. Returns (value, next_index)."""
    if i >= len(tokens):
        return None, i
    tok = tokens[i]
    if tok in UNITS:
        return UNITS[tok], i + 1
    if tok in TENS:
        value = TENS[tok]
        if i + 2 < len(tokens) and tokens[i + 1] == "y" and tokens[i + 2] in _SMALL_UNITS:
            return value + _SMALL_UNITS[tokens[i + 2]], i + 3
        return value, i + 1
    return None, i


def words_to_digits(text: str) -> str:
    """Replace Spanish number words by digits: "veinticinco minutos" -> "25 minutos"."""
    tokens = text.split()
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in HUNDREDS:
            value = HUNDREDS[tok]
            rest, j = _parse_below_100(tokens, i + 1)
            if rest is not None and tok != "cien":
                value += rest
                i = j
            else:
                i += 1
            out.append(str(value))
            continue
        value, j = _parse_below_100(tokens, i)
        if value is not None:
            out.append(str(value))
            i = j
            continue
        out.append(tok)
        i += 1
    return " ".join(out)


def to_int(token: str) -> int | None:
    """Turn a single normalized token into an int ("5", "un", "una", "media" excluded)."""
    if _DIGITS_RE.match(token):
        return int(token)
    if token in ("un", "una", "uno"):
        return 1
    if token in UNITS:
        return UNITS[token]
    return None
