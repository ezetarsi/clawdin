"""Ayuda para cargar código real de xiaozhi-server en los tests, sin sus dependencias pesadas.

El venv de Clawdin no tiene loguru, opuslib_next, pydub, requests, httpx ni
torch. Acá se reemplazan sólo los módulos de "plomería" que los necesitan
(logger, envío de audio, reportes, Opus, util, manage_api_client, httpx y
un jinja2 mínimo) y todo lo demás (clases base, cargadores,
``initialize_modules``, ``load_config``, ``PromptManager``) es el código real
de ``third_party``.

``xiaozhi_modules()`` deja ``sys.modules`` y ``sys.path`` como estaban al salir,
así no contamina a los otros tests del mismo proceso.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVER_DIR.parent
XIAOZHI_DIR = Path(
    os.environ.get(
        "XIAOZHI_SERVER_DIR",
        REPO_ROOT / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server",
    )
)


# Paquetes de xiaozhi-server (se cargan desde la carpeta del server de cada test).
SERVER_PACKAGES = ("core", "config", "plugins_func")
# Módulos de Clawdin que heredan de clases del server al importarse.
SERVER_BOUND_MODULES = (
    "clawdin.llm.provider",
    "clawdin.tts.provider",
    "clawdin.asr.provider",
    "clawdin.memory.provider",
    "clawdin.intents.xiaozhi_hook",
)


def have_xiaozhi() -> bool:
    return (XIAOZHI_DIR / "core" / "providers" / "asr" / "base.py").is_file()


class Log:
    """Logger mudo con la interfaz de loguru que usa el server."""

    def __init__(self, sink=None):
        self.sink = sink if sink is not None else []

    def bind(self, **_):
        return self

    def _record(self, level):
        def write(message, *args, **kwargs):
            self.sink.append((level, str(message)))

        return write

    def __getattr__(self, name):
        if name in ("debug", "info", "warning", "error", "critical", "exception"):
            return self._record(name)
        raise AttributeError(name)


def _module(name: str, **attrs) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


def stub_modules(log_sink=None, calls=None) -> dict[str, types.ModuleType]:
    calls = calls if calls is not None else {}
    log = Log(log_sink)

    async def _async_noop(*args, **kwargs):
        return None

    def remove_punctuation_and_length(text):
        cleaned = re.sub(r"[^\w]", "", text or "")
        return len(cleaned), cleaned

    def get_ip_info(ip, logger=None):
        calls.setdefault("get_ip_info", []).append(ip)
        return {"city": "Guangzhou"}

    class OpusEncoderUtils:
        def __init__(self, *args, **kwargs):
            pass

    class _Template:
        """Reemplazo mínimo de jinja2.Template para plantillas con sólo {{variable}}."""

        def __init__(self, text):
            self.text = text

        def render(self, **values):
            return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(values.get(m.group(1), "")), self.text)

    class _NoLunar:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("sin cnlunar en el venv")

    def httpx_get(url, *args, **kwargs):
        calls.setdefault("httpx_get", []).append(url)
        raise RuntimeError("sin red en los tests")

    class DeviceNotFoundException(Exception):
        pass

    class DeviceBindException(Exception):
        pass

    return {
        "config.logger": _module("config.logger", setup_logging=lambda: log),
        "config.manage_api_client": _module(
            "config.manage_api_client",
            init_service=lambda *a, **k: None,
            get_server_config=_async_noop,
            get_agent_models=_async_noop,
            get_correct_words=_async_noop,
            DeviceNotFoundException=DeviceNotFoundException,
            DeviceBindException=DeviceBindException,
        ),
        "core.handle.receiveAudioHandle": _module(
            "core.handle.receiveAudioHandle", startToChat=_async_noop, handleAudioMessage=_async_noop
        ),
        "core.handle.reportHandle": _module(
            "core.handle.reportHandle",
            enqueue_asr_report=lambda *a, **k: None,
            enqueue_tts_report=lambda *a, **k: None,
        ),
        "core.handle.sendAudioHandle": _module("core.handle.sendAudioHandle", sendAudioMessage=_async_noop),
        "core.utils.opus_encoder_utils": _module("core.utils.opus_encoder_utils", OpusEncoderUtils=OpusEncoderUtils),
        "core.utils.util": _module(
            "core.utils.util",
            remove_punctuation_and_length=remove_punctuation_and_length,
            get_ip_info=get_ip_info,
            audio_bytes_to_data_stream=lambda *a, **k: None,
            audio_to_data_stream=lambda *a, **k: None,
        ),
        # El ContextDataProvider real usa httpx (no está en el venv; anthropic usa httpx2).
        "httpx": _module("httpx", get=httpx_get),
        "jinja2": _module("jinja2", Template=_Template),
        # core/utils/current_time.py importa cnlunar (calendario lunar); su error ya está contemplado.
        "cnlunar": _module("cnlunar", Lunar=_NoLunar),
    }


@contextlib.contextmanager
def xiaozhi_modules(server_dir: Path | None = None, log_sink=None, calls=None):
    """Pone ``server_dir`` (o el de third_party) primero en sys.path con los stubs."""
    saved_path = list(sys.path)
    saved_modules = dict(sys.modules)
    root = Path(server_dir or XIAOZHI_DIR)
    sys.path.insert(0, str(root))
    if str(SERVER_DIR) not in sys.path:
        sys.path.insert(1, str(SERVER_DIR))
    # Si otro test ya importó "core"/"config" desde otra carpeta, o nuestros proveedores
    # sin el server (con la base de reserva), que se vuelvan a resolver acá adentro.
    for name in list(sys.modules):
        if name.split(".")[0] in SERVER_PACKAGES or name in SERVER_BOUND_MODULES:
            del sys.modules[name]
    stubs = stub_modules(log_sink, calls)
    sys.modules.update(stubs)
    previous_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # third_party es de sólo lectura
    try:
        yield root
    finally:
        sys.dont_write_bytecode = previous_dont_write
        sys.path[:] = saved_path
        # Sólo se descarga lo que depende del server y los stubs. Las librerías de
        # terceros (pedalboard, aiohttp, anthropic...) quedan: una extensión en C que
        # se saca de sys.modules no se puede volver a importar bien en el mismo proceso.
        for name in list(sys.modules):
            if name in saved_modules:
                continue
            if name.split(".")[0] in SERVER_PACKAGES or name.startswith("clawdin.") or name in stubs:
                del sys.modules[name]
        sys.modules.update(saved_modules)


_COPIED_DIRS = ("core", "config", "plugins_func")
_WINDOWS_MAX_PATH = 259
_INSTALL_MARGIN = 40  # lo que agrega install_into_server (clawdin_claude/..., .clawdin-orig)
_SHORT_DIRS: dict[str, Path] = {}


def _longest_relative_path() -> int:
    longest = 0
    for name in _COPIED_DIRS:
        for folder, dirs, files in os.walk(XIAOZHI_DIR / name):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "assets")]
            for file in files:
                longest = max(longest, len(os.path.relpath(os.path.join(folder, file), XIAOZHI_DIR)))
    return longest


def short_dir(path: Path, room: int) -> Path:
    """``path``, o en Windows una carpeta corta si ``path`` no deja ``room`` caracteres libres.

    Con un --basetemp largo, las rutas que arman los tests (el árbol del server,
    los WAV de salida) pasan los 260 caracteres de Windows y la copia o la
    escritura fallan. La carpeta corta queda en build/xz y se borra al terminar.
    """
    path = Path(path)
    if os.name != "nt" or len(str(path.resolve())) + 1 + room <= _WINDOWS_MAX_PATH:
        return path
    key = str(path.resolve())
    short = _SHORT_DIRS.get(key)
    if short is None:  # la misma carpeta larga siempre da la misma corta
        short_root = REPO_ROOT / "build" / "xz"
        short_root.mkdir(parents=True, exist_ok=True)
        short = Path(tempfile.mkdtemp(prefix="t", dir=short_root))
        atexit.register(shutil.rmtree, short, True)
        _SHORT_DIRS[key] = short
    return short


def _short_destination(destination: Path) -> Path:
    room = len(destination.name) + 1 + _longest_relative_path() + _INSTALL_MARGIN
    return short_dir(destination.parent, room) / destination.name


def copy_server_tree(destination: Path) -> Path:
    """Copia lo necesario de xiaozhi-server para instalarle Clawdin sin tocar third_party.

    Devuelve la carpeta donde quedó (en Windows puede ser una más corta que
    ``destination``, ver _short_destination).
    """
    destination = _short_destination(Path(destination))
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("app.py", "config.yaml", "requirements.txt", "agent-base-prompt.txt"):
        shutil.copy2(XIAOZHI_DIR / name, destination / name)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "assets")
    for name in _COPIED_DIRS:
        shutil.copytree(XIAOZHI_DIR / name, destination / name, ignore=ignore)
    return destination
