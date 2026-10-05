"""Engine: utterance -> IntentResult (replies, device tool calls, weather), no network."""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import random  # noqa: E402

from clawdin.intents import ClawdinIntents, IntentsConfig, OpenMeteoClient, SessionState  # noqa: E402
from clawdin.intents.emotions import EMOJI_MAP, starts_with_known_emoji  # noqa: E402
from clawdin.intents.engine import timer_status_reply  # noqa: E402
from clawdin.intents.result import DeviceToolCall, ToolOutcome  # noqa: E402

ART = timezone(timedelta(hours=-3))
NOW = datetime(2026, 10, 4, 15, 20, tzinfo=ART)  # domingo

FORECAST = {
    "current": {
        "time": "2026-10-04T15:15",
        "temperature_2m": 18.4,
        "apparent_temperature": 17.1,
        "weather_code": 3,
        "is_day": 1,
        "precipitation": 0.0,
    },
    "daily": {
        "time": ["2026-10-04", "2026-10-05", "2026-10-06"],
        "weather_code": [3, 61, 0],
        "temperature_2m_max": [21.6, 17.2, 24.0],
        "temperature_2m_min": [12.1, 11.0, 13.4],
        "precipitation_probability_max": [10, 75, 0],
    },
}
CORDOBA = {"results": [{"name": "Córdoba", "latitude": -31.41, "longitude": -64.18, "country": "Argentina",
                        "country_code": "AR", "admin1": "Córdoba"}]}
MADRID = {"results": [{"name": "Madrid", "latitude": 40.42, "longitude": -3.70, "country": "España", "country_code": "ES"}]}


class FakeFetch:
    """Stands in for the HTTP layer: records calls, returns canned Open-Meteo JSON."""

    def __init__(self, forecast=FORECAST, places=None, fail=False):
        self.forecast = forecast
        self.places = places if places is not None else {"córdoba": CORDOBA, "cordoba": CORDOBA, "madrid": MADRID}
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, url, params, timeout):
        self.calls.append((url, dict(params)))
        if self.fail:
            raise OSError("sin red")
        if "geocoding" in url:
            found = self.places.get(params["name"].lower(), {"generationtime_ms": 0.1})
            wanted = params.get("countryCode")
            if wanted and found.get("results") and found["results"][0].get("country_code") != wanted:
                return {"generationtime_ms": 0.1}
            return found
        return self.forecast


def make_engine(fetch=None, config=None, clock=NOW):
    cfg = config or IntentsConfig()
    fetch = fetch or FakeFetch()
    weather = OpenMeteoClient(cfg.weather, timezone=cfg.timezone, fetch_json=fetch)
    t = [1000.0]
    engine = ClawdinIntents(cfg, clock=lambda: clock, weather_client=weather, rng=random.Random(1), monotonic=lambda: t[0])
    engine._fake_time = t  # tests advance it
    return engine, fetch


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ replies

REPLY_CASES = [
    ("¿Qué hora es?", "time", "🙂 Son las tres y 20 de la tarde.", []),
    ("¿Qué día es hoy?", "date", "🙂 Hoy es domingo 4 de octubre.", []),
    ("¿Qué día es mañana?", "date", "🙂 Mañana es lunes 5 de octubre.", []),
    ("¿En qué año estamos?", "date", "🙂 Estamos en 2026.", []),
    ("Poné un timer de 5 minutos", "timer_start", "😉 Listo, timer de 5 minutos.",
     [("self.timer.start", {"seconds": 300})]),
    ("Avisame en media hora", "timer_start", "😉 Dale, te aviso en media hora.",
     [("self.timer.start", {"seconds": 1800})]),
    ("Poneme un timer de 12 minutos para los fideos", "timer_start", "😉 Listo, timer de 12 minutos para los fideos.",
     [("self.timer.start", {"seconds": 720, "label": "los fideos"})]),
    ("Recordame en 10 minutos que llame a mamá", "timer_start", "😉 Dale, te aviso en 10 minutos.",
     [("self.timer.start", {"seconds": 600, "label": "llame a mamá"})]),
    ("Poné una alarma a las 7 y media de la mañana", "alarm_set", "😉 Listo, alarma para mañana a las siete y media de la mañana.",
     [("self.alarm.set", {"hour": 7, "minute": 30, "seconds_from_now": 58200})]),
    ("Poné una alarma a las 8 de la noche", "alarm_set", "😉 Listo, alarma para las ocho de la noche.",
     [("self.alarm.set", {"hour": 20, "minute": 0, "seconds_from_now": 16800})]),
    ("Volumen al 50", "volume", "🙂 Volumen al 50.", [("self.audio_speaker.set_volume", {"volume": 50})]),
    ("Volumen al máximo", "volume", "😎 Volumen al máximo.", [("self.audio_speaker.set_volume", {"volume": 100})]),
    ("Brillo al mínimo", "brightness", "😌 Brillo al mínimo.", [("self.screen.set_brightness", {"brightness": 5})]),
    ("Poné un pomodoro", "pomodoro_start", "😌 Pomodoro de 25 minutos. Te aviso cuando termine.",
     [("self.clawdin.start_pomodoro", {"minutes": 25})]),
    ("Pomodoro de 50", "pomodoro_start", "😌 Pomodoro de 50 minutos. Te aviso cuando termine.",
     [("self.clawdin.start_pomodoro", {"minutes": 50})]),
    ("Juguemos a la viborita", "game_start", "😆 ¡Dale, juguemos a la viborita!", [("self.game.start", {"name": "snake"})]),
    ("Silenciá el micrófono", "mic_mute", "😶 Listo, micrófono apagado. Tocame para volver a escucharte.",
     [("self.microphone.mute", {})]),
    ("Me voy a dormir", "exit", "😴 ¡Que descanses!", []),
    ("Cancelá el timer", "timer_cancel", "🙂 Listo, saqué el timer.", [("self.timer.cancel", {})]),
]


