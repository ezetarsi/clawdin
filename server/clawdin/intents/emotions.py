"""Emotion emojis understood by xiaozhi-server (core/utils/textUtils.py EMOJI_MAP).

Every Clawdin reply starts with one of these so the server can send the
matching {"type": "llm", "emotion": ...} message and the face reacts before
the audio starts. The TTS strips the leading emoji, so it is never spoken.
"""

from __future__ import annotations

EMOJI_MAP = {
    "😂": "funny",
    "😭": "crying",
    "😠": "angry",
    "😔": "sad",
    "😍": "loving",
    "😲": "surprised",
    "😱": "shocked",
    "🤔": "thinking",
    "😌": "relaxed",
    "😴": "sleepy",
    "😜": "silly",
    "🙄": "confused",
    "😶": "neutral",
    "🙂": "happy",
    "😆": "laughing",
    "😳": "embarrassed",
    "😉": "winking",
    "😎": "cool",
    "🤤": "delicious",
    "😘": "kissy",
    "😏": "confident",
}

HAPPY = "🙂"
WINK = "😉"
COOL = "😎"
RELAXED = "😌"
THINKING = "🤔"
SAD = "😔"
NEUTRAL = "😶"
SURPRISED = "😲"
EMBARRASSED = "😳"
SLEEPY = "😴"
LAUGHING = "😆"


def emotion_of(text: str) -> tuple[str, str]:
    """Same rule as the server: first known emoji in the text, else happy."""
    for ch in text or "":
        if ch in EMOJI_MAP:
            return ch, EMOJI_MAP[ch]
    return HAPPY, "happy"


def with_emoji(emoji: str, text: str) -> str:
    if emoji not in EMOJI_MAP:
        raise ValueError(f"emoji {emoji!r} no está en el mapa del servidor")
    return f"{emoji} {text}".strip()


def starts_with_known_emoji(text: str) -> bool:
    return bool(text) and text[0] in EMOJI_MAP
