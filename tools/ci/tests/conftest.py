"""Cosas compartidas por los tests de tools/ci."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CI_DIR = REPO / "tools" / "ci"
sys.path.insert(0, str(CI_DIR))

XIAOZHI_REF = REPO / "third_party" / "xiaozhi-esp32"


def read_pins() -> dict[str, str]:
    pins = {}
    for line in (CI_DIR / "upstream.env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            pins[key] = value
    return pins


def find_bash() -> str | None:
    """Un bash de verdad. En Windows, el de Git (System32\\bash.exe es el de WSL)."""
    candidates = [os.environ.get("CLAWDIN_BASH")]
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            git_root = Path(git).resolve().parents[1]  # ...\Git\cmd\git.exe o ...\Git\mingw64\bin\git.exe
            candidates += [str(git_root / "bin" / "bash.exe"), str(git_root.parent / "bin" / "bash.exe")]
        candidates.append(r"C:\Program Files\Git\bin\bash.exe")
    else:
        candidates.append(shutil.which("bash"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and "system32" not in candidate.lower():
            return candidate
    return None


BASH = find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no encontré bash (en Windows, el de Git)")


def run_bash(script: Path, *args: str, env: dict | None = None, cwd: Path = REPO) -> subprocess.CompletedProcess:
    full_env = dict(os.environ)
    full_env.update(env or {})
    # Que el script use el mismo Python que los tests (con barras / para Git Bash).
    full_env.setdefault("PYTHON", sys.executable.replace("\\", "/") if os.name == "nt" else sys.executable)
    return subprocess.run([BASH, str(script), *args], cwd=cwd, env=full_env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def xiaozhi_ref_commit() -> str | None:
    if not (XIAOZHI_REF / ".git").exists():
        return None
    proc = subprocess.run(["git", "-C", str(XIAOZHI_REF), "rev-parse", "HEAD"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    """git sin la config del usuario (firma de commits, autocrlf, etc.)."""
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for var in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{var}_NAME", "Clawdin CI")
        monkeypatch.setenv(f"GIT_{var}_EMAIL", "ci@clawdin.invalid")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return tmp_path
