"""deploy/ con Clawdin Studio: que el servicio, los volúmenes, Caddy, la imagen y el
.env encajen con lo que esperan la API del Studio, el TTS y el OTA de xiaozhi.

No levanta Docker ni Caddy (en la PC no hay): lee los archivos y los compara con
el código. La sintaxis de docker-compose.yml y del Caddyfile la valida la CI con
``docker compose config`` y ``caddy validate`` (.github/workflows/tests.yml).
"""

import re
import sys
from pathlib import Path, PurePosixPath

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import REPO_ROOT, SERVER_DIR, XIAOZHI_DIR  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.config import StudioConfig  # noqa: E402
from clawdin.studio_api.settings_store import DEFAULT_DATA_DIR, SETTINGS_FILE_NAME  # noqa: E402

DEPLOY = REPO_ROOT / "deploy"
COMPOSE = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text(encoding="utf-8"))
LAN = yaml.safe_load((DEPLOY / "docker-compose.lan.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
DOCKERFILE = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
CADDYFILE = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
WORKDIR = PurePosixPath(re.search(r"^WORKDIR\s+(\S+)$", DOCKERFILE, flags=re.MULTILINE).group(1))
UPSTREAM_OTA_CC = REPO_ROOT / "third_party" / "xiaozhi-esp32" / "main" / "ota.cc"


def mounts(service: str) -> dict:
    """{ruta en el contenedor: (origen, opciones)}"""
    result = {}
    for volume in SERVICES[service].get("volumes", []):
        source, target, *options = volume.split(":")
        result[PurePosixPath(target)] = (source, options)
    return result


def caddy_blocks() -> dict:
    """{matcher del handle: texto del bloque} del sitio de CLAWDIN_DOMAIN."""
    blocks = {}
    for match in re.finditer(r"^\thandle( [^ {]+)? \{\n(.*?)^\t\}", CADDYFILE, flags=re.MULTILINE | re.DOTALL):
        blocks[(match.group(1) or "").strip()] = match.group(2)
    return blocks


# --------------------------------------------------------------------------- el servicio
def test_studio_runs_the_api_from_the_same_image():
    studio, xiaozhi = SERVICES["studio"], SERVICES["xiaozhi"]
    assert studio["image"] == xiaozhi["image"]
    assert studio["build"] == xiaozhi["build"], "los dos declaran la misma build (up --build la arma antes de crearlos)"
    assert studio["entrypoint"] == ["python", "-m", "clawdin.studio_api"]
    assert studio.get("command") == []
    assert PurePosixPath(studio["working_dir"]) == WORKDIR


def test_studio_only_gets_its_own_variables():
    studio = SERVICES["studio"]
    assert "env_file" not in studio, "el Studio no necesita las claves de Anthropic ni de Groq"
    env = studio["environment"]
    assert re.fullmatch(r"\$\{STUDIO_TOKEN:\?.+\}", env["STUDIO_TOKEN"]), "sin token, compose no arranca"
    assert not any(re.search(r"(ANTHROPIC|GROQ|OPENAI|AUTH_KEY)", name) for name in env)
    # El TTS de xiaozhi lee la voz de data/studio/settings.json relativo a su carpeta de trabajo.
    assert PurePosixPath(env["STUDIO_DATA_DIR"]) == WORKDIR / DEFAULT_DATA_DIR.as_posix()
    assert "STUDIO_DATA_DIR" not in SERVICES["xiaozhi"].get("environment", {})


def test_proxies_and_ota_url_of_the_studio(tmp_path):
    """Detrás de Caddy se le cree a la red de Docker; en la red local (sin Caddy), a nadie.
    Y el Studio sabe la URL de OTA del server (de CLAWDIN_DOMAIN) para controlar el firmware."""
    env = SERVICES["studio"]["environment"]
    default = re.fullmatch(r"\$\{STUDIO_TRUSTED_PROXIES:-(.+)\}", env["STUDIO_TRUSTED_PROXIES"]).group(1)
    assert set(default.split(",")) == {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"}
    assert LAN["services"]["studio"]["environment"]["STUDIO_TRUSTED_PROXIES"] == "none"
    assert "8080:8080" in LAN["services"]["studio"]["ports"]
    assert env["STUDIO_EXPECTED_OTA_URL"] == "${STUDIO_EXPECTED_OTA_URL:-}"
    config = StudioConfig.from_env({"STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "studio"),
                                    "CLAWDIN_DOMAIN": "clawdin.example.com", "CLAWDIN_VISION_URL": "",
                                    "STUDIO_EXPECTED_OTA_URL": "", "STUDIO_TRUSTED_PROXIES": default})
    assert config.expected_ota_url == "https://clawdin.example.com/xiaozhi/ota/"
    assert len(config.trusted_proxies) == 4


def test_env_example_has_the_studio_token_and_no_studio_paths():
    lines = (DEPLOY / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "STUDIO_TOKEN=" in lines, "STUDIO_TOKEN vacío en el ejemplo"
    # El .env lo lee también xiaozhi: con STUDIO_DATA_DIR ahí, el TTS buscaría la voz en otro lado.
    for line in lines:
        assert not re.match(r"^\s*(STUDIO_DATA_DIR|STUDIO_SETTINGS_FILE)\s*=", line), line


def test_the_volumes_connect_the_studio_with_the_tts_and_the_ota(tmp_path):
    studio, xiaozhi = mounts("studio"), mounts("xiaozhi")
    data_dir = PurePosixPath(SERVICES["studio"]["environment"]["STUDIO_DATA_DIR"])
    # La API pone data/bin al lado de su carpeta de datos (STUDIO_OTA_BIN_DIR por defecto).
    config = StudioConfig(token=T.TOKEN, data_dir=tmp_path / "data" / "studio")
    assert config.ota_bin_dir == config.data_dir.parent / "bin"
    assert config.settings_file == config.data_dir / SETTINGS_FILE_NAME
    ota_bin = data_dir.parent / "bin"

    assert studio[data_dir][0] == xiaozhi[WORKDIR / "data" / "studio"][0] == "studio-data"
    assert studio[ota_bin][0] == xiaozhi[WORKDIR / "data" / "bin"][0] == "ota-bin"
    # El Studio escribe; xiaozhi sólo lee la voz y sirve el firmware.
    assert studio[data_dir][1] == [] and studio[ota_bin][1] == []
    assert xiaozhi[WORKDIR / "data" / "studio"][1] == ["ro"] and xiaozhi[WORKDIR / "data" / "bin"][1] == ["ro"]
    # El Studio no ve data/ entero (data/.config.yaml tiene CLAWDIN_AUTH_KEY).
    assert all(source != "xiaozhi-data" for source, _ in studio.values())
    assert xiaozhi[WORKDIR / "data"][0] == "xiaozhi-data"
    for name in ("studio-data", "ota-bin"):
        assert name in COMPOSE["volumes"]


def test_the_device_status_goes_from_xiaozhi_to_the_studio(tmp_path):
    from clawdin.device_sync.state import status_path

    studio, xiaozhi = mounts("studio"), mounts("xiaozhi")
    data_dir = PurePosixPath(SERVICES["studio"]["environment"]["STUDIO_DATA_DIR"])
    # xiaozhi lo escribe en data/device/status.json relativo a su carpeta de trabajo...
    written = WORKDIR / status_path({}).as_posix()
    assert xiaozhi[written.parent] == ("device-state", [])
    # ...y el Studio lo busca al lado de su carpeta de datos, de sólo lectura.
    config = StudioConfig(token=T.TOKEN, data_dir=tmp_path / "data" / "studio")
    assert config.device_status_file == config.data_dir.parent / "device" / "status.json"
    assert studio[data_dir.parent / "device"] == ("device-state", ["ro"])
    assert "device-state" in COMPOSE["volumes"]
    for service in ("xiaozhi", "studio"):
        assert "CLAWDIN_DEVICE_STATUS_FILE" not in (SERVICES[service].get("environment") or {})


def test_the_ota_handler_reads_the_bin_folder_the_studio_writes():
    handler = XIAOZHI_DIR / "core" / "api" / "ota_handler.py"
    if not handler.is_file():
        pytest.skip("no está xiaozhi-server en third_party")
    text = handler.read_text(encoding="utf-8")
    assert 'os.path.join(os.getcwd(), "data", "bin")' in text
    http_server = (XIAOZHI_DIR / "core" / "http_server.py").read_text(encoding="utf-8")
    assert '"/xiaozhi/ota/download/{filename}"' in http_server


def test_studio_is_hardened_and_has_a_healthcheck():
    studio = SERVICES["studio"]
    assert studio["read_only"] is True and studio["tmpfs"] == ["/tmp"]
    assert studio["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in studio["security_opt"]
    assert "ports" not in studio, "sólo lo ve Caddy"
    port = StudioConfig(token=T.TOKEN, data_dir=Path("datos")).port
    assert studio["expose"] == [str(port)]
    probe = " ".join(studio["healthcheck"]["test"])
    assert f"http://127.0.0.1:{port}/api/health" in probe
    assert LAN["services"]["studio"]["ports"] == [f"{port}:{port}"]


# --------------------------------------------------------------------------- Caddy
def test_caddy_routes_everything_through_one_domain():
    blocks = caddy_blocks()
    assert set(blocks) == {"/xiaozhi/ota/download/*", "/xiaozhi/*", "/mcp/*", ""}
    template = yaml.safe_load((SERVER_DIR / "config.example.yaml").read_text(encoding="utf-8"))
    ws_port, http_port = template["server"]["port"], template["server"]["http_port"]
    assert set(SERVICES["xiaozhi"]["expose"]) == {str(ws_port), str(http_port)}

    # 1. La descarga del OTA, sin el filtro de Device-Id.
    download = blocks["/xiaozhi/ota/download/*"]
    assert f"reverse_proxy xiaozhi:{http_port}" in download and "@desconocido" not in download

    # 2. El aparato: primero el filtro, después el proxy (route respeta el orden).
    device = blocks["/xiaozhi/*"]
    assert "route {" in device
    order = [line.strip() for line in device.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert order.index("respond @desconocido 404") < order.index(f"reverse_proxy /xiaozhi/v1* xiaozhi:{ws_port}")
    assert order.index("respond @desconocido 404") < order.index(f"reverse_proxy /xiaozhi/ota* xiaozhi:{http_port}")
    # El long-poll de la placa (device_sync/http_sync.py) va al HTTP de xiaozhi, también filtrado.
    from clawdin.device_sync.http_sync import PATH as SYNC_PATH

    sync_route = f"reverse_proxy {SYNC_PATH.rsplit('/', 1)[0]}/* xiaozhi:{http_port}"
    assert order.index("respond @desconocido 404") < order.index(sync_route)
    assert order[-2] == "respond 404"

    # 3. y 4. La visión no se usa; todo lo demás es el Studio.
    assert "respond 404" in blocks["/mcp/*"]
    studio_port = SERVICES["studio"]["expose"][0]
    assert blocks[""].strip() == f"reverse_proxy studio:{studio_port}"
    assert "header Device-Id {$CLAWDIN_DEVICE_ID}" in CADDYFILE
    assert "Strict-Transport-Security" in CADDYFILE
    assert set(SERVICES["caddy"]["depends_on"]) == {"xiaozhi", "studio"}


def test_the_nginx_example_passes_hablars_websocket():
    """Con el nginx de la guía, /api/voice/ws tiene que llegar al Studio como WebSocket.

    Sin el Upgrade, el Studio recibe un GET común y contesta 400 (Hablar no anda
    nunca); con el timeout por defecto (60 s) nginx cortaría una charla callada.
    """
    readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
    nginx = re.search(r"```nginx\n(.*?)```", readme, flags=re.DOTALL).group(1)
    match = re.search(r"location = /api/voice/ws \{(.*?)\n    \}", nginx, flags=re.DOTALL)
    assert match, "falta el location de Hablar en el ejemplo de nginx"
    block = match.group(1)
    studio_port = SERVICES["studio"]["expose"][0]
    assert f"proxy_pass http://127.0.0.1:{studio_port};" in block
    assert "proxy_http_version 1.1;" in block
    assert "proxy_set_header Upgrade $http_upgrade;" in block
    assert 'proxy_set_header Connection "upgrade";' in block
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in block
    max_seconds = 3600  # el tope de STUDIO_VOICE_MAX_SECONDS (config.py)
    for directive in ("proxy_read_timeout", "proxy_send_timeout"):
        seconds = int(re.search(directive + r" (\d+)s;", block).group(1))
        assert seconds > max_seconds, directive
    # Va antes del "location /" del Studio (más prolijo; nginx igual prefiere el "=").
    assert nginx.index("location = /api/voice/ws") < nginx.index("location / {")


def test_the_firmware_download_does_not_send_device_id():
    """Por qué existe la excepción del Caddyfile: Ota::Upgrade no manda Device-Id."""
    if not UPSTREAM_OTA_CC.is_file():
        pytest.skip("no está xiaozhi-esp32 en third_party")
    text = UPSTREAM_OTA_CC.read_text(encoding="utf-8")
    upgrade = text[text.index("bool Ota::Upgrade("):]
    upgrade = upgrade[:upgrade.index("\n}\n")]
    assert "CreateHttp" in upgrade and "Device-Id" not in upgrade
    assert 'SetHeader("Device-Id"' in text[:text.index("bool Ota::Upgrade(")], "el chequeo de versión sí lo manda"


# --------------------------------------------------------------------------- la imagen
def test_the_image_puts_the_page_and_samples_where_the_api_looks_by_default():
    copies = dict(re.findall(r"^COPY\s+(\S+)\s+(\S+)$", DOCKERFILE, flags=re.MULTILINE))
    package = PurePosixPath(copies["server/clawdin"])
    assert package == PurePosixPath("/opt/clawdin/server/clawdin")
    # config.py: REPO_ROOT = parents[3] de clawdin/studio_api/config.py.
    root = (package / "studio_api" / "config.py").parents[3]
    assert PurePosixPath(copies["studio/index.html"]).parent == root / "studio"
    assert PurePosixPath(copies["design/voz/muestras_preset"]) == root / "design" / "voz" / "muestras_preset"
    for source in copies:
        assert (REPO_ROOT / source).exists(), source
    assert "python -c \"import clawdin.studio_api.app" in DOCKERFILE


def _dockerignore_rules():
    rules = []
    for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = (line[1:] if negated else line).strip("/")
        regex = ""
        i = 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                regex, i = regex + "(?:.*/)?", i + 3
            elif pattern.startswith("**", i):
                regex, i = regex + ".*", i + 2
            elif pattern[i] == "*":
                regex, i = regex + "[^/]*", i + 1
            elif pattern[i] == "?":
                regex, i = regex + "[^/]", i + 1
            else:
                regex, i = regex + re.escape(pattern[i]), i + 1
        rules.append((negated, re.compile(regex)))
    return rules


def in_build_context(path: str) -> bool:
    """Como Docker: la última regla que coincide con el archivo o con una carpeta que lo contiene."""
    parts = path.split("/")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    excluded = False
    for negated, regex in _dockerignore_rules():
        if any(regex.fullmatch(prefix) for prefix in prefixes):
            excluded = not negated
    return not excluded


def test_dockerignore_keeps_what_the_image_copies_and_drops_secrets():
    for source in re.findall(r"^COPY\s+(\S+)\s+\S+$", DOCKERFILE, flags=re.MULTILINE):
        path = REPO_ROOT / source
        files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        assert files, source
        for file in files:
            relative = file.relative_to(REPO_ROOT).as_posix()
            assert in_build_context(relative), f"{relative} queda afuera del contexto de docker build"
    for secret in ("deploy/.env", ".env", "server/.env.local", ".venv/bin/python", "third_party/x/y.py",
                   "build/x.bin", "studio/test/api.test.mjs", "studio/tools/dev_server.mjs",
                   "design/voz/muestras/0_referencia_wall_e_3.mp3", "design/mockup/index.html", ".git/config"):
        assert not in_build_context(secret), f"{secret} entraría al contexto de docker build"
