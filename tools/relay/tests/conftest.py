"""Fixtures de los tests del relay: el broker falso, una clave y un Clawdin de mentira.

Todo corre en 127.0.0.1 sin TLS (el broker falso no tiene certificado); el TLS
del cliente se prueba aparte, que se niegue a hablar sin TLS con un host de afuera.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

import pytest

RELAY = Path(__file__).resolve().parents[1]
REPO = RELAY.parents[1]
if str(RELAY) not in sys.path:
    sys.path.insert(0, str(RELAY))

from clawdin_relay import Config  # noqa: E402
from fake_broker import FakeBroker  # noqa: E402
from fake_device import FakeDevice  # noqa: E402

DEVICE = "clawdin-test"


@pytest.fixture
def key() -> bytes:
    return secrets.token_bytes(32)


@pytest.fixture
def broker():
    b = FakeBroker()
    b.start()
    yield b
    b.stop()


@pytest.fixture
def cfg(broker, key) -> Config:
    return Config(host="127.0.0.1", port=broker.port, tls=False, ca_file="", username="", password="",
                  device_id=DEVICE, key=key, wait_s=3.0, away_after_s=0, presence_wait_s=1.0,
                  connect_timeout_s=5)


@pytest.fixture
def device(broker, key):
    devices = []

    def make(**kwargs) -> FakeDevice:
        dev = FakeDevice("127.0.0.1", broker.port, key, DEVICE, **kwargs).start()
        devices.append(dev)
        return dev

    yield make
    for dev in devices:
        try:
            dev.stop(clean=False)
        except Exception:
            pass


@pytest.fixture
def clawdin_home(tmp_path, monkeypatch) -> Path:
    """~/.clawdin de mentira (y HOME, para que nada toque el de verdad)."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAWDIN_HOME", str(home / ".clawdin"))
    monkeypatch.delenv("CLAWDIN_RELAY_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home / ".clawdin"


@pytest.fixture(autouse=True)
def interactive_session(monkeypatch):
    """Que el relay no se apague solo porque los tests corren adentro de Claude Code (-p, SDK)."""
    monkeypatch.delenv("CLAWDIN_RELAY", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)


def pytest_configure(config):
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
