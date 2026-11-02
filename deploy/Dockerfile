# Imagen del servidor de Clawdin: el server oficial de xiaozhi + los proveedores de Clawdin
# (Claude, voz de robotito, Whisper en la nube y los intents deterministas).
# La misma imagen corre Clawdin Studio (python -m clawdin.studio_api, ver docker-compose.yml).
#
# Se construye desde la RAÍZ del repo de Clawdin (docker compose lo hace solo):
#   docker build -f deploy/Dockerfile -t clawdin-xiaozhi .
#
# La versión de upstream está fijada a 0.9.7: el parche de intents y los tests de
# integración se hicieron contra ese commit (87c6df7). Para cambiarla, pasá
# --build-arg XIAOZHI_IMAGE=... y corré los tests de nuevo.
ARG XIAOZHI_IMAGE=ghcr.io/xinnan-tech/xiaozhi-esp32-server:server_0.9.7
FROM ${XIAOZHI_IMAGE}

ENV TZ=America/Argentina/Buenos_Aires \
    PYTHONPATH=/opt/clawdin/server \
    CLAWDIN_SERVER_DIR=/opt/clawdin/server \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Base de zonas horarias: el server arma "{{current_time}}" con la hora local del contenedor.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

# La imagen base apunta pip al espejo de aliyun; -i usa PyPI directo.
COPY deploy/requirements-clawdin.txt /opt/clawdin/requirements-clawdin.txt
RUN pip install --no-cache-dir -i https://pypi.org/simple \
        -r /opt/clawdin/requirements-clawdin.txt \
        -c /opt/xiaozhi-esp32-server/requirements.txt

# edge-tts: upstream fija 7.2.6, pero desde oct-2026 Microsoft le contesta 403 a todo
# lo anterior a 7.3.1 (cambió el Sec-MS-GEC-Version) y Clawdin se queda mudo. Va aparte
# porque el -c de arriba lo traba en 7.2.6; sus dependencias ya están en la imagen.
RUN pip install --no-cache-dir -i https://pypi.org/simple edge-tts==7.3.1

COPY server/clawdin /opt/clawdin/server/clawdin
COPY server/config.example.yaml /opt/clawdin/config.template.yaml

# La voz de robotito, con el procesador donde se construye (el del VPS): pedalboard
# 0.9.25 traía instrucciones AVX512-FP16 y moría con SIGILL (exit 132) apenas se
# importaba. Mejor que falle acá que en la primera frase del server o en el Studio.
RUN python -c "import numpy as np; from clawdin.tts.robot_voice import apply_robot_voice; t = np.arange(4800) / 24000; y = apply_robot_voice((0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24000); assert y.shape == t.shape and np.isfinite(y).all()" \
 || { echo "La voz de robotito no anda en este procesador (exit 132 = SIGILL: pedalboard usa instrucciones que la CPU no tiene). Fijá otra versión de pedalboard en deploy/requirements-clawdin.txt." >&2; exit 1; }
COPY deploy/entrypoint.sh /opt/clawdin/entrypoint.sh

# Clawdin Studio: sólo lo que se publica de la página (sin tests ni herramientas;
# vendor/ es esptool-js, que la página carga del mismo origen) y las muestras de
# voz ya grabadas. La API las busca en estas rutas por defecto
# (STUDIO_STATIC_DIR y STUDIO_SAMPLES_DIR, ver server/clawdin/studio_api/README.md).
COPY studio/index.html /opt/clawdin/studio/index.html
COPY studio/favicon.svg /opt/clawdin/studio/favicon.svg
COPY studio/css /opt/clawdin/studio/css
COPY studio/js /opt/clawdin/studio/js
COPY studio/face /opt/clawdin/studio/face
COPY studio/vendor /opt/clawdin/studio/vendor
COPY design/voz/muestras_preset /opt/clawdin/design/voz/muestras_preset

# Puentes de LLM/TTS/ASR/memoria en core/providers, parche de intents en core/handle/intentHandler.py
# y los de los ajustes del Studio al aparato (clawdin.device_sync) en core/handle/helloHandle.py
# y core/http_server.py (el long-poll de la placa).
# Después, que la API del Studio cargue con las versiones de la imagen (aiohttp, edge-tts).
RUN python -m clawdin.deploy.install_into_server /opt/xiaozhi-esp32-server \
 && python -m clawdin.deploy.install_into_server /opt/xiaozhi-esp32-server --check \
 && python -c "import clawdin.studio_api.app, clawdin.studio_api.voices" \
 && test -f /opt/clawdin/studio/index.html \
 && sed -i 's/\r$//' /opt/clawdin/entrypoint.sh \
 && chmod 0755 /opt/clawdin/entrypoint.sh

WORKDIR /opt/xiaozhi-esp32-server
ENTRYPOINT ["/opt/clawdin/entrypoint.sh"]
CMD ["python", "app.py"]
