"""Puente para que xiaozhi-esp32-server encuentre la voz de Clawdin.

El servidor carga los TTS asi (core/utils/tts.py, create_instance):

    if os.path.exists(os.path.join("core", "providers", "tts", f"{type}.py")):
        import core.providers.tts.<type>
        return <modulo>.TTSProvider(config, delete_audio_file)

O sea: con ``type: clawdin_robot`` en el config, este archivo tiene que estar
en ``core/providers/tts/clawdin_robot.py`` dentro del directorio desde donde
corre ``app.py`` (en Docker: /opt/xiaozhi-esp32-server). Copialo o montalo
ahi. El codigo de verdad vive en el paquete ``clawdin`` (server/ del repo de
Clawdin), que tiene que estar en PYTHONPATH o en CLAWDIN_SERVER_DIR.
"""

import os
import sys

try:
    from clawdin.tts.provider import ClawdinRobotTTSProvider as TTSProvider
except ModuleNotFoundError as exc:
    if exc.name not in ("clawdin", "clawdin.tts", "clawdin.tts.provider"):
        raise
    _server_dir = os.environ.get("CLAWDIN_SERVER_DIR")
    if not _server_dir:
        raise ModuleNotFoundError(
            "No encuentro el paquete 'clawdin'. Agregá la carpeta server/ de Clawdin "
            "a PYTHONPATH o definí CLAWDIN_SERVER_DIR con su ruta."
        ) from exc
    if _server_dir not in sys.path:
        sys.path.insert(0, _server_dir)
    from clawdin.tts.provider import ClawdinRobotTTSProvider as TTSProvider

__all__ = ["TTSProvider"]
