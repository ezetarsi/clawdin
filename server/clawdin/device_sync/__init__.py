"""Ajustes del aparato desde el Studio, aplicados la próxima vez que Clawdin se conecta.

Clawdin no está siempre conectado: abre el websocket con xiaozhi-server cuando
lo despertás y el server lo cierra a los ~2 minutos de silencio. Por eso el
Studio no le habla en vivo:

1. El Studio guarda lo que pediste en ``settings.json`` (``device`` y
   ``wifi_ops``, cada cambio con un número de revisión).
2. Cuando Clawdin se conecta y sus herramientas MCP están listas, el gancho de
   ``helloHandle.py`` (``xiaozhi_hook.py``, parche en ``hello_patch.py``) aplica
   lo pendiente con esas herramientas, lee cómo quedó el aparato y lo escribe
   en ``status.json`` (versión, batería, volumen, brillo, redes, última vez).
3. El Studio lee ``status.json``: muestra el estado y borra de ``settings.json``
   las redes ya aplicadas (con su contraseña).

Módulos:

* ``state``: rutas, lectura y escritura de ``status.json`` y qué está pendiente
  (sólo biblioteca estándar: lo usan el Studio y xiaozhi-server).
* ``sync``: aplica lo pendiente con una función ``call_tool`` (sin xiaozhi).
* ``xiaozhi_hook``: el gancho dentro de xiaozhi-server.
* ``hello_patch``: inserta el gancho en ``core/handle/helloHandle.py``.
"""
