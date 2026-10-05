"""Registro del proveedor Claude de Clawdin dentro de xiaozhi-server.

xiaozhi-server carga los LLM desde ``core/providers/llm/<type>/<type>.py`` y busca
la clase ``LLMProvider``. Para usar este proveedor sin tocar el código del server:

1. Copiá este archivo a ``core/providers/llm/clawdin_claude/clawdin_claude.py``.
2. Hacé que ``D:\\clawdin\\server`` (o la carpeta equivalente en el VPS) esté en el
   ``PYTHONPATH``, o definí ``CLAWDIN_SERVER_DIR`` con esa ruta.
3. En el ``config.yaml`` usá ``type: clawdin_claude``.
"""

import os
import sys

_server_dir = os.environ.get("CLAWDIN_SERVER_DIR")
if _server_dir and _server_dir not in sys.path:
    sys.path.insert(0, _server_dir)

from clawdin.llm.provider import LLMProvider  # noqa: E402,F401
