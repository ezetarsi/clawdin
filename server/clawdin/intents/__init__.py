"""Clawdin deterministic intents: Rioplatense Spanish commands answered with
zero LLM tokens (hora, fecha, timers, alarmas, volumen, brillo, clima, chau,
callate, micrófono, pomodoro, viborita).

Quick use:
    from clawdin.intents import ClawdinIntents, IntentsConfig
    engine = ClawdinIntents(IntentsConfig())
    result = await engine.handle("¿Qué hora es?")      # IntentResult or None

xiaozhi-server integration: clawdin.intents.xiaozhi_hook.handle_clawdin_intent
(see README.md and deploy/apply_patch.py).
"""

from .config import DEFAULT_TOOL_NAMES, IntentsConfig, WeatherConfig
from .engine import ClawdinIntents, SessionState
from .matcher import IntentMatch, match_intent
from .normalize import clean_utterance, normalize
from .result import DeviceToolCall, IntentResult, RelativeAdjust, ToolOutcome
from .weather import OpenMeteoClient, WeatherUnavailable

__all__ = [
    "ClawdinIntents",
    "DEFAULT_TOOL_NAMES",
    "DeviceToolCall",
    "IntentMatch",
    "IntentResult",
    "IntentsConfig",
    "OpenMeteoClient",
    "RelativeAdjust",
    "SessionState",
    "ToolOutcome",
    "WeatherConfig",
    "WeatherUnavailable",
    "clean_utterance",
    "match_intent",
    "normalize",
]
