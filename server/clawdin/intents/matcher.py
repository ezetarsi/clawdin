"""Deterministic intent matcher for Rioplatense Spanish (zero LLM tokens).

Patterns are anchored to the WHOLE cleaned utterance (after stripping
vocatives, greetings and politeness). Anything with extra content
("¿qué hora es en Japón?", "contame un chiste", "callate y escuchame")
does not match and goes to the LLM as usual.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .normalize import clean_utterance
from .timeparse import ClockSpec, parse_clock, parse_duration


@dataclass
class IntentMatch:
    name: str
    slots: dict[str, Any] = field(default_factory=dict)
    cleaned: str = ""


# ------------------------------------------------------------------ pieces

SET_VERB = (
    r"(?:pone(?:me|le|mos)?|pon(?:me)?|ponga|poner(?:me|le)?|me pones|me pondrias|"
    r"programa(?:me)?|programar(?:me)?|arma(?:me)?|armar(?:me)?|activa(?:me)?|activar(?:me)?|"
    r"setea(?:me)?|setear(?:me)?|configura(?:me)?|configurar(?:me)?|crea(?:me)?|crear(?:me)?|"
    r"inicia(?:me)?|iniciar(?:me)?|arranca(?:me)?|arrancar(?:me)?|larga(?:me)?|largar|"
    r"empeza|empezar|comenza|comenzar|tira(?:me)?|agrega(?:me)?|agregar|quiero|necesito|"
    r"haceme|hace|hacer|dame|mandame)"
)

CANCEL_VERB = (
    r"(?:cancela(?:lo|la|me)?|cancelar|saca(?:lo|la|me)?|sacar|para(?:lo|la)?|parar|"
    r"apaga(?:lo|la|me)?|apagar|borra(?:lo|la|me)?|borrar|frena(?:lo|la)?|frenar|"
    r"detene(?:lo|la)?|detener|quita(?:lo|la|me)?|quitar|elimina(?:lo|la)?|eliminar|"
    r"anula(?:lo|la)?|anular|corta(?:lo|la)?|cortar|termina|terminar|no quiero mas)"
)

_ART = r"(?:el |los |la |las |ese |esa |mi |mis |este |esta )?"

TIMER_NOUNS = r"(?:timer|temporizador|cronometro|cuenta regresiva|recordatorio)"
ALARM_NOUNS = r"(?:alarma|alarmita|despertador)"

UP = (
    r"(?:subi|subir|subime|subile|subis|sube|subilo|subimelo|aumenta|aumentar|aumentame|"
    r"aumentale|levanta|levantale|dale mas|pone mas|poneme mas|mas|me subis)"
)
DOWN = (
    r"(?:baja|bajar|bajame|bajale|bajas|bajalo|bajamelo|disminui|disminuir|disminuile|"
    r"reduci|reducir|reducile|menos|pone menos|poneme menos|dale menos|me bajas)"
)
SETV = (
    r"(?:pone|poneme|ponele|poner|ponelo|me pones|deja|dejame|dejalo|dejar|setea|setear|"
    r"configura|configurar|ajusta|ajustar|cambia|cambiar|lleva|llevalo|llevame|"
    r"subi|subilo|subile|subime|me subis|baja|bajalo|bajale|bajame|me bajas)"
)
AMOUNT = (
    r"(?:un poco mas|un poquito mas|un poco|un poquito|un poquitito|un toque|un cachito|"
    r"apenas|bastante|mucho|un monton|re mucho|mas)"
)
_SMALL_AMOUNTS = {"un poco", "un poquito", "un poquitito", "un toque", "un cachito", "apenas",
                  "un poco mas", "un poquito mas"}
_BIG_AMOUNTS = {"bastante", "mucho", "un monton", "re mucho"}

VOLUME_NOUN = r"(?:el )?(?:volumen|sonido|audio)"
BRIGHT_NOUN = r"(?:(?:el )?(?:brillo(?: de (?:la )?pantalla)?|luz de (?:la )?pantalla)|(?:la )?pantalla)"
MAX_WORDS = r"(?:maximo|max|tope|mango|palo|full|todo)"
MIN_WORDS = r"(?:minimo|min)"
_LEVEL_PREP = r"(?:a|al|en|en el|hasta|hasta el|para el|de)"


def _fm(pattern: str) -> re.Pattern:
    return re.compile(r"^(?:" + pattern + r")$")


# ------------------------------------------------------------------ time/date

_TIME = [
    _fm(r"(?:que )?horas? (?:es|son|tenes|tiene|seria|serian|sera|marca|marcas|tenemos)(?: ahora| ahora mismo)?"),
    _fm(r"(?:la )?hora(?: actual| de ahora)?"),
    _fm(r"tenes (?:la )?hora"),
    _fm(r"cual es la hora(?: actual)?"),
]


def match_time(t: str) -> Optional[IntentMatch]:
    if any(p.match(t) for p in _TIME):
        return IntentMatch("time", {}, t)
    return None


_DAY_WORD = r"(?P<when>hoy|manana|pasado manana|ayer|antes de ayer|anteayer)"
_DATE = [
    _fm(r"(?:a )?que (?:dia|fecha) (?:es|seria|sera|tenemos|estamos|fue|era|cae)(?: " + _DAY_WORD + r")?"),
    _fm(_DAY_WORD + r" (?:que (?:dia|fecha) )?(?:es|era|sera|seria|fue)(?: que (?:dia|fecha))?"),
    _fm(r"(?:a )?que (?:dia|fecha) (?:es|cae) " + _DAY_WORD),
    _fm(r"(?:a|en) que (?:dia|fecha) estamos(?: hoy)?"),
    _fm(r"a cuantos? estamos(?: hoy)?"),
    _fm(r"(?:la )?fecha(?: de hoy| actual)?"),
    _fm(r"que dia de la semana (?:es|sera|cae)(?: " + _DAY_WORD + r")?"),
    _fm(r"que dia(?: " + _DAY_WORD + r")?"),
    _fm(r"(?:el )?dia de hoy"),
]
_YEAR = [_fm(r"(?:en )?que ano (?:es|estamos)(?: hoy)?")]
_MONTH = [_fm(r"(?:en )?que mes (?:es|estamos)(?: hoy)?")]
_DAY_OFFSETS = {
    None: 0,
    "hoy": 0,
    "manana": 1,
    "pasado manana": 2,
    "ayer": -1,
    "antes de ayer": -2,
    "anteayer": -2,
}


def match_date(t: str) -> Optional[IntentMatch]:
    for p in _DATE:
        m = p.match(t)
        if m:
            when = m.groupdict().get("when")
            return IntentMatch("date", {"what": "date", "day_offset": _DAY_OFFSETS[when]}, t)
    if any(p.match(t) for p in _YEAR):
        return IntentMatch("date", {"what": "year", "day_offset": 0}, t)
    if any(p.match(t) for p in _MONTH):
        return IntentMatch("date", {"what": "month", "day_offset": 0}, t)
    return None


# ------------------------------------------------------------------ timers

_TIMER_HEAD = re.compile(
    r"^(?:" + SET_VERB + r" )?(?:un |una |el |la |otro |otra )?(?P<noun>" + TIMER_NOUNS + "|" + ALARM_NOUNS
    + r"|aviso)(?: (?P<tail>.+))?$"
)
_REMIND_HEAD = re.compile(
    r"^(?:avisame|avisa|avisanos|despertame|desperta|llamame|recordame|recorda|me avisas|"
    r"me despertas|me recordas|me llamas|haceme acordar|hace acordar|hablame)"
    r" (?P<tail>(?:en|dentro de|de aca a) .+)$"
)
_LABEL_MARKERS = ("para", "que", "asi", "porque")
MAX_LABEL_WORDS = 8


def _split_duration_and_label(tail: str) -> tuple[Optional[int], Optional[str], Optional[str]]:
    secs = parse_duration(tail)
    if secs:
        return secs, None, None
    words = tail.split()
    for i in range(1, len(words) - 1):
        if words[i] in _LABEL_MARKERS:
            secs = parse_duration(" ".join(words[:i]))
            label = " ".join(words[i + 1:])
            if secs and label and len(label.split()) <= MAX_LABEL_WORDS:
                return secs, label, words[i]
    return None, None, None


def match_timer(t: str) -> Optional[IntentMatch]:
    m = _TIMER_HEAD.match(t)
    if m:
        noun = m.group("noun")
        tail = m.group("tail")
        is_alarm = re.fullmatch(ALARM_NOUNS, noun) is not None
        if not tail:
            if noun == "aviso":
                return None
            return IntentMatch("alarm_ask" if is_alarm else "timer_ask", {}, t)
        secs, label, marker = _split_duration_and_label(tail)
        if secs:
            if is_alarm and not re.match(r"^(?:en|dentro de|de|por)\b", tail) and (
                re.fullmatch(r"\d+", tail) or parse_clock(tail) is not None
            ):
                return None  # "alarma 7" / "alarma 7:30" is a clock time, not a duration
            return IntentMatch(
                "timer_start",
                {"seconds": secs, "label": label, "label_marker": marker, "style": "timer"},
                t,
            )
        return None
    m = _REMIND_HEAD.match(t)
    if m:
        secs, label, marker = _split_duration_and_label(m.group("tail"))
        if secs:
            return IntentMatch(
                "timer_start",
                {"seconds": secs, "label": label, "label_marker": marker, "style": "remind"},
                t,
            )
    return None


_TIMER_CANCEL = _fm(CANCEL_VERB + r" " + _ART + r"(?:timer|timers|temporizador|temporizadores|cuenta regresiva|cronometro|recordatorio|aviso)")
_TIMER_STATUS = [
    _fm(r"cuanto (?:tiempo )?(?:le )?(?:falta|queda|faltan|quedan)(?: (?:al|del|en el|para el|para que termine el|para que suene el) (?:timer|temporizador|cronometro))?"),
    _fm(r"(?:como (?:va|viene)|como anda) el (?:timer|temporizador)"),
]


def match_timer_admin(t: str) -> Optional[IntentMatch]:
    if _TIMER_CANCEL.match(t):
        return IntentMatch("timer_cancel", {}, t)
    if any(p.match(t) for p in _TIMER_STATUS):
        return IntentMatch("timer_status", {}, t)
    return None


# ------------------------------------------------------------------ alarms

_ALARM_HEAD = re.compile(
    r"^(?:" + SET_VERB + r" )?(?:una |la |el |otra )?" + ALARM_NOUNS + r" (?P<tail>.+)$"
)
_WAKE_HEAD = re.compile(
    r"^(?:despertame|desperta|levantame|me despertas|me levantas|llamame|avisame) (?P<tail>.+)$"
)
_ALARM_CANCEL = _fm(CANCEL_VERB + r" " + _ART + r"(?:alarma|alarmas|despertador)(?: de (?:manana|hoy|las .+|la .+))?")


def _alarm_tail(tail: str, allow_bare: bool = False) -> Optional[tuple[ClockSpec, Optional[int]]]:
    s = tail.strip()
    day = None
    m = re.match(r"^(?:para )?(?P<d>pasado manana|manana|hoy)\s+", s)
    if m:
        day = {"hoy": 0, "manana": 1, "pasado manana": 2}[m.group("d")]
        s = s[m.end():]
    s = re.sub(r"\s+de manana$", " de la manana", s)  # "a las 7 de mañana" = morning
    m = re.search(r"\s+(?:para )?(?P<d>pasado manana|manana|hoy)$", s)
    if m and not re.search(r"(?:de la|a la|por la|esta)\s+manana$", s):
        day = {"hoy": 0, "manana": 1, "pasado manana": 2}[m.group("d")]
        s = s[: m.start()]
    if not re.match(r"^(?:a |para |tipo |como a |a eso de )?(?:las |la )", s) and not re.match(r"^\d{1,2}:\d{2}", s):
        if day is None and not allow_bare:
            return None
        s = "las " + s
    spec = parse_clock(s)
    if spec is None:
        return None
    return spec, day


def match_alarm(t: str) -> Optional[IntentMatch]:
    if _ALARM_CANCEL.match(t):
        return IntentMatch("alarm_cancel", {}, t)
    for head in (_ALARM_HEAD, _WAKE_HEAD):
        m = head.match(t)
        if m:
            parsed = _alarm_tail(m.group("tail"), allow_bare=head is _ALARM_HEAD)
            if parsed:
                spec, day = parsed
                return IntentMatch("alarm_set", {"clock": spec, "day_offset": day}, t)
    return None


# ------------------------------------------------------------------ volume / brightness

def _amount_kind(amount: Optional[str]) -> str:
    if amount in _SMALL_AMOUNTS:
        return "small"
    if amount in _BIG_AMOUNTS:
        return "big"
    return "normal"


def _level_patterns(noun: str) -> list[tuple[re.Pattern, Callable[[re.Match], dict]]]:
    val = r"(?P<val>\d{1,3})(?: por ciento)?"
    return [
        (_fm(r"(?:" + SETV + r" )?" + noun + r" " + _LEVEL_PREP + r" " + MAX_WORDS),
         lambda m: {"extreme": "max"}),
        (_fm(r"(?:" + SETV + r" )?" + noun + r" " + _LEVEL_PREP + r" " + MIN_WORDS),
         lambda m: {"extreme": "min"}),
        (_fm(r"(?:" + SETV + r" )?" + noun + r"(?: " + _LEVEL_PREP + r")? " + val),
         lambda m: {"value": min(100, int(m.group("val")))}),
        (_fm(SETV + r" (?:a|al|en|en el|hasta el) " + val + r" " + noun),
         lambda m: {"value": min(100, int(m.group("val")))}),
        (_fm(UP + r"(?: (?P<a1>" + AMOUNT + r"))? " + noun + r"(?: (?P<a2>" + AMOUNT + r"))?"),
         lambda m: {"direction": 1, "amount": _amount_kind(m.group("a1") or m.group("a2"))}),
        (_fm(DOWN + r"(?: (?P<a1>" + AMOUNT + r"))? " + noun + r"(?: (?P<a2>" + AMOUNT + r"))?"),
         lambda m: {"direction": -1, "amount": _amount_kind(m.group("a1") or m.group("a2"))}),
    ]


_VOLUME_PATTERNS = _level_patterns(VOLUME_NOUN) + [
    (_fm(r"(?:habla(?:me)? )?(?P<a1>un poco |un poquito |un toque )?mas (?:fuerte|alto)"),
     lambda m: {"direction": 1, "amount": "small" if m.group("a1") else "normal"}),
    (_fm(r"no te (?:escucho|oigo)(?: bien| nada)?|no se (?:te )?escucha(?: bien| nada)?"),
     lambda m: {"direction": 1, "amount": "normal"}),
    (_fm(r"(?:subile|subilo|subi)(?: (?P<a1>" + AMOUNT + r"))?"),
     lambda m: {"direction": 1, "amount": _amount_kind(m.group("a1"))}),
    (_fm(r"(?:habla(?:me)? )?(?P<a1>un poco |un poquito |un toque )?mas (?:bajo|bajito|suave|despacito de volumen)"),
     lambda m: {"direction": -1, "amount": "small" if m.group("a1") else "normal"}),
    (_fm(r"(?:esta|estas|suena|sonas|hablas) (?:muy |re |demasiado |medio )?(?:fuerte|alto)(?: el volumen)?"),
     lambda m: {"direction": -1, "amount": "normal"}),
    (_fm(r"(?:el )?(?:volumen|sonido) (?:esta|es) (?:muy |re |demasiado |medio )?(?:fuerte|alto)"),
     lambda m: {"direction": -1, "amount": "normal"}),
    (_fm(r"(?:el )?(?:volumen|sonido) (?:esta|es) (?:muy |re |demasiado |medio )?bajo"),
     lambda m: {"direction": 1, "amount": "normal"}),
    (_fm(r"(?:bajale|bajalo|baja)(?: (?P<a1>" + AMOUNT + r"))?"),
     lambda m: {"direction": -1, "amount": _amount_kind(m.group("a1"))}),
]

_BRIGHT_PATTERNS = _level_patterns(BRIGHT_NOUN) + [
    (_fm(r"mas brillo(?: (?P<a1>" + AMOUNT + r"))?"),
     lambda m: {"direction": 1, "amount": _amount_kind(m.group("a1"))}),
    (_fm(r"menos brillo(?: (?P<a1>" + AMOUNT + r"))?"),
     lambda m: {"direction": -1, "amount": _amount_kind(m.group("a1"))}),
    (_fm(r"(?:pone|poneme|deja|dejame) (?:la )?pantalla mas (?:clara|brillante|luminosa)"),
     lambda m: {"direction": 1, "amount": "normal"}),
    (_fm(r"(?:pone|poneme|deja|dejame) (?:la )?pantalla mas (?:oscura|apagada|tenue)"),
     lambda m: {"direction": -1, "amount": "normal"}),
    (_fm(r"(?:la pantalla )?(?:esta|estas) (?:muy |re |demasiado |medio )?(?:brillante|brillosa|fuerte)(?: la pantalla)?"),
     lambda m: {"direction": -1, "amount": "normal"}),
    (_fm(r"(?:el brillo|la pantalla) (?:esta|es) (?:muy |re |demasiado |medio )?(?:alto|fuerte|brillante)"),
     lambda m: {"direction": -1, "amount": "normal"}),
    (_fm(r"(?:el brillo|la pantalla) (?:esta|es) (?:muy |re |demasiado |medio )?(?:bajo|oscura|oscuro)"),
     lambda m: {"direction": 1, "amount": "normal"}),
]


def match_volume(t: str) -> Optional[IntentMatch]:
    for pattern, build in _VOLUME_PATTERNS:
        m = pattern.match(t)
        if m:
            return IntentMatch("volume", build(m), t)
    return None


def match_brightness(t: str) -> Optional[IntentMatch]:
    for pattern, build in _BRIGHT_PATTERNS:
        m = pattern.match(t)
        if m:
            return IntentMatch("brightness", build(m), t)
    return None


# ------------------------------------------------------------------ weather

_W_GENERAL = [
    _fm(r"(?:que|como esta|como va a estar|como estara|como sigue|como viene|que tal(?: esta)?|como anda|como pinta) (?:el )?(?P<noun>clima|tiempo|pronostico)"),
    _fm(r"que (?P<noun>clima|tiempo) (?:hace|hay|tenemos|va a hacer|va a haber|habra|hara)"),
    _fm(r"(?:el )?(?P<noun>clima|pronostico)(?: del tiempo| extendido)?"),
    _fm(r"como esta el dia"),
    _fm(r"que dice el (?P<noun>pronostico)"),
]
_W_DAY_REQUIRED = [_fm(r"como va a estar(?: el dia)?"), _fm(r"como viene(?: el dia)?")]
_W_RAIN = [
    _fm(r"(?:si )?(?:va|vas) a llover"),
    _fm(r"(?:si )?(?:llueve|esta lloviendo|va a estar lloviendo)"),
    _fm(r"(?:si )?hay (?:pronostico de |chances de |probabilidad de )?(?:lluvia|tormenta)"),
    _fm(r"(?:si )?(?:va a haber|habra|viene|se viene) (?:la )?(?:lluvia|tormenta)"),
    _fm(r"(?:llevo|tengo que llevar|necesito|hace falta|me llevo|llevar) (?:el |un )?paraguas"),
]
_W_TEMP = [
    _fm(r"(?:que|cuanta) (?P<noun>temperatura) (?:hace|hay|tenemos|va a hacer|va a haber|habra)"),
    _fm(r"cuantos grados (?:hace|hay|tenemos|va a hacer|va a haber)"),
    _fm(r"(?:la )?(?P<noun>temperatura)"),
    _fm(r"(?:si )?(?:hace|va a hacer) (?:mucho |re )?(?:frio|calor|fresco)"),
    _fm(r"(?:que|cual es la|la) (?:sensacion termica|termica)"),
]
_W_STRIP = [
    (re.compile(r" pasado manana "), "day2"),
    (re.compile(r" (?:esta|a la|por la|de la) (?:manana|tarde|noche) "), "part"),
    (re.compile(r" manana "), "day1"),
    (re.compile(r" (?:de |para )?hoy "), "day0"),
    (re.compile(r" (?:ahora mismo|ahora|en este momento|afuera|aca afuera|por aca|aca|aqui|en la calle) "), "here"),
]
LOCAL_PLACES = {
    "la oficina", "oficina", "casa", "mi casa", "la casa", "el laburo", "laburo", "el trabajo",
    "trabajo", "la pieza", "mi pieza", "el cuarto", "mi cuarto", "la cocina", "el living",
    "el bano", "la habitacion", "mi habitacion", "el escritorio", "el auto", "la compu",
    "la computadora", "el servidor", "la pc", "el depto", "el departamento",
}
# "clima para el finde": not a place, and not something we forecast -> LLM.
NOT_PLACES_RE = re.compile(
    r"^(?:el |la |este |esta |los )?(?:finde|fin de semana|semana|lunes|martes|miercoles|jueves|viernes|"
    r"sabado|domingo|mes|verano|invierno|otono|primavera|feriado)(?: que viene| proximo)?$"
)
HERE_PLACES = {"la calle", "la ciudad", "mi ciudad", "mi zona", "la zona", "mi barrio", "el barrio", "aca", "aqui"}


def _weather_core(core: str, day: Optional[int]) -> Optional[tuple[str, Optional[str]]]:
    """Return (kind, noun) when ``core`` is a weather question."""
    for kind, patterns in (("general", _W_GENERAL), ("rain", _W_RAIN), ("temperature", _W_TEMP)):
        for p in patterns:
            m = p.match(core)
            if m:
                return kind, m.groupdict().get("noun")
    if day:
        for p in _W_DAY_REQUIRED:
            if p.match(core):
                return "general", None
    return None


def match_weather(t: str) -> Optional[IntentMatch]:
    s = f" {t} "
    day: Optional[int] = None
    for pattern, tag in _W_STRIP:
        if pattern.search(s):
            s = pattern.sub(" ", s)
            if tag.startswith("day"):
                day = int(tag[3])
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:y |y para |para )", "", s)
    s = re.sub(r"\s+(?:de|para|del dia|del|el dia|que viene)$", "", s).strip()
    if not s:
        return None

    found = _weather_core(s, day)
    location = None
    if found is None:
        m = re.match(r"^(?P<core>.+?) (?P<prep>en|de|para) (?P<loc>[a-z][a-z ]*)$", s)
        if not m:
            return None
        found = _weather_core(m.group("core"), day)
        if found is None:
            return None
        kind, noun = found
        if noun == "tiempo" and m.group("prep") != "en":
            return None
        if kind in ("rain", "temperature") and noun is None and m.group("prep") != "en":
            return None
        location = m.group("loc").strip()
        if location in LOCAL_PLACES or NOT_PLACES_RE.match(location) or len(location.split()) > 4:
            return None
        if location in HERE_PLACES:
            location = None
    kind, _noun = found
    return IntentMatch("weather", {"kind": kind, "day_offset": day or 0, "location": location}, t)


# ------------------------------------------------------------------ session control

_EXIT_BYE = _fm(
    r"chau|chao|chau chau|adios|bye|bye bye|bai|nos vemos|nos re vemos|"
    r"nos vemos (?:despues|luego|manana|mas tarde|al rato|pronto|en un rato|la proxima)|"
    r"hasta luego|hasta manana|hasta la proxima|hasta pronto|hasta despues|hasta la vista|"
    r"me voy|me tengo que ir|me fui|me las tomo|"
    r"chau (?:gracias|nos vemos|hasta luego)|nos vemos chau|gracias chau"
)
_EXIT_DONE = _fm(r"nada mas|eso es todo|eso era todo|eso nomas|terminamos|listo eso es todo|apagate|desconectate")
_EXIT_SLEEP = _fm(
    r"me voy a (?:dormir|acostar|mimir|la cama)|anda a dormir|a dormir|andate a dormir|"
    r"(?:chau )?buenas noches chau|chau buenas noches|a mimir"
)
_STOP = _fm(
    r"callate|calla|cayate|callate la boca|cerra la boca|silencio|shh|sh|basta|para|pare|parale|"
    r"para de hablar|deja de hablar|no hables mas|no hables|cortala|corta|ya esta|ya fue|suficiente|"
    r"stop|alto|calladito|callado|callate un poco|silencio un poco|un poco de silencio|para un poco|"
    r"basta basta|ya basta|ok basta|shh callate|callate callate"
)
_MIC_MUTE = [
    _fm(r"(?:silencia|silenciar|apaga|apagar|desactiva|desactivar|mutea|mutear|cerra|cerrar|corta|cortar|"
        r"deshabilita|deshabilitar)(?:me|le|te)? (?:el |tu |los |tus )?(?:microfono|microfonos|micro|mic)"),
    _fm(r"muteate|mutearte|ponete en mute|pone(?:te)? (?:el )?mute|modo privado|modo privacidad|"
        r"(?:deja|para) de escuchar(?:me)?|no (?:me )?escuches(?: mas)?|tapate los oidos"),
]


def match_session(t: str) -> Optional[IntentMatch]:
    if _STOP.match(t):
        return IntentMatch("stop", {}, t)
    if _EXIT_SLEEP.match(t):
        return IntentMatch("exit", {"flavor": "sleep"}, t)
    if _EXIT_BYE.match(t):
        return IntentMatch("exit", {"flavor": "bye"}, t)
    if _EXIT_DONE.match(t):
        return IntentMatch("exit", {"flavor": "done"}, t)
    if any(p.match(t) for p in _MIC_MUTE):
        return IntentMatch("mic_mute", {}, t)
    return None


# ------------------------------------------------------------------ focus & games

_POMODORO = re.compile(
    r"^(?:" + SET_VERB + r" |empecemos |arranquemos |hagamos |vamos con |iniciemos |dale con )?"
    r"(?:un |el |una |otro )?(?:pomodoro|modo (?:foco|concentracion|focus|estudio))(?: (?P<tail>.+))?$"
)
_POMODORO_STOP = _fm(CANCEL_VERB + r" " + _ART + r"(?:pomodoro|modo (?:foco|concentracion|focus|estudio))")

_GAME_VERB = (
    r"(?:juguemos|jugamos|quiero jugar|vamos a jugar|podemos jugar|a jugar|jugar|dale juguemos|"
    r"pone|poneme|abri|abrime|arranca|inicia|empeza|empecemos)"
)
_GAMES = [
    _fm(_GAME_VERB + r" (?:a la |al |a |el |la |un )?(?:juego de la |juego del |jueguito de la )?"
        r"(?:viborita|vibora|snake|culebrita|serpiente)"),
    _fm(r"(?:la )?(?:viborita|snake|culebrita)"),
    _fm(r"(?:el )?(?:juego|jueguito) de la (?:viborita|vibora|culebrita)"),
]


def match_focus_and_games(t: str) -> Optional[IntentMatch]:
    if _POMODORO_STOP.match(t):
        return IntentMatch("pomodoro_stop", {}, t)
    m = _POMODORO.match(t)
    if m:
        tail = m.group("tail")
        if not tail:
            return IntentMatch("pomodoro_start", {"minutes": None}, t)
        secs = parse_duration(tail)
        if secs:
            return IntentMatch("pomodoro_start", {"minutes": max(1, round(secs / 60))}, t)
        return None
    if any(p.match(t) for p in _GAMES):
        return IntentMatch("game_start", {"name": "snake"}, t)
    return None


# ------------------------------------------------------------------ entry point

MATCHERS: list[Callable[[str], Optional[IntentMatch]]] = [
    match_session,
    match_focus_and_games,
    match_timer_admin,
    match_alarm,
    match_timer,
    match_volume,
    match_brightness,
    match_time,
    match_date,
    match_weather,
]


def match_cleaned(t: str) -> Optional[IntentMatch]:
    if not t:
        return None
    for matcher in MATCHERS:
        result = matcher(t)
        if result is not None:
            return result
    return None


def match_intent(text: str) -> Optional[IntentMatch]:
    """Match a raw ASR utterance. Returns None when it should go to the LLM."""
    return match_cleaned(clean_utterance(text))
