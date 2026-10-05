"""Voz de Clawdin: Edge TTS es-AR + efecto de robotito.

* ``robot_voice``: el efecto (funcion pura) y los presets.
* ``edge_synth``: Edge TTS + efecto, usable desde cualquier parte.
* ``provider``: proveedor para xiaozhi-esp32-server (solo dentro del servidor).
* ``render_samples``: genera muestras de todos los presets.

``provider`` no se importa aca a proposito: necesita el codigo del servidor.
"""

from .robot_voice import (
    DEFAULT_PRESET_NAME,
    PRESETS,
    RobotVoicePreset,
    UnknownPresetError,
    apply_robot_voice,
    get_preset,
    list_presets,
)

__all__ = [
    "DEFAULT_PRESET_NAME",
    "PRESETS",
    "RobotVoicePreset",
    "UnknownPresetError",
    "apply_robot_voice",
    "get_preset",
    "list_presets",
]
