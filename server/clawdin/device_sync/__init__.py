"""Ajustes del aparato desde el Studio: al toque si Clawdin está en línea, o cuando se conecta.

Clawdin no tiene el websocket de voz siempre abierto: lo abre cuando lo
despertás y el server lo cierra a los ~2 minutos de silencio. El Studio no le
habla directamente; hay dos caminos, los dos con el mismo plan:

* **En línea (long-poll, ``http_sync.py``):** mientras está libre y con WiFi, la
  placa le pregunta al server ``GET /xiaozhi/clawdin/sync`` (el server lo tiene
  hasta 25 s). Apenas el Studio guarda, el server le contesta con lo pendiente;
  la placa lo aplica con las mismas funciones que sus herramientas MCP y manda
  el informe por POST. Firmware: ``firmware/clawdin/sync``.
* **Al conectarse (el gancho del hello, ``xiaozhi_hook.py``):** el respaldo, para
  un firmware sin long-poll o si algo quedó pendiente:

1. El Studio guarda lo que pediste en ``settings.json`` (``device`` y
   ``wifi_ops``, cada cambio con un número de revisión).
2. Cuando Clawdin se conecta y sus herramientas MCP están listas, el gancho de
   ``helloHandle.py`` (``xiaozhi_hook.py``, parche en ``hello_patch.py``) aplica
   lo pendiente con esas herramientas, lee cómo quedó el aparato y lo escribe
   en ``status.json`` (versión, batería, volumen, brillo, redes, última vez).
3. El Studio lee ``status.json``: muestra el estado (y si está en línea:
   ``last_poll`` de hace menos de 40 s) y borra de ``settings.json`` las redes
   ya aplicadas (con su contraseña).

Módulos:

* ``state``: rutas, lectura y escritura de ``status.json`` y qué está pendiente
  (sólo biblioteca estándar: lo usan el Studio y xiaozhi-server).
* ``sync``: aplica lo pendiente con una función ``call_tool`` (sin xiaozhi).
* ``xiaozhi_hook``: el gancho del hello dentro de xiaozhi-server.
* ``http_sync``: el long-poll (rutas en el HTTP de xiaozhi, token como el websocket).
* ``hub``: el candado de status.json y el aviso a los long-polls (settings.json
  cambió, o el aparato abrió el websocket de voz).
* ``hello_patch``: inserta los ganchos en ``core/handle/helloHandle.py`` y
  ``core/http_server.py``.
"""
