"""Proveedor de LLM (Claude) y persona de Clawdin para xiaozhi-server."""

from .persona import (
    ALLOWED_EMOJIS,
    CLAWDIN_IDENTITY,
    FALLBACK_MESSAGES,
    PERSONA_SIGNATURE,
    TEMPLATE_PATH,
    load_template,
    render_system_prompt,
)
from .provider import ClaudeLLMProvider, LLMProvider

__all__ = [
    "ALLOWED_EMOJIS",
    "CLAWDIN_IDENTITY",
    "FALLBACK_MESSAGES",
    "PERSONA_SIGNATURE",
    "TEMPLATE_PATH",
    "ClaudeLLMProvider",
    "LLMProvider",
    "load_template",
    "render_system_prompt",
]
