"""Matcher, normalization and time parsing for Clawdin's deterministic intents.

No network, no xiaozhi-server needed:
    D:\\clawdin\\.venv\\Scripts\\python.exe -m pytest D:\\clawdin\\server\\tests\\test_intents.py -q
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.intents.matcher import match_intent  # noqa: E402
from clawdin.intents.normalize import clean_utterance, normalize, recover_original  # noqa: E402
from clawdin.intents.numbers import words_to_digits  # noqa: E402
from clawdin.intents.timeparse import (  # noqa: E402
    ClockSpec,
    format_duration,
    parse_clock,
    parse_duration,
    resolve_clock,
    speak_clock,
    speak_date,
    speak_time_sentence,
)

ART = timezone(timedelta(hours=-3))

# (utterance as the ASR might deliver it, expected intent, expected slot subset)
POSITIVE = [
    # hora
    ("¿Qué hora es?", "time", {}),
    ("que hora es", "time", {}),
    ("¿Qué horas son?", "time", {}),
    ("Hola Clawdin, ¿qué hora es?", "time", {}),
    ("Che, ¿me decís la hora?", "time", {}),
    ("¿Sabés qué hora es?", "time", {}),
    ("¿Me podés decir qué hora es, por favor?", "time", {}),
    ("¿Tenés hora?", "time", {}),
    ("La hora", "time", {}),
    ("Clodin qué hora es", "time", {}),
    # fecha / día
    ("¿Qué día es hoy?", "date", {"what": "date", "day_offset": 0}),
    ("¿Qué fecha es hoy?", "date", {"what": "date", "day_offset": 0}),
    ("¿A cuánto estamos?", "date", {"what": "date", "day_offset": 0}),
    ("¿Qué día es mañana?", "date", {"what": "date", "day_offset": 1}),
    ("Ayer qué día fue", "date", {"what": "date", "day_offset": -1}),
    ("¿En qué año estamos?", "date", {"what": "year"}),
    ("¿Qué día de la semana es hoy?", "date", {"what": "date", "day_offset": 0}),
    # timers
    ("Poné un timer de 5 minutos", "timer_start", {"seconds": 300}),
    ("Pone un timer de cinco minutos.", "timer_start", {"seconds": 300}),
    ("Poneme un taimer de 10 minutitos", "timer_start", {"seconds": 600}),
    ("Avisame en media hora", "timer_start", {"seconds": 1800, "style": "remind"}),
    ("Avisame dentro de 20 minutos", "timer_start", {"seconds": 1200}),
    ("Timer de una hora y media", "timer_start", {"seconds": 5400}),
    ("Poné un temporizador de 1 hora 15", "timer_start", {"seconds": 4500}),
    ("Timer de 30 segundos", "timer_start", {"seconds": 30}),
    ("Poné un timer de un minuto y medio", "timer_start", {"seconds": 90}),
    ("Poné un timer de veinticinco minutos", "timer_start", {"seconds": 1500}),
    ("Poné una alarma en 15 minutos", "timer_start", {"seconds": 900}),
    ("Poneme un timer de 12 minutos para los fideos", "timer_start",
     {"seconds": 720, "label": "los fideos", "label_marker": "para"}),
    ("Recordame en 10 minutos que llame a mamá", "timer_start",
     {"seconds": 600, "label": "llame a mama", "label_marker": "que"}),
    ("¿Me ponés un timer de un cuarto de hora?", "timer_start", {"seconds": 900}),
    ("Despertame en 20 minutos", "timer_start", {"seconds": 1200}),
    ("Poné un timer", "timer_ask", {}),
    ("Cancelá el timer", "timer_cancel", {}),
    ("Sacá el temporizador", "timer_cancel", {}),
    ("¿Cuánto falta?", "timer_status", {}),
    ("¿Cuánto le falta al timer?", "timer_status", {}),
    # alarmas
    ("Poné una alarma a las 7", "alarm_set", {"clock": ClockSpec(7, 0, None)}),
    ("Poneme una alarma para las siete y media", "alarm_set", {"clock": ClockSpec(7, 30, None)}),
    ("Despertame mañana a las 7 de la mañana", "alarm_set",
     {"clock": ClockSpec(7, 0, "manana"), "day_offset": 1}),
    ("Alarma a las 6:45", "alarm_set", {"clock": ClockSpec(6, 45, None)}),
    ("Despertame a las ocho menos cuarto", "alarm_set", {"clock": ClockSpec(7, 45, None)}),
    ("Poné la alarma a las 10 de la noche", "alarm_set", {"clock": ClockSpec(10, 0, "noche")}),
    ("Alarma 7 y media", "alarm_set", {"clock": ClockSpec(7, 30, None)}),
    ("Alarma 5 minutos", "timer_start", {"seconds": 300}),
    ("Avisame a las 5", "alarm_set", {"clock": ClockSpec(5, 0, None)}),
    ("Poné una alarma", "alarm_ask", {}),
    ("Cancelá la alarma", "alarm_cancel", {}),
    ("Apagá la alarma", "alarm_cancel", {}),
    # volumen
    ("Subí el volumen", "volume", {"direction": 1, "amount": "normal"}),
    ("Bajá un poco el volumen", "volume", {"direction": -1, "amount": "small"}),
    ("Subile un toque", "volume", {"direction": 1, "amount": "small"}),
    ("Volumen al 50", "volume", {"value": 50}),
    ("Poné el volumen en treinta", "volume", {"value": 30}),
    ("Volumen al 80%", "volume", {"value": 80}),
    ("Volumen al máximo", "volume", {"extreme": "max"}),
    ("Bajá el volumen al mínimo", "volume", {"extreme": "min"}),
    ("Hablá más fuerte", "volume", {"direction": 1}),
    ("Más bajito", "volume", {"direction": -1}),
    ("Estás muy fuerte", "volume", {"direction": -1}),
    ("¿Me subís el volumen?", "volume", {"direction": 1}),
    ("El volumen está muy bajo", "volume", {"direction": 1}),
    # brillo
    ("Subí el brillo", "brightness", {"direction": 1}),
    ("Bajá el brillo de la pantalla", "brightness", {"direction": -1}),
    ("Brillo al 40", "brightness", {"value": 40}),
    ("Más brillo", "brightness", {"direction": 1}),
    ("Poné la pantalla más oscura", "brightness", {"direction": -1}),
    ("Brillo al máximo", "brightness", {"extreme": "max"}),
    # clima
    ("¿Qué clima hace?", "weather", {"kind": "general", "day_offset": 0, "location": None}),
    ("¿Cómo está el tiempo?", "weather", {"kind": "general"}),
    ("¿Va a llover?", "weather", {"kind": "rain", "day_offset": 0}),
    ("¿Va a llover mañana?", "weather", {"kind": "rain", "day_offset": 1}),
    ("Fijate si va a llover hoy", "weather", {"kind": "rain", "day_offset": 0}),
    ("¿Llevo paraguas?", "weather", {"kind": "rain"}),
    ("¿Qué temperatura hace afuera?", "weather", {"kind": "temperature", "location": None}),
    ("¿Hace frío?", "weather", {"kind": "temperature"}),
    ("El pronóstico para mañana", "weather", {"kind": "general", "day_offset": 1}),
    ("¿Cómo está el clima en Mar del Plata?", "weather", {"location": "mar del plata"}),
    ("¿Qué tiempo hace en Córdoba?", "weather", {"location": "cordoba"}),
    ("¿Cómo va a estar mañana?", "weather", {"day_offset": 1}),
    # chau / callate / micrófono
    ("Chau", "exit", {"flavor": "bye"}),
    ("Chau Clawdin", "exit", {"flavor": "bye"}),
    ("Nos vemos", "exit", {"flavor": "bye"}),
    ("Bueno, gracias, chau", "exit", {"flavor": "bye"}),
    ("Hasta mañana", "exit", {"flavor": "bye"}),
    ("Me voy a dormir", "exit", {"flavor": "sleep"}),
    ("Eso es todo", "exit", {"flavor": "done"}),
    ("Callate", "stop", {}),
    ("¡Silencio!", "stop", {}),
    ("Basta", "stop", {}),
    ("Pará de hablar", "stop", {}),
    ("Shhh", "stop", {}),
    ("Silenciá el micrófono", "mic_mute", {}),
    ("Apagá el micro", "mic_mute", {}),
    ("Dejá de escucharme", "mic_mute", {}),
    # pomodoro / juegos
    ("Poné un pomodoro", "pomodoro_start", {"minutes": None}),
    ("Arrancá un pomodoro de 50 minutos", "pomodoro_start", {"minutes": 50}),
    ("Pomodoro de una hora", "pomodoro_start", {"minutes": 60}),
    ("Modo foco", "pomodoro_start", {"minutes": None}),
    ("Cancelá el pomodoro", "pomodoro_stop", {}),
    ("Juguemos a la viborita", "game_start", {"name": "snake"}),
    ("¿Jugamos a la vivorita?", "game_start", {"name": "snake"}),
    ("Quiero jugar al snake", "game_start", {"name": "snake"}),
]

# Must NOT match: these go to the LLM (or are simply not commands).
NEGATIVE = [
    "¿Qué hora es en Japón?",
    "Contame un chiste",
    "¿A qué hora juega Boca?",
    "¿A qué hora sale el sol?",
    "¿Cuántas horas faltan para el viernes?",
    "¿Qué día cae Navidad?",
    "¿Qué día es el día de la madre?",
    "¿Qué tiempo tengo para terminar esto?",
    "¿Cuánto tiempo tarda en compilar?",
    "Hace frío en la oficina",
    "¿Cómo está el tiempo de respuesta del servidor?",
    "Hablame del cambio climático",
    "¿Cómo se dice chau en inglés?",
    "Chau, ¿qué calor hace hoy, no?",
    "Me voy de vacaciones a Bariloche",
    "Callate y escuchame",
    "Basta de chistes, contame algo serio",
    "Pará que te cuento algo",
    "¿Para qué sirve un pomodoro?",
    "¿Qué es un pomodoro?",
    "Juguemos a algo",
    "Juguemos a las adivinanzas",
    "¿Qué es una víbora?",
    "Recordame que compre pan",
    "La alarma de incendio no para de sonar",
    "Subí los cambios a git",
    "Bajá las dependencias del proyecto",
    "¿Qué volumen tiene un cubo de 3 metros?",
    "Hola",
    "Gracias",
    "",
    "¿Cuánto falta para Navidad?",
    "Poné música",
    "¿Cómo estás?",
    "Clima para el finde",
    "¿Qué tiempo va a hacer el fin de semana?",
    "Despertame mañana",
    "Timer para las 5",
    "Apagá la pantalla",
    "Bajale un cambio",
    "Subí la foto al drive",
    "¿Y mañana?",
]


def _ids(cases):
    return [c[0] if isinstance(c, tuple) else c for c in cases]


@pytest.mark.parametrize("utterance,intent,slots", POSITIVE, ids=_ids(POSITIVE))
def test_positive_utterances(utterance, intent, slots):
    m = match_intent(utterance)
    assert m is not None, f"no matcheó: {utterance!r} (limpio: {clean_utterance(utterance)!r})"
    assert m.name == intent, f"{utterance!r} -> {m.name} {m.slots}"
    for key, value in slots.items():
        assert m.slots.get(key) == value, f"{utterance!r}: slot {key}={m.slots.get(key)!r}, esperaba {value!r}"


@pytest.mark.parametrize("utterance", NEGATIVE, ids=[u or "<vacío>" for u in NEGATIVE])
def test_near_misses_go_to_llm(utterance):
    m = match_intent(utterance)
    assert m is None, f"{utterance!r} no debería matchear, dio {m}"


def test_corpus_size():
    assert len(POSITIVE) + len(NEGATIVE) >= 60
    assert len(NEGATIVE) >= 20


# ------------------------------------------------------------------ normalization

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("¿Qué hora es?", "que hora es"),
        ("Poné un timer de cinco minutos.", "pone un timer de 5 minutos"),
        ("Volumen al 50%", "volumen al 50 por ciento"),
        ("Alarma a las 7.30", "alarma a las 7:30"),
        ("timer de 5min", "timer de 5 minutos"),
        ("alarma a las 19hs", "alarma a las 19 horas"),
        ("volumen al min", "volumen al min"),
        ("Avisame en treinta y cinco minutos", "avisame en 35 minutos"),
        ("ciento veinte segundos", "120 segundos"),
        ("POMO DORO", "pomodoro"),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Hola Clawdin, ¿qué hora es?", "que hora es"),
        ("Che Clawdin, ¿me podés decir la hora porfa?", "la hora"),
        ("Bueno dale, poné un timer de 5 minutos, gracias", "pone un timer de 5 minutos"),
        ("Claudin, ¿va a llover, no?", "va a llover"),
    ],
)
def test_clean_utterance(raw, expected):
    assert clean_utterance(raw) == expected


def test_words_to_digits_keeps_articles():
    assert words_to_digits("un timer de una hora") == "un timer de una hora"
    assert words_to_digits("cuarenta y cinco minutos") == "45 minutos"
    assert words_to_digits("dos horas y media") == "2 horas y media"


def test_recover_original_keeps_accents():
    assert recover_original("llame a mama", "Recordame en 10 minutos que llame a mamá.") == "llame a mamá"
    assert recover_original("cordoba", "¿Qué tiempo hace en Córdoba?") == "Córdoba"
    assert recover_original("no existe", "nada que ver") == "no existe"


# ------------------------------------------------------------------ durations & clock

@pytest.mark.parametrize(
    "text,seconds",
    [
        ("5 minutos", 300),
        ("de 5 minutos", 300),
        ("media hora", 1800),
        ("una hora y media", 5400),
        ("hora y media", 5400),
        ("2 horas y 10 minutos", 7800),
        ("1 hora 15", 4500),
        ("un cuarto de hora", 900),
        ("3 cuartos de hora", 2700),
        ("minuto y medio", 90),
        ("45 segundos", 45),
        ("10", 600),
        ("en unos 10 minutitos", 600),
    ],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "los fideos", "un rato", "0 minutos", "h"])
def test_parse_duration_rejects(text):
    assert parse_duration(text) is None


@pytest.mark.parametrize(
    "seconds,spoken",
    [
        (300, "5 minutos"),
        (60, "un minuto"),
        (90, "un minuto y medio"),
        (1800, "media hora"),
        (3600, "una hora"),
        (5400, "una hora y media"),
        (7800, "2 horas y 10 minutos"),
        (30, "30 segundos"),
    ],
)
def test_format_duration(seconds, spoken):
    assert format_duration(seconds) == spoken


@pytest.mark.parametrize(
    "text,spec",
    [
        ("a las 7", ClockSpec(7, 0, None)),
        ("las 7 y media", ClockSpec(7, 30, None)),
        ("7:45", ClockSpec(7, 45, None)),
        ("8 menos cuarto", ClockSpec(7, 45, None)),
        ("la una menos cuarto", ClockSpec(12, 45, None)),
        ("19 horas", ClockSpec(19, 0, None)),
        ("7 de la tarde", ClockSpec(7, 0, "tarde")),
        ("la una y 10", ClockSpec(1, 10, None)),
        ("medianoche", ClockSpec(0, 0, "noche")),
    ],
)
def test_parse_clock(text, spec):
    assert parse_clock(text) == spec


def test_resolve_clock_picks_next_occurrence():
    morning = datetime(2026, 10, 4, 9, 0, tzinfo=ART)
    night = datetime(2026, 10, 4, 22, 0, tzinfo=ART)
    assert resolve_clock(ClockSpec(7, 0), night) == (7, 0)
    assert resolve_clock(ClockSpec(7, 0), morning) == (19, 0)
    assert resolve_clock(ClockSpec(7, 0, "manana"), morning) == (7, 0)
    assert resolve_clock(ClockSpec(10, 0, "noche"), morning) == (22, 0)
    assert resolve_clock(ClockSpec(12, 0, "noche"), morning) == (0, 0)


@pytest.mark.parametrize(
    "hour,minute,spoken",
    [
        (15, 20, "las tres y 20 de la tarde"),
        (13, 15, "la una y cuarto de la tarde"),
        (7, 30, "las siete y media de la mañana"),
        (12, 45, "la una menos cuarto de la tarde"),
        (23, 45, "las doce menos cuarto de la noche"),
        (12, 0, "las doce del mediodía"),
        (3, 5, "las tres y 5 de la madrugada"),
    ],
)
def test_speak_clock(hour, minute, spoken):
    assert speak_clock(hour, minute) == spoken


def test_speak_time_sentence_and_date():
    assert speak_time_sentence(datetime(2026, 10, 4, 15, 20, tzinfo=ART)) == "Son las tres y 20 de la tarde."
    assert speak_time_sentence(datetime(2026, 10, 4, 13, 0, tzinfo=ART)) == "Es la una en punto de la tarde."
    assert speak_date(datetime(2026, 10, 4).date()) == "domingo 4 de octubre"
    assert speak_date(datetime(2026, 11, 1).date()) == "domingo primero de noviembre"
