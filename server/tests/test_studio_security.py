"""Seguridad de la API de Clawdin Studio (aiohttp de verdad en 127.0.0.1, sin red).

Token Bearer obligatorio en /api (salvo /api/health), token equivocado,
límite de intentos fallidos, X-Forwarded-For sólo desde proxies de confianza,
CORS sólo para el origen del Studio, rutas que intentan salir de la carpeta,
sin listado de carpetas, extensiones permitidas y /files de sólo lectura.
"""

import asyncio
import ipaddress
import json
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.studio_api import security  # noqa: E402
from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.app import STATIC_SUFFIXES  # noqa: E402
from clawdin.studio_api.config import ConfigError, StudioConfig  # noqa: E402

SECRET = "SECRETO-QUE-NO-TIENE-QUE-SALIR"

PROTECTED = [
    ("GET", "/api/settings", None),
    ("PUT", "/api/settings", {"voice_preset": "G"}),
    ("GET", "/api/voices", None),
    ("GET", "/api/firmware/versions", None),
    ("POST", "/api/firmware/upload", None),
    ("GET", "/api/firmware/ota-target", None),
    ("POST", "/api/firmware/ota-target", {"version": "1.2.0"}),
    ("GET", "/api/no-existe", None),
    ("DELETE", "/api/settings", None),
]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def site(tmp_path):
    """Una carpeta con la página, datos del Studio y secretos alrededor."""
    static = tmp_path / "static"
    (static / "js").mkdir(parents=True)
    (static / "face").mkdir()
    (static / "index.html").write_text("<h1>Clawdin Studio</h1>", encoding="utf-8")
    (static / "js" / "app.js").write_text("console.log('hola')", encoding="utf-8")
    (static / "face" / "index.html").write_text("cara", encoding="utf-8")
    (static / ".env").write_text(SECRET, encoding="utf-8")
    (static / "server.py").write_text(SECRET, encoding="utf-8")
    (static / "notas.md").write_text(SECRET, encoding="utf-8")
    (static / "package.json").write_text(SECRET, encoding="utf-8")
    (static / ".git").mkdir()
    (static / ".git" / "config.json").write_text(SECRET, encoding="utf-8")
    (tmp_path / "secret.txt").write_text(SECRET, encoding="utf-8")
    (tmp_path / "secret.json").write_text(SECRET, encoding="utf-8")
    data = tmp_path / "data" / "studio"
    data.mkdir(parents=True)
    (data / "settings.json").write_text(json.dumps({"voice_preset": "wall_e_3", "nota": SECRET}), encoding="utf-8")
    return tmp_path


def run(coro):
    return asyncio.run(coro)


async def send(client, method, path, body=None, headers=None):
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    response = await client.request(method, path, **kwargs)
    text = await response.text()
    return response, text


