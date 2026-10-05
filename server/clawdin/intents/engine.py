"""ClawdinIntents: utterance -> IntentResult (or None = let the LLM answer).

    engine = ClawdinIntents(IntentsConfig.from_dict(conf.get("clawdin_intents")))
    result = await engine.handle("Poné un timer de 5 minutos", session)
    result.reply        -> "😉 Listo, timer de 5 minutos."
    result.tool_calls   -> [DeviceToolCall("self.timer.start", {"seconds": 300})]
    result.skip_llm     -> True
"""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Callable, Optional

from .config import IntentsConfig
from .emotions import COOL, HAPPY, LAUGHING, NEUTRAL, RELAXED, SAD, SLEEPY, THINKING, WINK, with_emoji
from .matcher import LOCAL_PLACES, NOT_PLACES_RE, IntentMatch, _alarm_tail, match_cleaned
from .normalize import clean_utterance, normalize, recover_original
from .result import UNSUPPORTED_REPLY, DeviceToolCall, IntentResult, RelativeAdjust, ToolOutcome
from .timeparse import (
    ClockSpec,
    MONTHS,
    format_duration,
    parse_clock,
    parse_duration,
    resolve_clock,
    speak_clock,
    speak_date,
    speak_time_sentence,
)
from .weather import OpenMeteoClient, WeatherUnavailable, weather_reply

# Fixed offsets used only when the OS has no tz database (e.g. Windows without tzdata).
_FALLBACK_OFFSETS = {
    "America/Argentina": -3,
    "America/Buenos_Aires": -3,
    "America/Montevideo": -3,
    "America/Sao_Paulo": -3,
    "America/Asuncion": -3,
    "America/Santiago": -4,
    "America/Bogota": -5,
    "America/Lima": -5,
    "America/Mexico_City": -6,
    "Europe/Madrid": 1,
    "UTC": 0,
    "Etc/UTC": 0,
}


