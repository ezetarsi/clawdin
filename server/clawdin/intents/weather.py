"""Weather via Open-Meteo (no API key). The HTTP call is injectable for tests.

    client = OpenMeteoClient(cfg.weather, timezone="America/Argentina/Buenos_Aires")
    report = await client.forecast(lat, lon)      # dict from Open-Meteo
    place  = await client.geocode("Córdoba")       # Place or None
"""

from __future__ import annotations

import asyncio
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from .config import WeatherConfig
from .emotions import COOL, HAPPY, SAD, SURPRISED, THINKING, with_emoji

FetchJson = Callable[[str, dict, float], Awaitable[Any]]


class WeatherUnavailable(Exception):
    """Network/API problem: Clawdin says it could not check the weather."""


async def urllib_fetch_json(url: str, params: dict, timeout: float) -> Any:
    """Default fetcher: stdlib only, run in a thread so the event loop keeps going."""
    full = url + "?" + urllib.parse.urlencode(params)

    def _get() -> Any:
        req = urllib.request.Request(full, headers={"User-Agent": "clawdin-intents/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
            return json.loads(resp.read().decode("utf-8"))

    return await asyncio.to_thread(_get)


@dataclass(frozen=True)
class Place:
    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""
    country_code: str = ""

    def spoken_name(self, home_country_code: str = "") -> str:
        """"Córdoba" at home, "Madrid, España" abroad (so "Narnia" is not a mystery)."""
        if self.country and self.country_code and home_country_code and self.country_code.upper() != home_country_code.upper():
            return f"{self.name}, {self.country}"
        return self.name


class OpenMeteoClient:
    def __init__(
        self,
        config: WeatherConfig,
        timezone: str = "auto",
        fetch_json: Optional[FetchJson] = None,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.timezone = timezone or "auto"
        self.fetch_json = fetch_json or urllib_fetch_json
        self.monotonic = monotonic
        self._cache: dict[tuple, tuple[float, Any]] = {}

    def _cached(self, key: tuple) -> Any:
        hit = self._cache.get(key)
        if hit and self.monotonic() - hit[0] < self.config.cache_ttl_s:
            return hit[1]
        return None

    async def _get(self, url: str, params: dict) -> Any:
        try:
            return await asyncio.wait_for(
                self.fetch_json(url, params, self.config.timeout_s), timeout=self.config.timeout_s + 1
            )
        except Exception as exc:  # timeouts, DNS, HTTP errors, bad JSON...
            raise WeatherUnavailable(str(exc)) from exc

    async def geocode(self, name: str) -> Optional[Place]:
        key = ("geo", name.lower())
        cached = self._cached(key)
        if cached is not None:
            return cached or None
        attempts = []
        if self.config.country_code:
            attempts.append({"countryCode": self.config.country_code})
        attempts.append({})
        place = None
        for extra in attempts:
            params = {"name": name, "count": 1, "language": "es", "format": "json", **extra}
            data = await self._get(self.config.geocoding_url, params)
            results = (data or {}).get("results") or []
            if results:
                r = results[0]
                place = Place(
                    name=r.get("name") or name,
                    latitude=float(r["latitude"]),
                    longitude=float(r["longitude"]),
                    country=r.get("country") or "",
                    admin1=r.get("admin1") or "",
                    country_code=r.get("country_code") or "",
                )
                break
        self._cache[key] = (self.monotonic(), place or False)
        return place

    async def forecast(self, latitude: float, longitude: float) -> dict:
        key = ("fc", round(latitude, 2), round(longitude, 2))
        cached = self._cached(key)
        if cached is not None:
            return cached
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,apparent_temperature,weather_code,is_day,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": self.timezone,
            "forecast_days": 3,
        }
        data = await self._get(self.config.forecast_url, params)
        if not isinstance(data, dict) or "current" not in data or "daily" not in data:
            raise WeatherUnavailable("respuesta inesperada de Open-Meteo")
        self._cache[key] = (self.monotonic(), data)
        return data


# ----------------------------------------------------------------- phrasing

# WMO weather codes -> (now phrase, forecast phrase, emoji)
_WMO: dict[int, tuple[str, str, str]] = {
    0: ("está despejado", "despejado", COOL),
    1: ("está mayormente despejado", "mayormente despejado", COOL),
    2: ("está parcialmente nublado", "parcialmente nublado", HAPPY),
    3: ("está nublado", "nublado", HAPPY),
    45: ("hay niebla", "con niebla", THINKING),
    48: ("hay niebla", "con niebla", THINKING),
    51: ("hay llovizna", "con llovizna", SAD),
    53: ("hay llovizna", "con llovizna", SAD),
    55: ("hay llovizna", "con llovizna", SAD),
    56: ("hay llovizna helada", "con llovizna helada", SAD),
    57: ("hay llovizna helada", "con llovizna helada", SAD),
    61: ("está lloviendo un poco", "con algo de lluvia", SAD),
    63: ("está lloviendo", "con lluvia", SAD),
    65: ("está lloviendo fuerte", "con lluvia fuerte", SAD),
    66: ("hay lluvia helada", "con lluvia helada", SAD),
    67: ("hay lluvia helada", "con lluvia helada", SAD),
    71: ("está nevando un poco", "con algo de nieve", SURPRISED),
    73: ("está nevando", "con nieve", SURPRISED),
    75: ("está nevando fuerte", "con mucha nieve", SURPRISED),
    77: ("está cayendo aguanieve", "con aguanieve", SURPRISED),
    80: ("hay chaparrones", "con chaparrones", SAD),
    81: ("hay chaparrones", "con chaparrones", SAD),
    82: ("hay chaparrones fuertes", "con chaparrones fuertes", SAD),
    85: ("está nevando", "con nevadas", SURPRISED),
    86: ("está nevando fuerte", "con nevadas fuertes", SURPRISED),
    95: ("hay tormenta", "con tormentas", SURPRISED),
    96: ("hay tormenta con granizo", "con tormentas y granizo", SURPRISED),
    99: ("hay tormenta con granizo", "con tormentas y granizo", SURPRISED),
}
_RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}


def describe(code: Any) -> tuple[str, str, str]:
    try:
        return _WMO[int(code)]
    except (KeyError, TypeError, ValueError):
        return ("está raro el cielo", "variable", THINKING)


def _deg(value: Any) -> str:
    n = int(round(float(value)))
    return f"menos {abs(n)}" if n < 0 else str(n)


def _day_label(day_offset: int) -> str:
    return {0: "Hoy", 1: "Mañana", 2: "Pasado mañana"}.get(day_offset, "Ese día")


def weather_reply(data: dict, kind: str, day_offset: int, place_name: Optional[str]) -> str:
    """Short es-AR sentence from an Open-Meteo forecast response."""
    current = data.get("current") or {}
    daily = data.get("daily") or {}
    idx = max(0, min(int(day_offset), len((daily.get("time") or [None])) - 1))

    def daily_val(name: str) -> Any:
        values = daily.get(name) or []
        return values[idx] if idx < len(values) else None

    t_max, t_min = daily_val("temperature_2m_max"), daily_val("temperature_2m_min")
    rain_prob = daily_val("precipitation_probability_max")
    rain_prob = int(round(rain_prob)) if rain_prob is not None else None
    where = f"En {place_name}" if place_name else ""

    if day_offset == 0:
        now_phrase, _, emoji = describe(current.get("weather_code"))
        temp = current.get("temperature_2m")
        feels = current.get("apparent_temperature")
        raining_now = int(current.get("weather_code") or 0) in _RAIN_CODES

        if kind == "rain":

            def say(em: str, body: str) -> str:
                return with_emoji(em, f"{where}: {body}" if where else body[0].upper() + body[1:])

            if raining_now:
                return say(SAD, f"sí, {now_phrase}. Llevá paraguas.")
            if rain_prob is None:
                return say(THINKING, "no tengo el dato de lluvia para hoy.")
            if rain_prob >= 60:
                return say(SAD, f"sí, hay {rain_prob} por ciento de probabilidad de lluvia. Llevá paraguas.")
            if rain_prob >= 30:
                return say(THINKING, f"puede ser, hay {rain_prob} por ciento de probabilidad de lluvia.")
            return say(COOL, f"no, hay solo {rain_prob} por ciento de probabilidad de lluvia.")

        if kind == "temperature" and temp is not None:
            lead = f"{where} hay" if where else "Hay"
            text = f"{lead} {_deg(temp)} grados"
            if feels is not None and abs(float(feels) - float(temp)) >= 2:
                text += f", con sensación térmica de {_deg(feels)}"
            text += "."
            ref = float(feels if feels is not None else temp)
            if ref <= 10:
                text += " Abrigate."
            elif ref >= 30:
                text += " Tomá agüita."
            return with_emoji(emoji, text)

        if temp is None:
            raise WeatherUnavailable("sin temperatura actual")
        lead = f"{where} hay" if where else "Hay"
        text = f"{lead} {_deg(temp)} grados y {now_phrase}."
        if t_max is not None:
            text += f" La máxima es de {_deg(t_max)}."
        if rain_prob is not None and rain_prob >= 40 and not raining_now:
            text += f" Hay {rain_prob} por ciento de probabilidad de lluvia."
        return with_emoji(emoji, text)

    # tomorrow / day after
    _, fc_phrase, emoji = describe(daily_val("weather_code"))
    label = _day_label(day_offset)
    head = f"{label} en {place_name}" if place_name else label
    if kind == "rain":
        if rain_prob is None:
            return with_emoji(THINKING, f"{head} no tengo el dato de lluvia.")
        if rain_prob >= 60:
            return with_emoji(SAD, f"{head} sí, hay {rain_prob} por ciento de probabilidad de lluvia.")
        if rain_prob >= 30:
            return with_emoji(THINKING, f"{head} puede ser, hay {rain_prob} por ciento de probabilidad de lluvia.")
        return with_emoji(COOL, f"{head} no, hay solo {rain_prob} por ciento de probabilidad de lluvia.")
    if t_max is None or t_min is None:
        raise WeatherUnavailable("sin pronóstico diario")
    text = f"{head}: {fc_phrase}, entre {_deg(t_min)} y {_deg(t_max)} grados."
    if kind != "temperature" and rain_prob is not None and rain_prob >= 40:
        text += f" Hay {rain_prob} por ciento de probabilidad de lluvia."
    return with_emoji(emoji, text)
