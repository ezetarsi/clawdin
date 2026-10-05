"""Durations, clock times and how Clawdin says them out loud (es-AR)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from .numbers import to_int

# ---------------------------------------------------------------- durations

_UNIT_SECONDS = {
    "hora": 3600,
    "horas": 3600,
    "horita": 3600,
    "horitas": 3600,
    "h": 3600,
    "minuto": 60,
    "minutos": 60,
    "minutito": 60,
    "minutitos": 60,
    "segundo": 1,
    "segundos": 1,
    "segundito": 1,
    "segunditos": 1,
}

_UNIT_RE = r"(?:horas?|horitas?|h|minutos?|minutitos?|segundos?|segunditos?)"
_COMPONENT_RE = re.compile(
    r"^(?:y\s+)?(?:(?P<n>\d+|un|una|uno|medio|media)\s+)?(?P<unit>" + _UNIT_RE + r")\b\s*"
)
_HALF_RE = re.compile(r"^(?:y\s+)?(?P<frac>media|medio|cuarto)$")
_QUARTERS_RE = re.compile(r"^(?:(?P<n>\d+|un|tres)\s+)?cuartos?\s+de\s+hora$")
_DURATION_LEADIN = re.compile(
    r"^(?:(?:de|por|en|dentro de|durante|para|unos|unas|un total de|aproximadamente|como)\s+)+"
)


def parse_duration(text: str, bare_number_unit: int | None = 60) -> int | None:
    """Parse a normalized Spanish duration into seconds.

    "5 minutos" -> 300, "media hora" -> 1800, "una hora y media" -> 5400,
    "1 hora 15" -> 4500, "un cuarto de hora" -> 900, "minuto y medio" -> 90.
    A bare number ("5") uses ``bare_number_unit`` seconds per unit (minutes by
    default) or is rejected when it is None.
    """
    s = _DURATION_LEADIN.sub("", text.strip()).strip()
    if not s:
        return None

    m = _QUARTERS_RE.match(s)
    if m:
        n = m.group("n")
        count = 1 if n in (None, "un") else (3 if n == "tres" else int(n))
        return count * 900

    if re.fullmatch(r"\d+", s):
        if bare_number_unit is None:
            return None
        return int(s) * bare_number_unit

    total = 0.0
    last_unit = None
    consumed_any = False
    while s:
        m = _COMPONENT_RE.match(s)
        if m:
            unit = m.group("unit")
            n_tok = m.group("n")
            if n_tok is None:
                if unit == "h":
                    return None
                amount = 1.0
            elif n_tok in ("medio", "media"):
                amount = 0.5
            else:
                amount = float(to_int(n_tok) or 0)
            total += amount * _UNIT_SECONDS[unit]
            last_unit = _UNIT_SECONDS[unit]
            consumed_any = True
            s = s[m.end():].strip()
            continue
        m = _HALF_RE.match(s)
        if m and last_unit:
            total += last_unit * (0.5 if m.group("frac") in ("media", "medio") else 0.25)
            s = ""
            break
        # "1 hora 15" -> trailing bare number after hours means minutes
        m = re.fullmatch(r"(?:y\s+)?(\d+)", s)
        if m and last_unit == 3600:
            total += int(m.group(1)) * 60
            s = ""
            break
        return None
    if not consumed_any:
        return None
    seconds = int(round(total))
    return seconds if seconds > 0 else None


def _plural(n: int, singular: str, plural: str, feminine: bool = False) -> str:
    if n == 1:
        return ("una " if feminine else "un ") + singular
    return f"{n} {plural}"


def format_duration(seconds: int) -> str:
    """How Clawdin says a duration: "5 minutos", "una hora y media", "30 segundos"."""
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours == 0 and minutes == 30 and secs == 0:
        return "media hora"
    if hours and not secs:
        base = _plural(hours, "hora", "horas", feminine=True)
        if minutes == 0:
            return base
        if minutes == 30:
            return base + " y media"
        return base + " y " + _plural(minutes, "minuto", "minutos")
    if hours:
        parts = [_plural(hours, "hora", "horas", feminine=True)]
        if minutes:
            parts.append(_plural(minutes, "minuto", "minutos"))
        parts.append(_plural(secs, "segundo", "segundos"))
        return ", ".join(parts[:-1]) + " y " + parts[-1]
    if minutes and secs == 30:
        return _plural(minutes, "minuto", "minutos") + " y medio"
    if minutes and secs:
        return _plural(minutes, "minuto", "minutos") + " y " + _plural(secs, "segundo", "segundos")
    if minutes:
        return _plural(minutes, "minuto", "minutos")
    return _plural(secs, "segundo", "segundos")


# --------------------------------------------------------------- clock times

_HOUR_WORDS = {
    0: "doce",
    1: "una",
    2: "dos",
    3: "tres",
    4: "cuatro",
    5: "cinco",
    6: "seis",
    7: "siete",
    8: "ocho",
    9: "nueve",
    10: "diez",
    11: "once",
    12: "doce",
}

_PERIODS = {
    "de la manana": "manana",
    "a la manana": "manana",
    "por la manana": "manana",
    "am": "manana",
    "a m": "manana",
    "de la madrugada": "madrugada",
    "a la madrugada": "madrugada",
    "del mediodia": "mediodia",
    "al mediodia": "mediodia",
    "de la tarde": "tarde",
    "a la tarde": "tarde",
    "por la tarde": "tarde",
    "pm": "tarde",
    "p m": "tarde",
    "de la noche": "noche",
    "a la noche": "noche",
    "por la noche": "noche",
}
_PERIOD_RE = re.compile(r"\s+(?P<period>" + "|".join(sorted(_PERIODS, key=len, reverse=True)) + r")$")


@dataclass(frozen=True)
class ClockSpec:
    hour: int  # as said: 0..23
    minute: int
    period: str | None = None  # manana / madrugada / mediodia / tarde / noche


def parse_clock(text: str) -> ClockSpec | None:
    """Parse "7", "7 y media", "7:30", "8 menos cuarto", "19 horas", "la una",
    "7 de la tarde", "medianoche", "mediodia" (normalized text)."""
    s = text.strip()
    s = re.sub(r"^(?:a |para |tipo |como a |a eso de )?(?:las |la )?", "", s).strip()
    s = re.sub(r"\s+en punto$", "", s)
    if s in ("medianoche", "la medianoche"):
        return ClockSpec(0, 0, "noche")
    if s in ("mediodia", "el mediodia"):
        return ClockSpec(12, 0, "mediodia")

    period = None
    m = _PERIOD_RE.search(s)
    if m:
        period = _PERIODS[m.group("period")]
        s = s[: m.start()].strip()
    s = re.sub(r"\s+(?:horas?|hs)$", "", s)
    s = re.sub(r"\s+en punto$", "", s)
    if re.fullmatch(r"\d+\s+(?:minutos?|segundos?)", s):
        return None  # "5 minutos" is a duration, not a clock time

    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(
            r"(?P<h>\d{1,2}|una|un|uno)"
            r"(?:\s+(?:(?P<plus>y)\s+(?P<pm>\d{1,2}|media|cuarto)|(?P<minus>menos)\s+(?P<mm>\d{1,2}|cuarto)|(?P<bare>\d{2})))?"
            r"(?:\s+minutos?)?",
            s,
        )
        if not m:
            return None
        hour = to_int(m.group("h"))
        if hour is None:
            return None
        minute = 0
        if m.group("plus"):
            pm = m.group("pm")
            minute = 30 if pm == "media" else 15 if pm == "cuarto" else int(pm)
        elif m.group("minus"):
            mm = m.group("mm")
            minute = 60 - (15 if mm == "cuarto" else int(mm))
            hour -= 1
            if hour <= 0:
                hour = 12  # "la una menos cuarto": 12:45 or 00:45, resolved later
        elif m.group("bare"):
            minute = int(m.group("bare"))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return ClockSpec(hour, minute, period)


def resolve_clock(spec: ClockSpec, now: datetime) -> tuple[int, int]:
    """Turn what the user said into a 24 h (hour, minute), picking the next
    occurrence when the period is ambiguous ("a las 7" at 22:00 -> 07:00)."""
    h, m = spec.hour, spec.minute
    if spec.period in ("manana", "madrugada"):
        return (0 if h == 12 else h), m
    if spec.period == "mediodia":
        return (12 if h in (0, 12) else h), m
    if spec.period in ("tarde", "noche"):
        if h == 12:
            return (0 if spec.period == "noche" else 12), m
        return (h + 12 if h < 12 else h), m
    if h >= 13 or h == 0:
        return h, m
    candidates = [h % 12, (h % 12) + 12]  # 12 -> 0 / 12
    if h == 12:
        candidates = [12, 0]
    now_minutes = now.hour * 60 + now.minute

    def minutes_until(hh: int) -> int:
        delta = hh * 60 + m - now_minutes
        return delta if delta > 0 else delta + 24 * 60

    return min(candidates, key=minutes_until), m


def _period_word(hour24: int) -> str:
    if hour24 == 0:
        return "de la noche"
    if hour24 < 6:
        return "de la madrugada"
    if hour24 < 12:
        return "de la mañana"
    if hour24 == 12:
        return "del mediodía"
    if hour24 < 20:
        return "de la tarde"
    return "de la noche"


def speak_clock(hour24: int, minute: int, with_article: bool = True) -> str:
    """(15, 20) -> "las tres y 20 de la tarde"; (12, 45) -> "la una menos cuarto de la tarde"."""
    shown = hour24
    minute_part = ""
    if minute == 0:
        minute_part = ""
    elif minute == 15:
        minute_part = " y cuarto"
    elif minute == 30:
        minute_part = " y media"
    elif minute == 45:
        shown = (hour24 + 1) % 24
        minute_part = " menos cuarto"
    else:
        minute_part = f" y {minute}"
    h12 = shown % 12
    word = _HOUR_WORDS[12 if h12 == 0 else h12]
    article = ("la " if h12 == 1 else "las ") if with_article else ""
    return f"{article}{word}{minute_part} {_period_word(shown)}"


def speak_time_sentence(now: datetime) -> str:
    """"Son las tres y 20 de la tarde." / "Es la una y cuarto de la tarde." """
    phrase = speak_clock(now.hour, now.minute)
    verb = "Es" if phrase.startswith("la ") else "Son"
    if now.minute == 0:
        phrase = phrase.replace(" de la", " en punto de la", 1).replace(" del", " en punto del", 1)
    return f"{verb} {phrase}."


WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def speak_date(d: date) -> str:
    """date(2026, 10, 4) -> "domingo 4 de octubre"."""
    day = "primero" if d.day == 1 else str(d.day)
    return f"{WEEKDAYS[d.weekday()]} {day} de {MONTHS[d.month - 1]}"
