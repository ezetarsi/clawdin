"""Herramientas de deploy de Clawdin para xiaozhi-esp32-server.

* ``install_into_server``: copia los puentes de LLM, TTS y ASR y aplica el parche
  de intents en un árbol de xiaozhi-server (idempotente, con ``--check``).
* ``render_config``: arma ``data/.config.yaml`` desde ``config.example.yaml``
  reemplazando ``${VARIABLE}`` con el entorno, y valida lo indispensable.
"""
