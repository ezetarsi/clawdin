"""Seguridad de la API: token, intentos fallidos, IP del cliente, rutas y origen.

Todo es independiente de aiohttp (salvo los tipos), así se prueba suelto.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import time
from collections import OrderedDict, deque
from pathlib import Path, PurePosixPath
from typing import Callable, Collection, Deque, Iterable, Optional, Sequence
from urllib.parse import urlsplit

__all__ = [
    "FailureLimiter",
    "bearer_token",
    "client_key",
    "origin_allowed",
    "safe_resolve",
    "token_matches",
]


# --------------------------------------------------------------------------- token
def bearer_token(header: Optional[str]) -> Optional[str]:
    """El token de ``Authorization: Bearer <token>``; None si no hay encabezado.

    Un encabezado con otro esquema (``Basic ...``) devuelve ``""``: es un
    intento de autenticarse y cuenta como fallido.
    """
    if header is None:
        return None
    scheme, _, value = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


def token_matches(provided: str, expected: str) -> bool:
    """Compara en tiempo constante (también en el largo: se comparan los SHA-256)."""
    a = hashlib.sha256(provided.encode("utf-8", "surrogatepass")).digest()
    b = hashlib.sha256(expected.encode("utf-8", "surrogatepass")).digest()
    return hmac.compare_digest(a, b)


# --------------------------------------------------------------------------- intentos fallidos
class FailureLimiter:
    """Ventana deslizante de intentos fallidos por cliente.

    Con ``max_failures`` fallos dentro de ``window`` segundos, el cliente queda
    bloqueado (429) hasta que el más viejo salga de la ventana. Durante el
    bloqueo no se compara el token: si no, se podría seguir probando.
    """

    def __init__(self, max_failures: int = 10, window: float = 600.0,
                 clock: Callable[[], float] = time.monotonic, max_clients: int = 10_000) -> None:
        self.max_failures = max(1, int(max_failures))
        self.window = float(window)
        self.clock = clock
        self.max_clients = max(1, int(max_clients))
        self._failures: "OrderedDict[str, Deque[float]]" = OrderedDict()

    def _prune(self, key: str, now: float) -> Optional[Deque[float]]:
        times = self._failures.get(key)
        if times is None:
            return None
        while times and now - times[0] >= self.window:
            times.popleft()
        if not times:
            del self._failures[key]
            return None
        return times

    def retry_after(self, key: str) -> float:
        """Segundos que faltan para que el cliente pueda volver a intentar (0 = puede)."""
        now = self.clock()
        times = self._prune(key, now)
        if times is None or len(times) < self.max_failures:
            return 0.0
        return max(0.0, self.window - (now - times[0]))

    def record_failure(self, key: str) -> None:
        now = self.clock()
        times = self._prune(key, now)
        if times is None:
            times = deque()
            self._failures[key] = times
            while len(self._failures) > self.max_clients:
                self._failures.popitem(last=False)
        self._failures.move_to_end(key)
        times.append(now)
        while len(times) > self.max_failures:
            times.popleft()

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


# --------------------------------------------------------------------------- IP del cliente
def _ip(text: str):
    try:
        address = ipaddress.ip_address(text.strip().strip("[]"))
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def client_key(remote: Optional[str], forwarded_for: Iterable[str], trusted: Sequence) -> str:
    """La IP del cliente para contar intentos fallidos.

    Sólo se cree en ``X-Forwarded-For`` si la conexión viene de un proxy de
    confianza (Caddy); en ese caso vale el último salto que no es un proxy de
    confianza. Así nadie de afuera puede inventarse otra IP para esquivar el
    límite. Un salto que no es una IP corta la búsqueda y cuenta la conexión:
    un texto inventado no puede ser una clave nueva en cada pedido.
    """
    peer = _ip(remote or "")
    if peer is None:
        return (remote or "desconocido")[:64]
    if not any(peer in network for network in trusted):
        return str(peer)
    hops = [hop.strip() for header in forwarded_for for hop in header.split(",") if hop.strip()]
    for hop in reversed(hops):
        address = _ip(hop)
        if address is None:
            return str(peer)
        if not any(address in network for network in trusted):
            return str(address)
    return str(peer)


# --------------------------------------------------------------------------- origen (CORS)
def origin_allowed(origin: Optional[str], host: Optional[str], allowed: Collection[str]) -> bool:
    """True si ``origin`` es el del Studio: uno de la lista o el mismo host del pedido."""
    if not origin or origin == "null":
        return False
    normalized = origin.strip().rstrip("/")
    parts = urlsplit(normalized)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    if f"{parts.scheme}://{parts.netloc.lower()}" in allowed:
        return True
    return bool(host) and parts.netloc.lower() == host.strip().lower()


# --------------------------------------------------------------------------- rutas
_FORBIDDEN_CHARS = frozenset('\\:*?"<>|')


def safe_resolve(root: Path, relative: str, allowed_suffixes: Collection[str]) -> Optional[Path]:
    """El archivo ``root/relative`` si es seguro servirlo; None si no.

    Reglas: ruta relativa con "/" como separador, sin segmentos vacíos, "." ni
    "..", sin archivos ni carpetas ocultos (que empiezan con "."), sin barras
    invertidas, ":" (unidades y flujos de Windows), comodines ni caracteres de
    control; extensión de la lista; y, ya resuelta (con enlaces simbólicos),
    tiene que quedar adentro de ``root`` y ser un archivo común. Nunca se listan
    carpetas.
    """
    if not relative or len(relative) > 512:
        return None
    if any(ch in _FORBIDDEN_CHARS or ord(ch) < 32 or ord(ch) == 127 for ch in relative):
        return None
    parts = relative.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") or part != part.strip() for part in parts):
        return None
    suffix = PurePosixPath(parts[-1]).suffix.lower()
    if suffix not in allowed_suffixes or parts[-1].endswith("."):
        return None
    try:
        root_real = Path(root).resolve(strict=True)
        real = root_real.joinpath(*parts).resolve(strict=True)
        real.relative_to(root_real)
    except (OSError, RuntimeError, ValueError):
        return None
    if not real.is_file():
        return None
    return real