@pytest.mark.parametrize("utterance,intent,reply,calls", REPLY_CASES, ids=[c[0] for c in REPLY_CASES])
def test_replies_and_tool_calls(utterance, intent, reply, calls):
    engine, _ = make_engine()
    r = run(engine.handle(utterance, SessionState()))
    assert r is not None
    assert r.intent == intent
    assert r.skip_llm is True
    assert r.reply == reply
    assert [(c.name, c.arguments) for c in r.tool_calls] == calls


def test_every_reply_starts_with_server_emoji():
    engine, _ = make_engine()
    for utterance, *_ in REPLY_CASES:
        r = run(engine.handle(utterance, SessionState()))
        assert starts_with_known_emoji(r.reply), r.reply
        if r.failure_reply:
            assert starts_with_known_emoji(r.failure_reply), r.failure_reply
        assert r.emotion in EMOJI_MAP.values()


def test_no_match_returns_none():
    engine, fetch = make_engine()
    for text in ["¿Qué hora es en Japón?", "Contame un chiste", "", "   "]:
        assert run(engine.handle(text, SessionState())) is None
    assert fetch.calls == []


def test_session_flags():
    engine, _ = make_engine()
    stop = run(engine.handle("Callate", SessionState()))
    assert stop.reply == "" and stop.stop_speaking and stop.end_session
    bye = run(engine.handle("Chau", SessionState()))
    assert bye.end_session and not bye.stop_speaking and bye.reply.startswith("😉")
    pomo = run(engine.handle("Poné un pomodoro", SessionState()))
    assert pomo.end_session
    time_ = run(engine.handle("¿Qué hora es?", SessionState()))
    assert not time_.end_session


def test_stop_can_keep_session_open():
    engine, _ = make_engine(config=IntentsConfig.from_dict({"stop_closes_session": False}))
    assert run(engine.handle("Silencio", SessionState())).end_session is False


def test_timer_too_long_is_refused_without_tool_call():
    engine, _ = make_engine()
    r = run(engine.handle("Poné un timer de 48 horas", SessionState()))
    assert r.intent == "timer_start" and r.tool_calls == []
    assert r.reply == "🤔 Uy, es mucho. Puedo hasta 24 horas."


def test_pomodoro_is_clamped():
    engine, _ = make_engine()
    r = run(engine.handle("Pomodoro de 5 horas", SessionState()))
    assert r.tool_calls[0].arguments == {"minutes": 120}


def test_alarm_tomorrow_morning_and_bare_time():
    engine, _ = make_engine()
    r = run(engine.handle("Despertame mañana a las 7", SessionState()))
    assert r.tool_calls[0].arguments["hour"] == 7
    assert r.reply == "😉 Listo, alarma para mañana a las siete de la mañana."
    r = run(engine.handle("Alarma 6:30", SessionState()))
    assert (r.tool_calls[0].arguments["hour"], r.tool_calls[0].arguments["minute"]) == (18, 30)


# ------------------------------------------------------------------ follow-ups

