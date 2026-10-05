"""Structured output of the deterministic intents (no LLM involved)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from .emotions import EMBARRASSED, emotion_of, with_emoji

# The firmware does not have the tool yet (xiaozhi McpServer::DoToolCall replies
# "Unknown tool: <name>"): say so honestly instead of sounding broken.
UNSUPPORTED_REPLY = with_emoji(EMBARRASSED, "Uy, eso todavía no lo sé hacer.")
_UNSUPPORTED_MARKERS = ("unknown tool", "method not implemented")


def is_unsupported_tool_error(error: Optional[str]) -> bool:
    lowered = (error or "").lower()
    return any(marker in lowered for marker in _UNSUPPORTED_MARKERS)


@dataclass(frozen=True)
class RelativeAdjust:
    """"Subí el volumen": read the current value from the device status, add a
    delta and clamp. ``status_path`` points inside self.get_device_status JSON."""

    status_path: tuple[str, ...]
    argument: str
    delta: int
    minimum: int = 0
    maximum: int = 100
    fallback_current: int = 50

    def resolve(self, current: Optional[int]) -> int:
        base = self.fallback_current if current is None else int(current)
        return max(self.minimum, min(self.maximum, base + self.delta))


@dataclass
class DeviceToolCall:
    """A device-side MCP tool call, e.g. self.clawdin.start_pomodoro {"minutes": 25}."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    adjust: Optional[RelativeAdjust] = None
    status_tool: str = "self.get_device_status"

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "arguments": dict(self.arguments)}
        if self.adjust is not None:
            d["adjust"] = {
                "status_path": list(self.adjust.status_path),
                "argument": self.adjust.argument,
                "delta": self.adjust.delta,
                "minimum": self.adjust.minimum,
                "maximum": self.adjust.maximum,
            }
        return d


@dataclass
class ToolOutcome:
    call: DeviceToolCall
    ok: bool
    arguments: dict[str, Any]
    result: Any = None
    error: Optional[str] = None
    previous: Optional[int] = None  # value read before a relative adjust


@dataclass
class IntentResult:
    """What to do with an utterance without asking the LLM.

    reply          text to speak, always starting with a server emotion emoji
                   (empty string = say nothing, e.g. "callate").
    tool_calls     device MCP tools to run (in order) before speaking.
    skip_llm       True for every matched intent: the LLM never sees it.
    end_session    close the voice session after speaking (device goes idle).
    stop_speaking  abort whatever Clawdin is saying right now.
    failure_reply  spoken instead of ``reply`` if any tool call fails.
                   When the device does not have the tool at all, the reply is
                   UNSUPPORTED_REPLY instead.
    finalize       optional builder for replies that depend on tool results.
    deferred       set when the reply needs the network (weather): the hook
                   sends the transcript first and awaits this in the background.
                   It returns the real IntentResult, or None to let the LLM
                   answer (e.g. an unknown place).
    """

    intent: str
    reply: str
    tool_calls: list[DeviceToolCall] = field(default_factory=list)
    skip_llm: bool = True
    end_session: bool = False
    stop_speaking: bool = False
    failure_reply: Optional[str] = None
    finalize: Optional[Callable[[list[ToolOutcome]], str]] = None
    slots: dict[str, Any] = field(default_factory=dict)
    deferred: Optional[Callable[[], Awaitable[Optional["IntentResult"]]]] = None

    @property
    def emoji(self) -> str:
        return emotion_of(self.reply)[0]

    @property
    def emotion(self) -> str:
        return emotion_of(self.reply)[1]

    def final_reply(self, outcomes: list[ToolOutcome]) -> str:
        if any(not o.ok and is_unsupported_tool_error(o.error) for o in outcomes):
            return UNSUPPORTED_REPLY
        if self.finalize is not None:
            try:
                return self.finalize(outcomes)
            except Exception:  # never let a reply builder kill the turn
                pass
        if any(not o.ok for o in outcomes) and self.failure_reply is not None:
            return self.failure_reply
        return self.reply

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "reply": self.reply,
            "emotion": self.emotion if self.reply else None,
            "tool_calls": [c.to_dict() for c in self.tool_calls],
            "skip_llm": self.skip_llm,
            "end_session": self.end_session,
            "stop_speaking": self.stop_speaking,
            "failure_reply": self.failure_reply,
            "slots": dict(self.slots),
        }
