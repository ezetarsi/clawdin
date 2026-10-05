"""Puente para que xiaozhi-esp32-server encuentre el ASR de Clawdin.

El servidor carga los ASR así (core/utils/asr.py, create_instance):

    if os.path.exists(os.path.join("core", "providers", "asr", f"{type}.py")):
        import core.providers.asr.<type>
        return <módulo>.ASRProvider(config, delete_audio_file)

O sea: con ``type: clawdin_asr`` en el config, este archivo tiene que estar en
``core/providers/asr/clawdin_asr.py`` dentro del directorio desde donde corre
``app.py`` (en Docker: /opt/xiaozhi-esp32-server). Lo copia
``clawdin/deploy/install_into_server.py``. El código de verdad vive en el
paquete ``clawdin`` (server/ del repo de Clawdin), que tiene que estar en
PYTHONPATH o en CLAWDIN_SERVER_DIR.
"""

import os
import sys

try:
    from clawdin.asr.provider import ClawdinASRProvider as ASRProvider
except ModuleNotFoundError as exc:
    if exc.name not in ("clawdin", "clawdin.asr", "clawdin.asr.provider"):
        raise
    _server_dir = os.environ.get("CLAWDIN_SERVER_DIR")
    if not _server_dir:
        raise ModuleNotFoundError(
            "No encuentro el paquete 'clawdin'. Agregá la carpeta server/ de Clawdin "
            "a PYTHONPATH o definí CLAWDIN_SERVER_DIR con su ruta."
        ) from exc
    if _server_dir not in sys.path:
        sys.path.insert(0, _server_dir)
    from clawdin.asr.provider import ClawdinASRProvider as ASRProvider

__all__ = ["ASRProvider"]