def test_timer_follow_up_question():
    engine, _ = make_engine()
    s = SessionState()
    ask = run(engine.handle("Poné un timer", s))
    assert ask.intent == "timer_ask" and ask.reply == "🤔 ¿De cuánto tiempo?"
    r = run(engine.handle("Cinco minutos", s))
    assert r.intent == "timer_start" and r.tool_calls[0].arguments == {"seconds": 300}
    assert s.pending is None


def test_follow_up_cancel_and_expiry():
    engine, _ = make_engine()
    s = SessionState()
    run(engine.handle("Poné un timer", s))
    r = run(engine.handle("No, nada", s))
    assert r.intent == "timer_duration_cancelled" and r.tool_calls == []
    run(engine.handle("Poné un timer", s))
    engine._fake_time[0] += 60  # past pending_ttl_s
    assert run(engine.handle("cinco minutos", s)) is None


def test_alarm_follow_up_question():
    engine, _ = make_engine()
    s = SessionState()
    assert run(engine.handle("Poné una alarma", s)).reply == "🤔 ¿Para qué hora?"
    r = run(engine.handle("A las 7 de la mañana", s))
    assert r.intent == "alarm_set" and r.tool_calls[0].arguments["hour"] == 7


def test_unrelated_answer_after_question_goes_normal_route():
    engine, _ = make_engine()
    s = SessionState()
    run(engine.handle("Poné un timer", s))
    assert run(engine.handle("¿Qué hora es?", s)).intent == "time"
    assert run(engine.handle("Contame un chiste", SessionState())) is None


# ------------------------------------------------------------------ relative levels

def _outcome(call: DeviceToolCall, previous, ok=True):
    new = call.adjust.resolve(previous)
    return ToolOutcome(call, ok, {call.adjust.argument: new}, result="true", previous=previous)


def test_relative_volume_finalize():
    engine, _ = make_engine()
    r = run(engine.handle("Subí el volumen", SessionState()))
    call = r.tool_calls[0]
    assert call.name == "self.audio_speaker.set_volume" and call.arguments == {}
    assert call.adjust.status_path == ("audio_speaker", "volume") and call.adjust.delta == 20
    assert call.status_tool == "self.get_device_status"
    assert r.final_reply([_outcome(call, 60)]) == "🙂 Listo, volumen al 80."
    assert r.final_reply([_outcome(call, 100)]) == "😎 Ya estoy al máximo."
    assert r.final_reply([_outcome(call, None)]) == "🙂 Listo, volumen al 80."  # fallback 60
    assert r.final_reply([_outcome(call, 60, ok=False)]) == "😔 No pude cambiar el volumen."


def test_relative_brightness_down_small_step():
    engine, _ = make_engine()
    r = run(engine.handle("Bajá un poquito el brillo", SessionState()))
    call = r.tool_calls[0]
    assert call.adjust.delta == -10 and call.adjust.minimum == 5
    assert r.final_reply([_outcome(call, 50)]) == "🙂 Listo, brillo al 40."
    assert r.final_reply([_outcome(call, 5)]) == "😌 Ya estoy al mínimo."


def test_timer_status_reply_parsing():
    call = DeviceToolCall("self.timer.status")
    ok = lambda raw: [ToolOutcome(call, True, {}, result=raw)]  # noqa: E731
    assert timer_status_reply(ok('{"remaining_seconds": 290}')) == "🙂 Faltan 5 minutos."
    assert timer_status_reply(ok("60")) == "🙂 Falta un minuto."
    assert timer_status_reply(ok({"active": False})) == "🙂 No hay ningún timer andando."
    assert timer_status_reply(ok("cualquier cosa")) == "🤔 No sé cuánto falta, perdón."
    assert timer_status_reply([ToolOutcome(call, False, {}, error="x")]) == "😔 No pude ver el timer."


# ------------------------------------------------------------------ weather (fake HTTP)

def test_weather_now_default_location():
    engine, fetch = make_engine()
    r = run(engine.handle("¿Qué clima hace?", SessionState()))
    assert r.intent == "weather" and r.tool_calls == []
    assert r.reply == "🙂 Hay 18 grados y está nublado. La máxima es de 22."
    url, params = fetch.calls[0]
    assert url == "https://api.open-meteo.com/v1/forecast"
    assert params["latitude"] == -34.6037 and params["longitude"] == -58.3816
    assert params["timezone"] == "America/Argentina/Buenos_Aires"
    assert not any("key" in k.lower() for k in params)