def resolve_timezone(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:
        for prefix, hours in _FALLBACK_OFFSETS.items():
            if name == prefix or name.startswith(prefix + "/"):
                return timezone(timedelta(hours=hours), name)
        return timezone.utc


@dataclass
class SessionState:
    """Per-connection memory: follow-up questions and the last weather query."""

    pending: Optional[str] = None  # "timer_duration" | "alarm_time"
    pending_until: float = 0.0
    last_weather: Optional[dict] = None
    last_weather_until: float = 0.0
    history: list[str] = field(default_factory=list)  # intents answered (debug/telemetry)
    # Device tools that answered "Unknown tool" in this connection: the next
    # request answers "todavía no sé" right away (no "¿de cuánto tiempo?" first).
    unsupported_tools: set[str] = field(default_factory=set)


_CANCEL_WORDS = {
    "no", "nada", "dejalo", "deja", "olvidalo", "olvidate", "cancela", "cancelar", "ninguno",
    "no nada", "mejor no", "no importa", "dejalo ahi", "no gracias",
}
_BYE_REPLIES = [
    "¡Chau! Acá estoy si me necesitás.",
    "¡Nos vemos!",
    "¡Chau, chau!",
]
WEATHER_ERROR = with_emoji(SAD, "No pude ver el clima ahora. Probá en un ratito.")


class ClawdinIntents:
    def __init__(
        self,
        config: Optional[IntentsConfig] = None,
        clock: Optional[Callable[[], datetime]] = None,
        weather_client: Optional[OpenMeteoClient] = None,
        rng: Optional[random.Random] = None,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.config = config or IntentsConfig()
        self.tz = resolve_timezone(self.config.timezone)
        self.clock = clock or (lambda: datetime.now(self.tz))
        self.weather = weather_client or OpenMeteoClient(self.config.weather, timezone=self.config.timezone)
        self.rng = rng or random.Random()
        self.monotonic = monotonic

    # ------------------------------------------------------------ public API

    async def handle(
        self, text: str, session: Optional[SessionState] = None, defer_network: bool = False
    ) -> Optional[IntentResult]:
        """Return an IntentResult, or None when the utterance must go to the LLM.

        With ``defer_network`` a weather question returns right away with
        ``result.deferred`` set (the Open-Meteo calls run when it is awaited),
        so the caller can show the transcript before waiting on the network.
        """
        if not self.config.enabled or not text or not text.strip():
            return None
        cleaned = clean_utterance(text)
        now_mono = self.monotonic()

        if session is not None and session.pending:
            pending = session.pending
            still_valid = now_mono < session.pending_until
            session.pending = None
            if still_valid:
                result = self._resolve_pending(pending, text, cleaned, session)
                if result is not None:
                    return self._remember(session, self._check_supported(result, session))

        match = match_cleaned(cleaned)
        if (
            match is None
            and session is not None
            and session.last_weather
            and now_mono < session.last_weather_until
        ):
            match = self._weather_followup(cleaned, session.last_weather)
        if match is None or not self.config.intent_enabled(match.name):
            return None
        if defer_network and match.name == "weather":
            if not self.config.weather.enabled:
                return None
            weather_match = match

            async def build_weather() -> Optional[IntentResult]:
                return await self._build_weather(weather_match, text, session)

            return self._remember(session, IntentResult("weather", "", deferred=build_weather))
        result = await self.build(match, text, session)
        return self._remember(session, self._check_supported(result, session)) if result is not None else None

    async def build(self, m: IntentMatch, text: str, session: Optional[SessionState] = None) -> Optional[IntentResult]:
        builder = getattr(self, f"_build_{m.name}", None)
        if builder is None:
            return None
        if m.name == "weather":
            return await self._build_weather(m, text, session)
        return builder(m, text, session)

    # ------------------------------------------------------------ helpers

    # Follow-up questions whose answer needs this tool.
    _ASK_TOOLS = {"timer_ask": "timer_start", "alarm_ask": "alarm_set"}

    def _check_supported(self, result: IntentResult, session: Optional[SessionState]) -> IntentResult:
        """Answer "todavía no sé" when the device already said it lacks the tool."""
        if session is None or not session.unsupported_tools:
            return result
        needed = [call.name for call in result.tool_calls]
        ask_tool = self._ASK_TOOLS.get(result.intent)
        if ask_tool is not None:
            needed.append(self.config.tool(ask_tool))
        if not any(name in session.unsupported_tools for name in needed):
            return result
        if ask_tool is not None:
            session.pending = None
        return IntentResult(result.intent, UNSUPPORTED_REPLY, slots=dict(result.slots))

    def _remember(self, session: Optional[SessionState], result: IntentResult) -> IntentResult:
        if session is not None:
            session.history.append(result.intent)
            del session.history[:-20]
        return result

    def _tool(self, key: str, arguments: Optional[dict] = None, adjust: Optional[RelativeAdjust] = None) -> DeviceToolCall:
        return DeviceToolCall(
            self.config.tool(key), dict(arguments or {}), adjust=adjust, status_tool=self.config.tool("device_status")
        )

    def _set_pending(self, session: Optional[SessionState], what: str) -> None:
        if session is not None:
            session.pending = what
            session.pending_until = self.monotonic() + self.config.pending_ttl_s

    def _resolve_pending(self, pending: str, text: str, cleaned: str, session: SessionState) -> Optional[IntentResult]:
        plain = normalize(text)
        if plain in _CANCEL_WORDS or cleaned in _CANCEL_WORDS:
            return IntentResult(pending + "_cancelled", with_emoji(HAPPY, "Dale, no pongo nada."))
        if pending == "timer_duration":
            secs = parse_duration(cleaned)
            if secs:
                m = IntentMatch("timer_start", {"seconds": secs, "label": None, "label_marker": None, "style": "timer"}, cleaned)
                return self._build_timer_start(m, text, session)
        elif pending == "alarm_time":
            parsed = _alarm_tail(cleaned)
            if parsed is None:
                spec = parse_clock(cleaned)
                parsed = (spec, None) if spec else None
            if parsed:
                m = IntentMatch("alarm_set", {"clock": parsed[0], "day_offset": parsed[1]}, cleaned)
                return self._build_alarm_set(m, text, session)
        return None

    # ------------------------------------------------------------ time & date

    def _build_time(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult("time", with_emoji(HAPPY, speak_time_sentence(self.clock())))

    def _build_date(self, m: IntentMatch, text: str, session) -> IntentResult:
        now = self.clock()
        what = m.slots.get("what", "date")
        if what == "year":
            return IntentResult("date", with_emoji(HAPPY, f"Estamos en {now.year}."), slots=dict(m.slots))
        if what == "month":
            return IntentResult("date", with_emoji(HAPPY, f"Estamos en {MONTHS[now.month - 1]}."), slots=dict(m.slots))
        offset = int(m.slots.get("day_offset") or 0)
        day = (now + timedelta(days=offset)).date()
        lead = {0: "Hoy es", 1: "Mañana es", 2: "Pasado mañana es", -1: "Ayer fue", -2: "Anteayer fue"}[offset]
        return IntentResult("date", with_emoji(HAPPY, f"{lead} {speak_date(day)}."), slots=dict(m.slots))

    # ------------------------------------------------------------ timers

    def _build_timer_start(self, m: IntentMatch, text: str, session) -> IntentResult:
        secs = int(m.slots["seconds"])
        if secs > self.config.timer_max_seconds:
            limit = format_duration(self.config.timer_max_seconds)
            return IntentResult("timer_start", with_emoji(THINKING, f"Uy, es mucho. Puedo hasta {limit}."), slots=dict(m.slots))
        label = m.slots.get("label")
        args: dict[str, Any] = {"seconds": secs}
        label_original = recover_original(label, text) if label else None
        if label_original:
            args["label"] = label_original
        dur = format_duration(secs)
        if m.slots.get("style") == "remind":
            reply = f"Dale, te aviso en {dur}."
        elif label_original and m.slots.get("label_marker") == "para":
            reply = f"Listo, timer de {dur} para {label_original}."
        else:
            reply = f"Listo, timer de {dur}."
        slots = dict(m.slots, label=label_original)
        return IntentResult(
            "timer_start",
            with_emoji(WINK, reply),
            tool_calls=[self._tool("timer_start", args)],
            failure_reply=with_emoji(SAD, "Uy, no pude poner el timer."),
            slots=slots,
        )

    def _build_timer_ask(self, m: IntentMatch, text: str, session) -> IntentResult:
        self._set_pending(session, "timer_duration")
        return IntentResult("timer_ask", with_emoji(THINKING, "¿De cuánto tiempo?"))

    def _build_timer_cancel(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult(
            "timer_cancel",
            with_emoji(HAPPY, "Listo, saqué el timer."),
            tool_calls=[self._tool("timer_cancel")],
            failure_reply=with_emoji(SAD, "No pude sacar el timer."),
        )

    def _build_timer_status(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult(
            "timer_status",
            with_emoji(HAPPY, "Ahí me fijo."),
            tool_calls=[self._tool("timer_status")],
            failure_reply=with_emoji(SAD, "No pude ver el timer."),
            finalize=timer_status_reply,
        )

    # ------------------------------------------------------------ alarms

    def _build_alarm_set(self, m: IntentMatch, text: str, session) -> IntentResult:
        now = self.clock()
        spec: ClockSpec = m.slots["clock"]
        day_offset = m.slots.get("day_offset")
        if day_offset and spec.period is None and 1 <= spec.hour <= 11:
            hour, minute = spec.hour, spec.minute  # "despertame mañana a las 7" -> 07:00
        else:
            hour, minute = resolve_clock(spec, now)
        base = now + timedelta(days=day_offset or 0)
        target = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        seconds = int((target - now).total_seconds())
        when = "mañana a " if target.date() == (now + timedelta(days=1)).date() else ""
        if target.date() > (now + timedelta(days=1)).date():
            when = "pasado mañana a "
        reply = f"Listo, alarma para {when}{speak_clock(hour, minute)}."
        return IntentResult(
            "alarm_set",
            with_emoji(WINK, reply),
            tool_calls=[self._tool("alarm_set", {"hour": hour, "minute": minute, "seconds_from_now": seconds})],
            failure_reply=with_emoji(SAD, "Uy, no pude poner la alarma."),
            slots={"hour": hour, "minute": minute, "seconds_from_now": seconds, "day_offset": day_offset},
        )

    def _build_alarm_ask(self, m: IntentMatch, text: str, session) -> IntentResult:
        self._set_pending(session, "alarm_time")
        return IntentResult("alarm_ask", with_emoji(THINKING, "¿Para qué hora?"))

    def _build_alarm_cancel(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult(
            "alarm_cancel",
            with_emoji(HAPPY, "Listo, saqué la alarma."),
            tool_calls=[self._tool("alarm_cancel")],
            failure_reply=with_emoji(SAD, "No pude sacar la alarma."),
        )

    # ------------------------------------------------------------ volume & brightness

    def _level(self, m: IntentMatch, kind: str) -> IntentResult:
        cfg = self.config
        if kind == "volume":
            tool_key, arg, path, noun, minimum = "set_volume", "volume", ("audio_speaker", "volume"), "Volumen", cfg.volume_min
            step, fallback = cfg.volume_step, 60
        else:
            tool_key, arg, path, noun, minimum = "set_brightness", "brightness", ("screen", "brightness"), "Brillo", cfg.brightness_min
            step, fallback = cfg.brightness_step, 70
        failure = with_emoji(SAD, f"No pude cambiar el {noun.lower()}.")
        slots = dict(m.slots)
        if "value" in slots or "extreme" in slots:
            if slots.get("extreme") == "max":
                value, reply = 100, with_emoji(COOL, f"{noun} al máximo.")
            elif slots.get("extreme") == "min":
                value, reply = minimum, with_emoji(RELAXED, f"{noun} al mínimo.")
            else:
                value = max(0, min(100, int(slots["value"])))
                reply = with_emoji(HAPPY, f"{noun} al {value}.")
            slots["target"] = value
            return IntentResult(kind, reply, tool_calls=[self._tool(tool_key, {arg: value})], failure_reply=failure, slots=slots)

        amount = slots.get("amount", "normal")
        delta = {"small": cfg.small_step, "big": cfg.big_step}.get(amount, step) * int(slots["direction"])
        adjust = RelativeAdjust(path, arg, delta, minimum=minimum, maximum=100, fallback_current=fallback)
        up = delta > 0

        def finalize(outcomes: list[ToolOutcome]) -> str:
            o = outcomes[0] if outcomes else None
            if o is None or not o.ok:
                return failure
            new = o.arguments.get(arg)
            if o.previous is not None and new == o.previous:
                return with_emoji(COOL, "Ya estoy al máximo.") if up else with_emoji(RELAXED, "Ya estoy al mínimo.")
            return with_emoji(HAPPY, f"Listo, {noun.lower()} al {new}.")

        verb = "subí" if up else "bajé"
        return IntentResult(
            kind,
            with_emoji(HAPPY, f"Listo, {verb} el {noun.lower()}."),
            tool_calls=[self._tool(tool_key, adjust=adjust)],
            failure_reply=failure,
            finalize=finalize,
            slots=slots,
        )

    def _build_volume(self, m: IntentMatch, text: str, session) -> IntentResult:
        return self._level(m, "volume")

    def _build_brightness(self, m: IntentMatch, text: str, session) -> IntentResult:
        return self._level(m, "brightness")

    # ------------------------------------------------------------ weather

    def _weather_followup(self, cleaned: str, last: dict) -> Optional[IntentMatch]:
        m = re.fullmatch(r"(?:y )?(?:para |el de )?(?P<day>hoy|manana|pasado manana|pasado)", cleaned)
        if m:
            day = {"hoy": 0, "manana": 1, "pasado manana": 2, "pasado": 2}[m.group("day")]
            return IntentMatch("weather", dict(last, day_offset=day), cleaned)
        m = re.fullmatch(r"(?:y )?(?:en|para) (?P<loc>[a-z][a-z ]*)", cleaned)
        if m:
            loc = m.group("loc").strip()
            if loc in LOCAL_PLACES or NOT_PLACES_RE.match(loc) or len(loc.split()) > 4:
                return None
            return IntentMatch("weather", dict(last, location=loc), cleaned)
        return None

    async def _build_weather(self, m: IntentMatch, text: str, session) -> Optional[IntentResult]:
        wcfg = self.config.weather
        if not wcfg.enabled:
            return None
        slots = dict(m.slots)
        kind = slots.get("kind", "general")
        day = int(slots.get("day_offset") or 0)
        location = slots.get("location")
        try:
            if location:
                place = await self.weather.geocode(recover_original(location, text))
                if place is None:
                    return None  # unknown place: let the LLM deal with it
                lat, lon = place.latitude, place.longitude
                place_name = place.spoken_name(wcfg.country_code)
            else:
                lat, lon, place_name = wcfg.latitude, wcfg.longitude, None
            data = await self.weather.forecast(lat, lon)
            reply = weather_reply(data, kind, day, place_name)
        except WeatherUnavailable:
            return IntentResult("weather", WEATHER_ERROR, slots=slots)
        if session is not None:
            session.last_weather = {"kind": kind, "day_offset": day, "location": location}
            session.last_weather_until = self.monotonic() + self.config.pending_ttl_s * 2
        slots["place"] = place_name or wcfg.location_name
        return IntentResult("weather", reply, slots=slots)

    # ------------------------------------------------------------ session control

    def _build_exit(self, m: IntentMatch, text: str, session) -> IntentResult:
        flavor = m.slots.get("flavor", "bye")
        if flavor == "sleep":
            reply = with_emoji(SLEEPY, "¡Que descanses!")
        elif flavor == "done":
            reply = with_emoji(HAPPY, "Dale, cualquier cosa me llamás.")
        else:
            reply = with_emoji(WINK, self.rng.choice(_BYE_REPLIES))
        return IntentResult("exit", reply, end_session=True, slots=dict(m.slots))

    def _build_stop(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult("stop", "", stop_speaking=True, end_session=self.config.stop_closes_session)

    def _build_mic_mute(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult(
            "mic_mute",
            with_emoji(NEUTRAL, "Listo, micrófono apagado. Tocame para volver a escucharte."),
            tool_calls=[self._tool("mic_mute")],
            failure_reply=with_emoji(NEUTRAL, "No pude apagar el micrófono, pero dejo de escuchar."),
            end_session=True,
        )

    # ------------------------------------------------------------ focus & games

    def _build_pomodoro_start(self, m: IntentMatch, text: str, session) -> IntentResult:
        minutes = m.slots.get("minutes") or self.config.pomodoro_default_minutes
        minutes = max(1, min(int(minutes), self.config.pomodoro_max_minutes))
        return IntentResult(
            "pomodoro_start",
            with_emoji(RELAXED, f"Pomodoro de {format_duration(minutes * 60)}. Te aviso cuando termine."),
            tool_calls=[self._tool("focus_start", {"minutes": minutes})],
            failure_reply=with_emoji(SAD, "Uy, no pude arrancar el pomodoro."),
            end_session=True,
            slots={"minutes": minutes},
        )

    def _build_pomodoro_stop(self, m: IntentMatch, text: str, session) -> IntentResult:
        return IntentResult(
            "pomodoro_stop",
            with_emoji(HAPPY, "Listo, corté el pomodoro."),
            tool_calls=[self._tool("focus_stop")],
            failure_reply=with_emoji(SAD, "No pude cortar el pomodoro."),
        )

    def _build_game_start(self, m: IntentMatch, text: str, session) -> IntentResult:
        name = m.slots.get("name", "snake")
        return IntentResult(
            "game_start",
            with_emoji(LAUGHING, "¡Dale, juguemos a la viborita!"),
            tool_calls=[self._tool("game_start", {"name": name})],
            failure_reply=with_emoji(SAD, "Uy, no pude abrir la viborita."),
            end_session=True,
            slots={"name": name},
        )


def _extract_remaining_seconds(raw: Any) -> Optional[int]:
    """Accepts {"remaining_seconds": 90}, {"remaining": 90}, "90" or JSON text."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return int(float(s))
        try:
            raw = json.loads(s)
        except (ValueError, TypeError):
            return None
        return _extract_remaining_seconds(raw)
    if isinstance(raw, dict):
        if raw.get("active") is False or raw.get("running") is False:
            return 0
        for key in ("remaining_seconds", "remaining", "seconds_left", "seconds"):
            if key in raw and raw[key] is not None:
                return int(float(raw[key]))
    return None


def timer_status_reply(outcomes: list[ToolOutcome]) -> str:
    o = outcomes[0] if outcomes else None
    if o is None or not o.ok:
        return with_emoji(SAD, "No pude ver el timer.")
    remaining = _extract_remaining_seconds(o.result)
    if remaining is None:
        return with_emoji(THINKING, "No sé cuánto falta, perdón.")
    if remaining <= 0:
        return with_emoji(HAPPY, "No hay ningún timer andando.")
    if remaining > 120:
        remaining = int(round(remaining / 60.0)) * 60
    phrase = format_duration(remaining)
    verb = "Falta" if phrase.split()[0] in ("un", "una", "media") else "Faltan"
    return with_emoji(HAPPY, f"{verb} {phrase}.")
