# Imagen del servidor de Clawdin: el server oficial de xiaozhi + los proveedores de Clawdin
# (Claude, voz de robotito, Whisper en la nube y los intents deterministas).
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

COPY server/clawdin /opt/clawdin/server/clawdin
COPY server/config.example.yaml /opt/clawdin/config.template.yaml
COPY deploy/entrypoint.sh /opt/clawdin/entrypoint.sh

# Puentes de LLM/TTS/ASR en core/providers y parche de intents en core/handle/intentHandler.py.
RUN python -m clawdin.deploy.install_into_server /opt/xiaozhi-esp32-server \
 && python -m clawdin.deploy.install_into_server /opt/xiaozhi-esp32-server --check \
 && sed -i 's/\r$//' /opt/clawdin/entrypoint.sh \
 && chmod 0755 /opt/clawdin/entrypoint.sh

WORKDIR /opt/xiaozhi-esp32-server
ENTRYPOINT ["/opt/clawdin/entrypoint.sh"]
CMD ["python", "app.py"]