def test_weather_rain_tomorrow_and_temperature():
    engine, _ = make_engine()
    assert run(engine.handle("¿Va a llover mañana?", SessionState())).reply == (
        "😔 Mañana sí, hay 75 por ciento de probabilidad de lluvia."
    )
    assert run(engine.handle("¿Va a llover?", SessionState())).reply == (
        "😎 No, hay solo 10 por ciento de probabilidad de lluvia."
    )
    assert run(engine.handle("¿Qué temperatura hace?", SessionState())).reply == "🙂 Hay 18 grados."
    assert run(engine.handle("¿Cómo va a estar pasado mañana?", SessionState())).reply == (
        "😎 Pasado mañana: despejado, entre 13 y 24 grados."
    )


def test_weather_other_city_uses_geocoding_with_accents():
    engine, fetch = make_engine()
    r = run(engine.handle("¿Cómo está el clima en Córdoba?", SessionState()))
    assert r.reply == "🙂 En Córdoba hay 18 grados y está nublado. La máxima es de 22."
    geo_url, geo_params = fetch.calls[0]
    assert "geocoding" in geo_url and geo_params["name"] == "Córdoba" and geo_params["countryCode"] == "AR"
    assert fetch.calls[1][1]["latitude"] == -31.41


def test_weather_abroad_says_the_country():
    engine, fetch = make_engine()
    r = run(engine.handle("¿Va a llover en Madrid?", SessionState()))
    assert r.reply == "😎 En Madrid, España: no, hay solo 10 por ciento de probabilidad de lluvia."
    # first try restricted to AR (no result in the fake), then worldwide
    assert [c[1].get("countryCode") for c in fetch.calls if "geocoding" in c[0]] == ["AR", None]


def test_weather_unknown_place_goes_to_llm():
    engine, _ = make_engine()
    assert run(engine.handle("¿Qué clima hace en Narnia?", SessionState())) is None


def test_weather_network_error_apologizes_without_llm():
    engine, _ = make_engine(fetch=FakeFetch(fail=True))
    r = run(engine.handle("¿Qué clima hace?", SessionState()))
    assert r.skip_llm and r.reply == "😔 No pude ver el clima ahora. Probá en un ratito."


def test_weather_is_cached():
    engine, fetch = make_engine()
    run(engine.handle("¿Qué clima hace?", SessionState()))
    run(engine.handle("¿Va a llover?", SessionState()))
    assert len(fetch.calls) == 1


def test_weather_follow_up_y_manana():
    engine, _ = make_engine()
    s = SessionState()
    run(engine.handle("¿Va a llover?", s))
    r = run(engine.handle("¿Y mañana?", s))
    assert r.intent == "weather" and r.slots["day_offset"] == 1 and r.reply.startswith("😔 Mañana")
    r = run(engine.handle("¿Y en Córdoba?", s))
    assert r.intent == "weather" and r.slots["place"] == "Córdoba"
    assert run(engine.handle("¿Y mañana?", SessionState())) is None  # no context, no match


def test_weather_can_be_disabled():
    engine, fetch = make_engine(config=IntentsConfig.from_dict({"weather": {"enabled": False}}))
    assert run(engine.handle("¿Qué clima hace?", SessionState())) is None
    assert fetch.calls == []


# ------------------------------------------------------------------ config

def test_config_from_dict_overrides():
    cfg = IntentsConfig.from_dict(
        {
            "timezone": "America/Argentina/Cordoba",
            "pomodoro_default_minutes": "30",
            "volume_step": 15,
            "disabled_intents": ["game_start"],
            "tool_names": {"focus_start": "self.pomodoro.start"},
            "weather": {"location_name": "Rosario", "latitude": -32.95, "longitude": -60.66},
            "unknown_key": 1,
        }
    )
    assert cfg.pomodoro_default_minutes == 30 and cfg.volume_step == 15
    assert cfg.weather.location_name == "Rosario" and cfg.weather.latitude == -32.95
    assert cfg.tool("focus_start") == "self.pomodoro.start"
    assert cfg.tool("game_start") == "self.game.start"
    engine, _ = make_engine(config=cfg)
    r = run(engine.handle("Poné un pomodoro", SessionState()))
    assert r.tool_calls[0].name == "self.pomodoro.start" and r.tool_calls[0].arguments == {"minutes": 30}
    assert run(engine.handle("Juguemos a la viborita", SessionState())) is None


def test_disabled_engine_returns_none():
    engine, _ = make_engine(config=IntentsConfig.from_dict({"enabled": False}))
    assert run(engine.handle("¿Qué hora es?", SessionState())) is None
