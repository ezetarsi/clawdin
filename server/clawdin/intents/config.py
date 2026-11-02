"""Configuration for the deterministic intents.

Read from the ``clawdin_intents`` section of xiaozhi-server's config
(data/.config.yaml). Every key is optional; see README.md for an example.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any

# Device-side MCP tool names. The first three exist in stock xiaozhi-esp32;
# the rest are Clawdin firmware tools (names agreed in README.md).
DEFAULT_TOOL_NAMES: dict[str, str] = {
    "device_status": "self.get_device_status",
    "set_volume": "self.audio_speaker.set_volume",
    "set_brightness": "self.screen.set_brightness",
    "timer_start": "self.timer.start",
    "timer_cancel": "self.timer.cancel",
    "timer_status": "self.timer.status",
    "alarm_set": "self.alarm.set",
    "alarm_cancel": "self.alarm.cancel",
    "focus_start": "self.clawdin.start_pomodoro",
    "focus_stop": "self.clawdin.stop_pomodoro",
    "game_start": "self.game.start",
    "mic_mute": "self.microphone.mute",
}

ALL_INTENTS = (
    "time",
    "date",
    "timer_start",
    "timer_ask",
    "timer_cancel",
    "timer_status",
    "alarm_set",
    "alarm_ask",
    "alarm_cancel",
    "volume",
    "brightness",
    "weather",
    "exit",
    "stop",
    "mic_mute",
    "pomodoro_start",
    "pomodoro_stop",
    "game_start",
)


@dataclass
class WeatherConfig:
    enabled: bool = True
    location_name: str = "Buenos Aires"
    latitude: float = -34.6037
    longitude: float = -58.3816
    country_code: str = "AR"  # preferred country when geocoding "clima en Córdoba"
    timeout_s: float = 4.0
    cache_ttl_s: int = 600
    forecast_url: str = "https://api.open-meteo.com/v1/forecast"
    geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "WeatherConfig":
        return _from_dict(cls, data or {})


@dataclass
class IntentsConfig:
    enabled: bool = True
    timezone: str = "America/Argentina/Buenos_Aires"
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    pomodoro_default_minutes: int = 25
    pomodoro_max_minutes: int = 120  # self.clawdin.start_pomodoro accepts 1..120
    timer_max_seconds: int = 24 * 3600
    volume_step: int = 20
    brightness_step: int = 20
    small_step: int = 10
    big_step: int = 35
    volume_min: int = 10  # "volumen al mínimo" (0 would look broken)
    brightness_min: int = 5
    stop_closes_session: bool = True  # "callate" also ends the voice session
    device_tool_timeout_s: float = 5.0
    record_in_dialogue: bool = True  # keep Q/A in the LLM history for context
    pending_ttl_s: float = 30.0  # how long "¿de cuánto tiempo?" waits for an answer
    # Said right after the wake word (needs enable_greeting: true), then it listens.
    # Empty: wakes up in silence.
    wake_reply: str = ""
    disabled_intents: list[str] = field(default_factory=list)
    tool_names: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TOOL_NAMES))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "IntentsConfig":
        data = dict(data or {})
        weather = WeatherConfig.from_dict(data.pop("weather", None))
        tool_names = dict(DEFAULT_TOOL_NAMES)
        tool_names.update(data.pop("tool_names", None) or {})
        cfg = _from_dict(cls, data)
        cfg.weather = weather
        cfg.tool_names = tool_names
        cfg.disabled_intents = list(cfg.disabled_intents or [])
        return cfg

    def tool(self, key: str) -> str:
        return self.tool_names.get(key) or DEFAULT_TOOL_NAMES[key]

    def intent_enabled(self, name: str) -> bool:
        return name not in self.disabled_intents


def _from_dict(cls, data: dict[str, Any]):
    known = {f.name: f for f in fields(cls)}
    kwargs = {}
    for key, value in data.items():
        if key not in known or value is None:
            continue
        default = getattr(cls(), key)
        if isinstance(default, bool):
            value = value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "si")
        elif isinstance(default, int) and not isinstance(default, bool):
            value = int(value)
        elif isinstance(default, float):
            value = float(value)
        kwargs[key] = value
    return cls(**kwargs)
