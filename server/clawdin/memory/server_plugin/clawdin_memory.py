"""Puente para que xiaozhi-esp32-server encuentre la memoria de Clawdin.

El servidor carga las memorias así (core/utils/memory.py, create_instance):

    if os.path.exists(os.path.join("core", "providers", "memory", type, f"{type}.py")):
        import core.providers.memory.<type>.<type>
        return <módulo>.MemoryProvider(config, summary_memory)

O sea: con ``type: clawdin_memory`` en el config, este archivo tiene que estar
en ``core/providers/memory/clawdin_memory/clawdin_memory.py`` dentro del
directorio desde donde corre ``app.py`` (en Docker: /opt/xiaozhi-esp32-server).
Lo copia ``clawdin/deploy/install_into_server.py``. El código de verdad vive en
el paquete ``clawdin`` (server/ del repo de Clawdin), que tiene que estar en
PYTHONPATH o en CLAWDIN_SERVER_DIR.
"""

import os
import sys

try:
    from clawdin.memory.provider import ClawdinMemoryProvider as MemoryProvider
except ModuleNotFoundError as exc:
    if exc.name not in ("clawdin", "clawdin.memory", "clawdin.memory.provider"):
        raise
    _server_dir = os.environ.get("CLAWDIN_SERVER_DIR")
    if not _server_dir:
        raise ModuleNotFoundError(
            "No encuentro el paquete 'clawdin'. Agregá la carpeta server/ de Clawdin "
            "a PYTHONPATH o definí CLAWDIN_SERVER_DIR con su ruta."
        ) from exc
    if _server_dir not in sys.path:
        sys.path.insert(0, _server_dir)
    from clawdin.memory.provider import ClawdinMemoryProvider as MemoryProvider

__all__ = ["MemoryProvider"]
