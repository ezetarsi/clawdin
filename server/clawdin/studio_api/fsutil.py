"""Escrituras atómicas (sólo biblioteca estándar).

Todo lo que el Studio guarda (ajustes, metadatos de versiones, el binario que
se ofrece por OTA) se escribe en un archivo temporal de la misma carpeta y
después se renombra encima del definitivo con ``os.replace``. Quien lo lee
(el TTS, el OTA de xiaozhi) ve el archivo viejo o el nuevo, nunca uno a medias.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Union

PathLike = Union[str, "os.PathLike[str]"]

__all__ = ["atomic_copy", "atomic_write_bytes", "atomic_write_json", "fsync_dir", "replace_with_retry"]

# Lectura para todos: el TTS de xiaozhi-server puede correr con otro usuario.
FILE_MODE = 0o644


def fsync_dir(path: PathLike) -> None:
    """Asienta en disco el renombre de una entrada de la carpeta (sólo POSIX)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(os.fspath(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def replace_with_retry(source: PathLike, target: PathLike, attempts: int = 5) -> None:
    """``os.replace`` que reintenta en Windows si otro proceso tiene el archivo abierto."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if os.name != "nt" or attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def _temp_in(directory: Path, name: str) -> tuple[int, str]:
    # Empieza con "." y termina en ".tmp": el OTA de xiaozhi sólo mira "*.bin".
    return tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)


def atomic_write_bytes(path: PathLike, data: bytes, mode: int = FILE_MODE) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = _temp_in(target.parent, target.name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        with contextlib.suppress(OSError):
            os.chmod(temp, mode)
        replace_with_retry(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise
    fsync_dir(target.parent)


def atomic_write_json(path: PathLike, value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_copy(source: PathLike, target: PathLike, mode: int = FILE_MODE) -> None:
    """Copia ``source`` a ``target`` de forma atómica."""
    destination = Path(target)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = _temp_in(destination.parent, destination.name)
    try:
        with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
            shutil.copyfileobj(src, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        with contextlib.suppress(OSError):
            os.chmod(temp, mode)
        replace_with_retry(temp, destination)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise
    fsync_dir(destination.parent)
