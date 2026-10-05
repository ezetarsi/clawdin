"""API de Clawdin Studio: la página web del VPS para flashear, actualizar y elegir la voz.

Módulos:

* ``settings_store``: los ajustes del Studio (``settings.json``). Sólo usa la
  biblioteca estándar, porque el proveedor de TTS lo lee dentro de
  xiaozhi-server en cada frase.
* ``fsutil``: escrituras atómicas.
* ``config``: configuración desde el entorno (``STUDIO_TOKEN``, ``STUDIO_DATA_DIR``...).
* ``security``: token Bearer, límite de intentos fallidos, rutas seguras, origen.
* ``firmware``: versiones de firmware, validación de imágenes ESP32 y el OTA.
* ``voices``: catálogo de voces y muestras.
* ``voice_bridge``: Hablar desde el navegador (tickets y el puente WebSocket con xiaozhi-server).
* ``access_log``: log de acceso sin la query de las URLs.
* ``app``: la aplicación aiohttp (``create_app``).
* ``testing``: imágenes ESP32 falsas y ayudas para los tests.

Para correrla: ``python -m clawdin.studio_api`` (ver README.md).

Este archivo no importa aiohttp a propósito: el TTS importa ``settings_store``
y no tiene por qué cargar el resto.
"""

API_VERSION = "1.0.0"

__all__ = ["API_VERSION"]
