"""Text normalization for Rioplatense Spanish ASR output.

normalize("¿Me ponés un timer de cinco minutitos, Clawdin?")
    -> "me pones un timer de 5 minutitos clawdin"
clean_utterance(...) additionally strips vocatives, greetings, politeness and
"can you tell me" style prefixes so intent patterns can be anchored to the
whole utterance (which is what keeps near-misses away from the matcher).
"""

from __future__ import annotations

import re
import unicodedata

from .numbers import words_to_digits

# ASR spellings of the name. Only stripped as a whole word at the edges.
VOCATIVE_RE = (
    r"(?:clawdin|clawdincito|clawdi|clawd|clodin|clodi|cloudin|cloudy|claudin|claudine|"
    r"claudi|clowdin|klodin|klaudin|crodin|glodin|cladin|claude|clod)"
)

# Order matters: longer phrases first.
_LEADING_FILLERS = [
    r"hola",
    r"buenas",
    r"buen dia",
    r"che",
    r"ey",
    r"hey",
    r"eh",
    r"ehh+",
    r"em+",
    r"este",
    r"bueno",
    r"dale",
    r"a ver",
    r"oye",
    r"oime",
    r"escuchame",
    r"mira",
    r"por favor",
    r"porfa",
    r"porfi",
    r"disculpa",
    r"perdon",
    r"ok",
    r"okey",
    r"listo",
    r"muchas gracias",
    r"gracias",
    r"y",
    r"una pregunta",
    r"pregunta",
    r"amigo",
    r"amiguito",
    r"cangrejito",
]

_TRAILING_FILLERS = [
    r"por favor",
    r"porfa",
    r"porfi",
    r"please",
    r"gracias",
    r"che",
    r"dale",
    r"ya",
    r"eh",
    r"si",
    r"no",
    r"amigo",
    r"amiguito",
    r"cangrejito",
]

# "Can you tell me / do you know" style prefixes, stripped after fillers.
_ASK_PREFIX = (
    r"(?:(?:me |vos )?(?:podes|podrias|puedes|podria|podra|queres|quieres|querias|"
    r"sabes|sabrias|sabe)(?: decir(?:me)?| contar(?:me)?| fijar(?:te)?| ver)?"
    r"|quiero saber|quisiera saber|necesito saber|me decis|me dirias|me dices|"
    r"decime|dime|me das|fijate|me fijas|me contas)"
)

_LEADING_RE = re.compile(r"^(?:" + "|".join(_LEADING_FILLERS + [VOCATIVE_RE]) + r")\b\s*")
_TRAILING_RE = re.compile(r"\s*\b(?:" + "|".join(_TRAILING_FILLERS + [VOCATIVE_RE]) + r")$")
_ASK_RE = re.compile(r"^" + _ASK_PREFIX + r"\b\s*")

# ASR quirks merged/split words we want to see as one token.
_FIXUPS = [
    (re.compile(r"\bpomo doro\b"), "pomodoro"),
    (re.compile(r"\bpomodor\b"), "pomodoro"),
    (re.compile(r"\bmicro fono\b"), "microfono"),
    # abbreviations only right after a number: "5 min", "30 seg", "19 hs"
    (re.compile(r"\b(\d+) mins?\b"), r"\1 minutos"),
    (re.compile(r"\b(\d+) segs?\b"), r"\1 segundos"),
    (re.compile(r"\b(\d+) h(?:s|rs)\b"), r"\1 horas"),
    (re.compile(r"\bpor cien\b"), "por ciento"),
    (re.compile(r"\bshh+\b"), "shh"),
    (re.compile(r"\bchauu+\b"), "chau"),
    (re.compile(r"\bvivorita\b"), "viborita"),
    (re.compile(r"\bbiborita\b"), "viborita"),
    (re.compile(r"\bbivorita\b"), "viborita"),
    (re.compile(r"\btaimer\b|\btymer\b|\btaymer\b|\btajmer\b|\btimmer\b"), "timer"),
    (re.compile(r"\bdispertame\b"), "despertame"),
]


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize(text: str) -> str:
    """Lowercase, drop accents and punctuation, number words -> digits."""
    if not text:
        return ""
    s = strip_accents(text.lower())
    s = s.replace("%", " por ciento ")
    # 7:30 / 7.30 / 7h30 -> 7:30 (clock times keep their colon)
    s = re.sub(r"(\d{1,2})\s*(?::|\.|h)\s*(\d{2})\b", r"\1:\2", s)
    s = re.sub(r"[^a-z0-9: ]+", " ", s)
    s = re.sub(r"(?<!\d):|:(?!\d)", " ", s)
    # "5minutos" -> "5 minutos", "a las7" -> "a las 7"
    s = re.sub(r"(\d)([a-z])", r"\1 \2", s)
    s = re.sub(r"([a-z])(\d)", r"\1 \2", s)
    s = re.sub(r"\s+", " ", s).strip()
    for pattern, repl in _FIXUPS:
        s = pattern.sub(repl, s)
    # "por ciento" must not become "por 100"
    s = words_to_digits(s.replace("por ciento", "porciento")).replace("porciento", "por ciento")
    return s


def strip_edges(s: str) -> str:
    """Remove vocatives, greetings and politeness at both ends (repeatedly)."""
    prev = None
    while prev != s:
        prev = s
        s = _LEADING_RE.sub("", s, count=1).strip()
        s = _TRAILING_RE.sub("", s, count=1).strip()
    return s


def clean_utterance(text: str) -> str:
    """normalize() + strip fillers + strip "can you tell me" prefixes."""
    s = strip_edges(normalize(text))
    prev = None
    while prev != s:
        prev = s
        s = _ASK_RE.sub("", s, count=1).strip()
        s = strip_edges(s)
    return s


_ACCENT_CLASSES = {
    "a": "[aáàäâ]",
    "e": "[eéèëê]",
    "i": "[iíìïî]",
    "o": "[oóòöô]",
    "u": "[uúùüû]",
    "n": "[nñ]",
    "c": "[cç]",
}


def recover_original(fragment: str, original: str) -> str:
    """Find a normalized fragment back in the original text, keeping accents/case.

    recover_original("llame a mama", "Recordame en 10 minutos que llame a mamá.")
        -> "llame a mamá"
    Falls back to the fragment itself when it cannot be located (for example
    when it contained number words converted to digits).
    """
    fragment = fragment.strip()
    if not fragment:
        return fragment
    parts = []
    for word in fragment.split():
        parts.append("".join(_ACCENT_CLASSES.get(ch, re.escape(ch)) for ch in word))
    pattern = r"(?<![\w])" + r"[\s,;:.¡!¿?\"'-]+".join(parts) + r"(?![\w])"
    m = re.search(pattern, original, flags=re.IGNORECASE)
    if not m:
        return fragment
    return m.group(0)
