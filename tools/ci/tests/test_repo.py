"""Lo que se subiría a git: nada de más de 5 MB, nada de secretos, ni venv, ni
builds, ni third_party, ni binarios generados.

"Lo que se subiría" son los archivos que git ya sigue más los nuevos que no están
ignorados (``git ls-files --cached --others --exclude-standard``): lo que entraría
con un ``git add -A``.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from conftest import REPO

MAX_BYTES = 5 * 1024 * 1024

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(
    GIT is None or not (REPO / ".git").exists(), reason="hace falta git y un checkout del repo"
)

# Claves con la forma de las de verdad (los tests usan claves de mentira más cortas).
SECRET_PATTERNS = {
    "clave de Anthropic": re.compile(r"sk-ant-[a-z0-9]+-[A-Za-z0-9_-]{80,}"),
    "clave de OpenAI": re.compile(r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_-]{40,}"),
    "clave de Groq": re.compile(r"\bgsk_[A-Za-z0-9]{40,}"),
    "token de GitHub": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})"),
    "clave de AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "clave privada": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
}
# Variables que guardan secretos: en los .env.example tienen que quedar vacías.
SECRET_VARS = re.compile(r"^\s*([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*)\s*=\s*(\S.*)$")


def git(*args: str) -> str:
    return subprocess.run([GIT, "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def committable() -> list[str]:
    out = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({path for path in out.split("\0") if path and (REPO / path).is_file()})


def is_ignored(path: str) -> bool:
    proc = subprocess.run([GIT, "-C", str(REPO), "check-ignore", "-q", "--no-index", path])
    assert proc.returncode in (0, 1), proc
    return proc.returncode == 0


def test_no_file_over_5_mb_would_be_committed():
    files = committable()
    assert files, "git no lista ningún archivo"
    big = {path: (REPO / path).stat().st_size for path in files if (REPO / path).stat().st_size > MAX_BYTES}
    assert not big, f"archivos de más de 5 MB: {big}"


@pytest.mark.parametrize("path", [
    ".env", "deploy/.env", "server/.env", ".env.local", "deploy/.env.produccion",
    ".venv/bin/python", "venv/lib/x.py", "studio/node_modules/esptool-js/bundle.js",
    "third_party/xiaozhi-esp32/main/ota.cc", "build/test-logs/server.log", "dist/manifest.json",
    "debug/xiaozhi.elf", "server/clawdin/__pycache__/x.cpython-312.pyc",
    "clawdin-amoled-1.75_0.2.0.bin", "firmware/clawdin/merged-binary.bin", "xiaozhi.elf",
    "clawdin-firmware-clawdin-amoled-1.75-0.2.0.zip", "sdkconfig", "managed_components/x/idf_component.yml",
    "data/.config.yaml", "server/data/studio/settings.json", "deploy/certificado.pem", "deploy/clave.key",
])
def test_secrets_and_generated_files_are_ignored(path):
    assert is_ignored(path), f"{path} se subiría a git"


@pytest.mark.parametrize("path", [
    "deploy/.env.example", "server/clawdin/studio_api/.env.example", "tools/ci/upstream.env",
    "deploy/Caddyfile", "studio/index.html", "design/voz/muestras_preset/0_wall_e_3.mp3",
])
def test_what_belongs_in_the_repo_is_not_ignored(path):
    assert not is_ignored(path), f"{path} quedó ignorado y no se subiría"


def test_nothing_generated_would_be_committed():
    bad = [path for path in committable()
           if re.search(r"(^|/)(\.venv|venv|node_modules|third_party|build|dist|__pycache__)/", path)
           or re.search(r"\.(bin|elf|pyc|o|exe|zip|pem|key)$", path)
           or re.search(r"(^|/)\.env(\.(?!example$)[^/]+)?$", path)]
    assert not bad, f"se subirían: {bad}"


def test_no_secrets_in_committable_files():
    found = []
    for path in committable():
        full = REPO / path
        if full.stat().st_size > MAX_BYTES:
            continue
        raw = full.read_bytes()
        if b"\0" in raw[:4096]:
            continue  # binario (mp3, imágenes)
        text = raw.decode("utf-8", "replace")
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                found.append(f"{path}: {label}")
    assert not found, found


def test_env_examples_have_no_values_for_secrets():
    examples = [path for path in committable() if path.endswith(".env.example")]
    assert "deploy/.env.example" in examples
    for path in examples:
        for line in (REPO / path).read_text(encoding="utf-8").splitlines():
            match = SECRET_VARS.match(line)
            if match and not line.lstrip().startswith("#"):
                pytest.fail(f"{path}: {match.group(1)} tiene un valor; en el ejemplo va vacío")