# --------------------------------------------------------------------------- token
def test_health_is_public(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            response, text = await send(client, "GET", "/api/health")
            assert response.status == 200
            assert json.loads(text)["status"] == "ok"

    run(go())


@pytest.mark.parametrize("method, path, body", PROTECTED)
def test_every_api_route_needs_the_token(site, method, path, body):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            response, text = await send(client, method, path, body)
            assert response.status == 401
            assert response.headers["WWW-Authenticate"].startswith("Bearer")
            assert json.loads(text)["error"]
            assert response.headers["Cache-Control"] == "no-store"

    run(go())


@pytest.mark.parametrize("header", [
    "Bearer " + T.TOKEN[:-1],
    "Bearer " + T.TOKEN + "x",
    "Bearer " + T.TOKEN.upper(),
    "Bearer ",
    "Basic " + T.TOKEN,
    T.TOKEN,
    "Bearer " + "a" * 5000,
])
def test_wrong_token_is_rejected(site, header):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            response, _ = await send(client, "GET", "/api/settings", headers={"Authorization": header})
            assert response.status == 401
            assert "invalid_token" in response.headers["WWW-Authenticate"]

    run(go())


def test_right_token_works_and_lowercase_scheme_too(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            for header in (f"Bearer {T.TOKEN}", f"bearer {T.TOKEN}", f"  Bearer   {T.TOKEN}  "):
                response, _ = await send(client, "GET", "/api/settings", headers={"Authorization": header})
                assert response.status == 200, header
            response, text = await send(client, "GET", "/api/no-existe", headers=T.auth())
            assert response.status == 404 and json.loads(text)["error"]

    run(go())


def test_token_is_compared_in_constant_time(monkeypatch):
    calls = []
    real = security.hmac.compare_digest

    def spy(a, b):
        calls.append((len(a), len(b)))
        return real(a, b)

    monkeypatch.setattr(security.hmac, "compare_digest", spy)
    assert security.token_matches(T.TOKEN, T.TOKEN)
    assert not security.token_matches("corto", T.TOKEN)
    assert calls == [(32, 32), (32, 32)]  # se comparan digests del mismo largo


@pytest.mark.parametrize("token", ["", "corto", "x" * 31, " " + "x" * 40, "x" * 20 + " " + "x" * 20, "ñ" * 40])
def test_config_refuses_weak_or_odd_tokens(tmp_path, token):
    with pytest.raises(ConfigError):
        StudioConfig(token=token, data_dir=tmp_path)


def test_config_from_env_requires_token_and_data_dir(tmp_path):
    with pytest.raises(ConfigError, match="STUDIO_TOKEN"):
        StudioConfig.from_env({"STUDIO_DATA_DIR": str(tmp_path)})
    with pytest.raises(ConfigError, match="STUDIO_DATA_DIR"):
        StudioConfig.from_env({"STUDIO_TOKEN": T.TOKEN})
    config = StudioConfig.from_env({
        "STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "data" / "studio"),
        "STUDIO_ORIGIN": "https://studio.example.com/", "CLAWDIN_DOMAIN": "clawdin.example.com",
    })
    assert config.ota_bin_dir == (tmp_path / "data" / "bin").resolve()
    assert config.settings_file == (tmp_path / "data" / "studio" / "settings.json").resolve()
    assert config.allowed_origins == ("https://studio.example.com",)
    assert config.device_ota_base_url == "https://clawdin.example.com/xiaozhi/ota/download/"
    assert config.expected_ota_url == "https://clawdin.example.com/xiaozhi/ota/"
    # Por defecto sólo se le cree X-Forwarded-For a loopback; docker-compose.yml declara las redes de Docker.
    assert config.trusted_proxies == (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
    assert T.TOKEN not in repr(config)


def test_expected_ota_url_comes_from_the_domain_the_vision_url_or_explicitly(tmp_path):
    base = {"STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "data" / "studio")}
    assert StudioConfig.from_env(base).expected_ota_url is None
    # Red local (docker-compose.lan.yml): la misma base que la descarga del OTA.
    lan = StudioConfig.from_env({**base, "CLAWDIN_DOMAIN": "localhost",
                                 "CLAWDIN_VISION_URL": "http://192.168.1.50:8003/mcp/vision/explain"})
    assert lan.expected_ota_url == "http://192.168.1.50:8003/xiaozhi/ota/"
    assert lan.device_ota_base_url == "http://192.168.1.50:8003/xiaozhi/ota/download/"
    explicit = StudioConfig.from_env({**base, "CLAWDIN_DOMAIN": "clawdin.example.com",
                                      "STUDIO_EXPECTED_OTA_URL": "https://ota.example.com/xiaozhi/ota/"})
    assert explicit.expected_ota_url == "https://ota.example.com/xiaozhi/ota/"
    for bad in ("ftp://x/xiaozhi/ota/", "https://x/xiaozhi/ota/?a=1", "https://x/a b", 'https://x/"'):
        with pytest.raises(ConfigError, match="URL de OTA"):
            StudioConfig.from_env({**base, "STUDIO_EXPECTED_OTA_URL": bad})
    proxies = StudioConfig.from_env({**base, "STUDIO_TRUSTED_PROXIES": "none"}).trusted_proxies
    assert proxies == ()


# --------------------------------------------------------------------------- intentos fallidos
def test_failed_attempts_are_rate_limited_then_released(site):
    clock = Clock()
    config = T.make_config(site, auth_max_failures=3, auth_window_seconds=60)

    async def go():
        async with T.studio_client(config, clock=clock) as client:
            bad = {"Authorization": "Bearer equivocado-equivocado-equivocado-1234"}
            for _ in range(3):
                response, _ = await send(client, "GET", "/api/settings", headers=bad)
                assert response.status == 401
            # Bloqueado: ni siquiera con el token correcto (si no, se podría seguir probando).
            response, text = await send(client, "GET", "/api/settings", headers=T.auth())
            assert response.status == 429
            assert 1 <= int(response.headers["Retry-After"]) <= 60
            assert json.loads(text)["error"]
            # Sin token tampoco pasa, pero /api/health y la página sí.
            assert (await send(client, "GET", "/api/health"))[0].status == 200
            clock.now += 61
            response, _ = await send(client, "GET", "/api/settings", headers=T.auth())
            assert response.status == 200

    run(go())


def test_missing_token_does_not_count_as_a_failed_attempt(site):
    config = T.make_config(site, auth_max_failures=2, auth_window_seconds=60)

    async def go():
        async with T.studio_client(config, clock=Clock()) as client:
            for _ in range(5):
                assert (await send(client, "GET", "/api/settings"))[0].status == 401
            assert (await send(client, "GET", "/api/settings", headers=T.auth()))[0].status == 200

    run(go())


def test_forwarded_for_is_ignored_from_untrusted_peers(site):
    config = T.make_config(site, auth_max_failures=2, auth_window_seconds=60, trusted_proxies=())

    async def go():
        async with T.studio_client(config, clock=Clock()) as client:
            for n in range(2):
                headers = {"Authorization": "Bearer nope", "X-Forwarded-For": f"203.0.113.{n}"}
                assert (await send(client, "GET", "/api/settings", headers=headers))[0].status == 401
            # Cambiar X-Forwarded-For no esquiva el bloqueo: la IP es la de la conexión.
            headers = {**T.auth(), "X-Forwarded-For": "198.51.100.7"}
            assert (await send(client, "GET", "/api/settings", headers=headers))[0].status == 429

    run(go())


def test_forwarded_for_is_used_behind_a_trusted_proxy(site):
    loopback = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
    config = T.make_config(site, auth_max_failures=2, auth_window_seconds=60, trusted_proxies=loopback)

    async def go():
        async with T.studio_client(config, clock=Clock()) as client:
            attacker = {"X-Forwarded-For": "203.0.113.9"}
            for _ in range(2):
                headers = {**attacker, "Authorization": "Bearer nope"}
                assert (await send(client, "GET", "/api/settings", headers=headers))[0].status == 401
            assert (await send(client, "GET", "/api/settings", headers={**attacker, **T.auth()}))[0].status == 429
            # Otro cliente detrás del mismo Caddy sigue entrando.
            user = {"X-Forwarded-For": "198.51.100.7", **T.auth()}
            assert (await send(client, "GET", "/api/settings", headers=user))[0].status == 200
            # Un X-Forwarded-For inventado por el atacante delante del de Caddy no lo salva.
            spoof = {"X-Forwarded-For": "198.51.100.7, 203.0.113.9", **T.auth()}
            assert (await send(client, "GET", "/api/settings", headers=spoof))[0].status == 429

    run(go())


def test_client_key_rules():
    trusted = (ipaddress.ip_network("172.16.0.0/12"),)
    assert security.client_key("203.0.113.5", ["1.2.3.4"], trusted) == "203.0.113.5"
    assert security.client_key("172.18.0.2", ["1.2.3.4"], trusted) == "1.2.3.4"
    assert security.client_key("172.18.0.2", ["9.9.9.9, 1.2.3.4"], trusted) == "1.2.3.4"
    assert security.client_key("172.18.0.2", ["1.2.3.4, 172.18.0.3"], trusted) == "1.2.3.4"
    assert security.client_key("172.18.0.2", [], trusted) == "172.18.0.2"
    assert security.client_key("::ffff:203.0.113.5", [], trusted) == "203.0.113.5"
    # Un salto que no es una IP no puede ser una clave nueva en cada pedido: cuenta la conexión.
    assert security.client_key("172.18.0.2", ["totally-random-1"], trusted) == "172.18.0.2"
    assert security.client_key("172.18.0.2", ["1.2.3.4, inventado"], trusted) == "172.18.0.2"


def test_invented_forwarded_for_values_do_not_dodge_the_limit(site):
    loopback = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
    config = T.make_config(site, auth_max_failures=2, auth_window_seconds=60, trusted_proxies=loopback)

    async def go():
        async with T.studio_client(config, clock=Clock()) as client:
            for n in range(2):
                headers = {"X-Forwarded-For": f"no-es-una-ip-{n}", "Authorization": "Bearer nope"}
                assert (await send(client, "GET", "/api/settings", headers=headers))[0].status == 401
            headers = {"X-Forwarded-For": "otro-texto", **T.auth()}
            assert (await send(client, "GET", "/api/settings", headers=headers))[0].status == 429

    run(go())


def test_limiter_forgets_old_clients_and_caps_memory():
    clock = Clock()
    limiter = security.FailureLimiter(max_failures=2, window=10, clock=clock, max_clients=3)
    for n in range(10):
        limiter.record_failure(f"10.0.0.{n}")
    assert len(limiter._failures) == 3
    limiter.record_failure("a")
    limiter.record_failure("a")
    assert limiter.retry_after("a") == pytest.approx(10)
    clock.now += 10
    assert limiter.retry_after("a") == 0


# --------------------------------------------------------------------------- CORS y origen
def test_cors_preflight_only_for_the_studio_origin(site):
    config = T.make_config(site, allowed_origins=("https://studio.example.com",))

    async def go():
        async with T.studio_client(config) as client:
            preflight = {"Origin": "https://studio.example.com", "Access-Control-Request-Method": "PUT",
                         "Access-Control-Request-Headers": "authorization, content-type"}
            response, _ = await send(client, "OPTIONS", "/api/settings", headers=preflight)
            assert response.status == 204
            assert response.headers["Access-Control-Allow-Origin"] == "https://studio.example.com"
            assert "PUT" in response.headers["Access-Control-Allow-Methods"]
            assert "Authorization" in response.headers["Access-Control-Allow-Headers"]
            assert "Access-Control-Allow-Credentials" not in response.headers

            evil = {**preflight, "Origin": "https://evil.example.net"}
            response, _ = await send(client, "OPTIONS", "/api/settings", headers=evil)
            assert response.status == 403
            assert "Access-Control-Allow-Origin" not in response.headers

            response, _ = await send(client, "GET", "/api/settings",
                                     headers={**T.auth(), "Origin": "https://studio.example.com"})
            assert response.headers["Access-Control-Allow-Origin"] == "https://studio.example.com"
            assert "Origin" in response.headers["Vary"]
            response, _ = await send(client, "GET", "/api/settings",
                                     headers={**T.auth(), "Origin": "https://evil.example.net"})
            assert "Access-Control-Allow-Origin" not in response.headers

    run(go())


def test_writes_from_another_site_are_refused_even_with_the_token(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            headers = {**T.auth(), "Origin": "https://evil.example.net"}
            response, _ = await send(client, "PUT", "/api/settings", {"voice_preset": "G"}, headers)
            assert response.status == 403
            response, text = await send(client, "GET", "/api/settings", headers=T.auth())
            assert json.loads(text)["voice_preset"] == "wall_e_3"
            # El mismo origen (la página servida por esta misma API) sí puede.
            same = {**T.auth(), "Origin": str(client.make_url("")).rstrip("/")}
            response, _ = await send(client, "PUT", "/api/settings", {"voice_preset": "G"}, same)
            assert response.status == 200

    run(go())


def test_origin_allowed_rules():
    allowed = ("https://studio.example.com",)
    assert security.origin_allowed("https://studio.example.com", "otro", allowed)
    assert security.origin_allowed("https://STUDIO.example.com/", "otro", allowed)
    assert security.origin_allowed("http://127.0.0.1:8080", "127.0.0.1:8080", ())
    assert not security.origin_allowed("null", "null", allowed)
    assert not security.origin_allowed("https://studio.example.com.evil.net", "otro", allowed)
    assert not security.origin_allowed("file://", "", allowed)
    assert not security.origin_allowed(None, "studio.example.com", allowed)


def test_security_headers_everywhere(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            for path in ("/", "/api/health", "/files/nada", "/no-existe"):
                response, _ = await send(client, "GET", path)
                assert response.headers["X-Content-Type-Options"] == "nosniff", path
                assert response.headers["X-Frame-Options"] == "DENY", path
                assert response.headers["Referrer-Policy"] == "no-referrer", path

    run(go())


# --------------------------------------------------------------------------- rutas
@pytest.mark.parametrize("relative", [
    "../secret.txt", "..", ".", "", "js/../../secret.txt", "js/./app.js", "/etc/passwd", "js//app.js",
    "..\\secret.txt", "js\\app.js", "C:/Windows/win.ini", "c:secret.txt", "index.html\x00.js",
    ".env", ".git/config.json", "server.py", "notas.md", "js/", "js", "index.html.", "index.html ",
    " index.html", "index.html::$DATA", "*.html", "../static/index.html", "aux.js", "%2e%2e/secret.txt",
])
def test_safe_resolve_refuses(site, relative):
    assert security.safe_resolve(site / "static", relative, STATIC_SUFFIXES) is None


def test_safe_resolve_accepts_plain_files(site):
    root = site / "static"
    assert security.safe_resolve(root, "index.html", STATIC_SUFFIXES) == (root / "index.html").resolve()
    assert security.safe_resolve(root, "js/app.js", STATIC_SUFFIXES) == (root / "js" / "app.js").resolve()


def test_safe_resolve_refuses_symlinks_that_leave_the_root(site):
    link = site / "static" / "fuga.txt"
    try:
        link.symlink_to(site / "secret.txt")
    except (OSError, NotImplementedError):
        pytest.skip("este sistema no deja crear enlaces simbólicos")
    assert security.safe_resolve(site / "static", "fuga.txt", STATIC_SUFFIXES) is None


TRAVERSALS = [
    "/../secret.txt", "/..%2fsecret.txt", "/%2e%2e/secret.txt", "/%2e%2e%2fsecret.txt",
    "/js/..%2f..%2fsecret.txt", "/js/%2e%2e/%2e%2e/secret.txt", "/..%5csecret.txt", "/js%5c..%5c..%5csecret.txt",
    "/%2e%2e/%2e%2e/secret.json", "/static/../secret.txt", "//secret.txt", "/.env", "/.git/config.json",
    "/server.py", "/notas.md", "/package.json", "/%2eenv", "/index.html%00.js",
    "/files/../data/studio/settings.json", "/files/%2e%2e/data/studio/settings.json",
    "/files/firmware/..%2f..%2fsettings.json", "/files/firmware/%2e%2e/%2e%2e/settings.json",
    "/files/firmware/1.2.0/..%2f..%2f..%2fsettings.json", "/files/firmware/..%2fsettings.json/x",
    "/files/voices/..%2f..%2fsettings.json", "/files/voices/%2e%2e%2fsettings.json",
    "/files/settings.json", "/files/firmware/ota_target.json", "/files/firmware/.staging/x/app.bin",
    "/files/firmware/1.2.0/..%5c..%5csettings.json", "/files/firmware/1.2.0%2f..%2f..%2fsettings.json/app.bin",
]


LISTINGS = [
    "/files/", "/files/firmware/", "/files/firmware/1.2.0/", "/files/firmware/1.2.0", "/files/voices/",
    "/js/", "/js", "/.git/",
]


def test_traversal_attempts_never_leak_files_and_folders_are_not_listed(site):
    async def go():
        leaks = []
        async with T.studio_client(T.make_config(site)) as client:
            # El Studio tiene una versión subida, así hay archivos de verdad al lado.
            response = await client.post("/api/firmware/upload", data=T.form_for(T.build("1.2.0")), headers=T.auth())
            assert response.status == 201
            entry = await response.json()
            key = entry["manifest_url"].split("/")[-2]
            # Control: por el mismo camino crudo, lo legítimo sí llega.
            for raw_path in (entry["manifest_url"], entry["ota_url"], "/js/app.js", "/%6As/app.js", "/"):
                status, _ = await T.raw_request(client.host, client.port, raw_path)
                assert status == 200, raw_path
            keyed = [f"/files/firmware/1.2.0/{key}/..%2f..%2f..%2fsettings.json",
                     f"/files/firmware/1.2.0/{key}/%2e%2e/%2e%2e/%2e%2e/settings.json",
                     f"/files/firmware/1.2.0/{key}/version.json", f"/files/firmware/1.2.0/{key}/",
                     f"/files/firmware/1.2.0/{key}"]
            for raw_path in TRAVERSALS + LISTINGS + keyed:
                # Línea de pedido cruda: el cliente no normaliza ".." ni decodifica "%2e".
                status, body = await T.raw_request(client.host, client.port, raw_path)
                if status not in (400, 403, 404) or SECRET.encode() in body or b"voice_preset" in body \
                        or b"app.bin" in body or b"app.js" in body:
                    leaks.append((raw_path, status, body[:80]))
            # Con el token tampoco: /files y la página no dependen de él.
            for raw_path in TRAVERSALS[:6]:
                status, body = await T.raw_request(client.host, client.port, raw_path, headers=T.auth())
                if status not in (400, 403, 404) or SECRET.encode() in body:
                    leaks.append((raw_path, status, body[:80]))
        assert not leaks, leaks

    run(go())


def test_static_page_serves_only_allowed_files(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            response, text = await send(client, "GET", "/")
            assert response.status == 200 and "Clawdin Studio" in text
            assert response.headers["Content-Type"].startswith("text/html")
            response, _ = await send(client, "GET", "/js/app.js")
            assert response.status == 200
            response, text = await send(client, "GET", "/face/")
            assert response.status == 200 and text == "cara"
            for path in ("/server.py", "/notas.md", "/.env", "/package.json", "/Package.JSON", "/no-existe.html"):
                assert (await send(client, "GET", path))[0].status == 404, path

    run(go())


def test_files_are_read_only(site):
    async def go():
        async with T.studio_client(T.make_config(site)) as client:
            response = await client.post("/api/firmware/upload", data=T.form_for(T.build("1.2.0")), headers=T.auth())
            app_url = (await response.json())["ota_url"]
            app_file = site / "data" / "studio" / "firmware" / "1.2.0" / "app.bin"
            before = app_file.read_bytes()
            for method in ("PUT", "POST", "DELETE", "PATCH"):
                for path in (app_url, "/files/voices/wall_e_3.mp3", "/index.html"):
                    response = await client.request(method, path, data=b"pisado", headers=T.auth())
                    assert response.status in (404, 405), (method, path)
            assert app_file.read_bytes() == before
            assert (site / "static" / "index.html").read_text(encoding="utf-8") == "<h1>Clawdin Studio</h1>"

    run(go())
