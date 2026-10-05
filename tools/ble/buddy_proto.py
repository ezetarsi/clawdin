"""El protocolo "Hardware Buddy" de Claude Desktop, del lado de la PC, sin radio.

Lo usa buddy_sim.py (que hace de Claude Desktop por BLE con bleak) y lo prueban
los tests de tools/ble/tests sin Bluetooth. Fuente de verdad: REFERENCE.md del
repo anthropics/claude-desktop-buddy (resumido en docs/ble.md).

Todo es JSON en UTF-8, un objeto por línea terminada en "\\n". La PC escribe en
la característica RX del servicio Nordic UART y el aparato contesta con
notificaciones en TX, partidas al MTU: hay que juntar los pedazos hasta el "\\n".
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

# Nordic UART Service (los mismos de firmware/clawdin/ble/buddy_ble.cc; un test
# lo verifica).
NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # PC -> aparato (write)
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # aparato -> PC (notify)

DEVICE_NAME = "Claude Clawdin"
NAME_PREFIX = "Claude"  # Claude Desktop lista los aparatos que empiezan así

# Claude Desktop descarta los eventos "turn" de más de 4 KB (en bytes de UTF-8).
MAX_TURN_EVENT_BYTES = 4096
DEFAULT_MTU = 23
KEEPALIVE_S = 10.0  # la PC manda una foto al menos cada 10 s
DEAD_AFTER_S = 30.0  # sin foto en 30 s, el aparato da la conexión por muerta


# Lo que el cartel de Clawdin muestra entero: "<herramienta>: <texto>" en una
# línea. Es la regla de PromptFitsBanner (firmware/clawdin/director/
# prompt_banner.h), la misma que la del relay: lo que no entra entero, el
# aparato no lo aprueba (el giro contesta needs_pc). Los tests comparan el
# número, los caracteres y los casos con firmware/clawdin/tests/
# banner_vectors.json.
BANNER_MAX_CHARS = 35

# Lo que la fuente dibuja fuera de ASCII con un glifo propio (banner_fold.h):
# lo demás sale '?', se junta con los espacios o no se dibuja.
BANNER_SHOWN_BEYOND_ASCII = frozenset(
    cp
    for lo, hi in ((0xAA, 0xAB), (0xB0, 0xB0), (0xB4, 0xB4), (0xB7, 0xB7), (0xBA, 0xBB),
                   (0xC0, 0xC5), (0xC7, 0xCF), (0xD1, 0xD6), (0xD8, 0xDD), (0xE0, 0xE5),
                   (0xE7, 0xEF), (0xF1, 0xF6), (0xF8, 0xFD), (0xFF, 0xFF), (0x2013, 0x2014),
                   (0x2018, 0x2019), (0x201C, 0x201D), (0x2022, 0x2022), (0x3001, 0x3002),
                   (0xFF01, 0xFF1E), (0xFF20, 0xFF5E))
    for cp in range(lo, hi + 1)
)


def fits_banner(tool: str, hint: str) -> bool:
    """Si el aparato puede aprobar este permiso por largo y caracteres (sin mirar si es destructivo).

    Herramienta y texto con algo visible, sin caracteres de control ni lo que
    la fuente no dibuja tal cual, y "<herramienta>: <texto>" en
    BANNER_MAX_CHARS caracteres como mucho.
    """
    if not tool or not hint:
        return False
    for part in (tool, hint):
        if not part.strip(" "):
            return False
        for ch in part:
            cp = ord(ch)
            if cp < 0x20 or cp == 0x7F or (cp >= 0x80 and cp not in BANNER_SHOWN_BEYOND_ASCII):
                return False
    return len(tool) + 2 + len(hint) <= BANNER_MAX_CHARS


def encode(obj: dict[str, Any]) -> bytes:
    """Un mensaje como lo manda Claude Desktop: JSON compacto y '\\n'."""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    # json.dumps escapa los saltos de línea de los strings: la línea es una sola.
    assert "\n" not in text
    return (text + "\n").encode("utf-8")


def chunks(data: bytes, mtu: int = DEFAULT_MTU) -> list[bytes]:
    """Parte una línea en escrituras de MTU - 3 bytes (lo que entra en un ATT write)."""
    size = max(20, int(mtu) - 3)
    return [data[i:i + size] for i in range(0, len(data), size)] or [b""]


# ---------------------------------------------------------------------------
# Lo que manda la PC


def prompt(prompt_id: str, tool: str, hint: str) -> dict[str, str]:
    return {"id": prompt_id, "tool": tool, "hint": hint}


def snapshot(total: int = 1, running: int = 0, waiting: int = 0, *, msg: str = "",
             entries: Iterable[str] = (), tokens: int = 0, tokens_today: int = 0,
             prompt_obj: dict[str, str] | None = None) -> dict[str, Any]:
    """La foto del estado (heartbeat). `prompt` sólo va si hay un permiso pendiente."""
    out: dict[str, Any] = {
        "total": int(total),
        "running": int(running),
        "waiting": int(waiting),
        "msg": msg,
        "entries": list(entries),
        "tokens": int(tokens),
        "tokens_today": int(tokens_today),
    }
    if prompt_obj is not None:
        out["prompt"] = dict(prompt_obj)
    return out


def turn_event(role: str, content: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Un evento de turno; None si pasa los 4 KB (la PC lo descartaría)."""
    event = {"evt": "turn", "role": role, "content": content}
    if len(encode(event)) - 1 > MAX_TURN_EVENT_BYTES:
        return None
    return event


def time_sync(epoch: int | None = None, tz_offset_s: int | None = None) -> dict[str, Any]:
    """{"time": [epoch, offset]} con la hora y el huso de esta PC."""
    if epoch is None:
        epoch = int(time.time())
    if tz_offset_s is None:
        local = time.localtime(epoch)
        tz_offset_s = int(local.tm_gmtoff or 0)
    return {"time": [int(epoch), int(tz_offset_s)]}


def command(cmd: str, /, **fields: Any) -> dict[str, Any]:
    return {"cmd": cmd, **fields}


# ---------------------------------------------------------------------------
# Lo que contesta el aparato


class LineReader:
    """Junta los pedazos de las notificaciones hasta el '\\n' (como la PC)."""

    def __init__(self, max_line: int = 16 * 1024):
        self.max_line = max_line
        self._buf = bytearray()
        self._discarding = False
        self.dropped = 0

    def feed(self, data: bytes) -> list[str]:
        lines: list[str] = []
        for byte in data:
            if byte in (0x0A, 0x0D):
                if self._discarding:
                    self._discarding = False
                elif self._buf:
                    lines.append(self._buf.decode("utf-8", errors="replace"))
                self._buf.clear()
                continue
            if self._discarding:
                continue
            if len(self._buf) >= self.max_line:
                self._buf.clear()
                self._discarding = True
                self.dropped += 1
                continue
            self._buf.append(byte)
        return lines


@dataclass
class Reply:
    kind: str  # "ack", "permission", "invalid" u "other"
    raw: str
    obj: dict[str, Any] = field(default_factory=dict)

    @property
    def cmd(self) -> str | None:
        return self.obj.get("ack") if self.kind == "ack" else self.obj.get("cmd")

    @property
    def ok(self) -> bool | None:
        return self.obj.get("ok")

    @property
    def error(self) -> str | None:
        return self.obj.get("error")

    @property
    def decision(self) -> str | None:
        return self.obj.get("decision") if self.kind == "permission" else None

    @property
    def prompt_id(self) -> str | None:
        return self.obj.get("id") if self.kind == "permission" else None


def parse_reply(line: str) -> Reply:
    try:
        obj = json.loads(line)
    except ValueError:
        return Reply("invalid", line)
    if not isinstance(obj, dict):
        return Reply("invalid", line)
    if isinstance(obj.get("ack"), str):
        return Reply("ack", line, obj)
    if obj.get("cmd") == "permission":
        return Reply("permission", line, obj)
    return Reply("other", line, obj)


def check_ack(reply: Reply, cmd: str) -> list[str]:
    """Lo que no cumple en un ack: mismo cmd, ok booleano, n entero, error string."""
    problems = []
    if reply.kind != "ack":
        return [f"no es un ack: {reply.raw!r}"]
    if reply.cmd != cmd:
        problems.append(f"ack de {reply.cmd!r}, esperaba {cmd!r}")
    if not isinstance(reply.ok, bool):
        problems.append("ok no es booleano")
    if "n" in reply.obj and not isinstance(reply.obj["n"], int):
        problems.append("n no es entero")
    if "error" in reply.obj and not isinstance(reply.obj["error"], str):
        problems.append("error no es string")
    return problems


def check_status(reply: Reply) -> list[str]:
    """Que el status tenga la forma de REFERENCE.md (los campos que falten se pueden omitir)."""
    problems = check_ack(reply, "status")
    if problems:
        return problems
    if reply.ok is not True:
        return ["status con ok distinto de true"]
    data = reply.obj.get("data")
    if not isinstance(data, dict):
        return ["status sin data"]
    if "name" in data and not isinstance(data["name"], str):
        problems.append("data.name no es string")
    if "sec" in data and not isinstance(data["sec"], bool):
        problems.append("data.sec no es booleano")
    bat = data.get("bat")
    if bat is not None:
        if not isinstance(bat, dict):
            problems.append("data.bat no es un objeto")
        else:
            pct = bat.get("pct")
            if pct is not None and not (isinstance(pct, int) and 0 <= pct <= 100):
                problems.append("data.bat.pct fuera de 0..100")
            for key in ("mV", "mA"):
                if key in bat and not isinstance(bat[key], int):
                    problems.append(f"data.bat.{key} no es entero")
            if "usb" in bat and not isinstance(bat["usb"], bool):
                problems.append("data.bat.usb no es booleano")
    for group, keys in (("sys", ("up", "heap")), ("stats", ("appr", "deny", "vel", "nap", "lvl"))):
        value = data.get(group)
        if value is None:
            continue
        if not isinstance(value, dict):
            problems.append(f"data.{group} no es un objeto")
            continue
        for key in keys:
            if key in value and not (isinstance(value[key], int) and value[key] >= 0):
                problems.append(f"data.{group}.{key} no es un entero >= 0")
    return problems


def describe_status(reply: Reply) -> str:
    data = reply.obj.get("data") or {}
    bat = data.get("bat") or {}
    sys_ = data.get("sys") or {}
    stats = data.get("stats") or {}
    parts = [f"nombre {data.get('name', '?')!r}"]
    if data.get("owner"):
        parts.append(f"de {data['owner']}")
    parts.append("cifrado" if data.get("sec") else "SIN CIFRAR")
    if bat:
        parts.append(f"batería {bat.get('pct', '?')}%" + (" (USB)" if bat.get("usb") else ""))
    if sys_:
        parts.append(f"encendido hace {sys_.get('up', '?')} s, heap libre {sys_.get('heap', '?')} B")
    if stats:
        parts.append(f"aprobados {stats.get('appr', 0)}, rechazados {stats.get('deny', 0)}, nivel {stats.get('lvl', '?')}")
    return ", ".join(parts)


def find_decision(replies: Iterable[Reply], prompt_id: str) -> str | None:
    """'once' o 'deny' si el aparato contestó ese permiso, None si no."""
    for reply in replies:
        if reply.kind == "permission" and reply.prompt_id == prompt_id:
            return reply.decision
    return None


def describe_decision(decision: str | None, destructive: bool) -> str:
    """`destructive`: se decide en la compu (destructivo, o no entra entero en el cartel)."""
    if decision == "once":
        if destructive:
            return "APROBÓ un comando que se decide en la compu: esto es un bug, no tendría que pasar"
        return "aprobado en el aparato (giro por el anillo)"
    if decision == "deny":
        return "rechazado en el aparato (deslizar hacia abajo o BOOT 1 s)"
    if destructive:
        return ("sin respuesta: está bien, un comando destructivo o que no entra entero en el cartel "
                "se decide en la compu")
    return "sin respuesta (nadie giró ni rechazó, o el aparato lo mandó a la compu)"


@dataclass
class Step:
    """Un paso del escenario del simulador: esperar `delay_s` y mandar `message`."""

    delay_s: float
    message: dict[str, Any]
    note: str = ""


def scenario(prompt_id: str, tool: str, hint: str, *, owner: str = "Ezequiel",
             with_time: bool = True) -> list[Step]:
    """Lo que hace Claude Desktop al conectarse y cuando aparece un permiso."""
    steps = [Step(0.0, command("owner", name=owner), "dueño")]
    if with_time:
        steps.append(Step(0.0, time_sync(), "hora (el aparato la usa sólo si no la tiene)"))
    steps += [
        Step(0.0, command("status"), "status"),
        Step(0.5, snapshot(2, 1, 0, msg="trabajando", entries=["10:42 npm test"], tokens=12000,
                           tokens_today=3400), "foto: una sesión trabajando"),
        Step(2.0, snapshot(2, 1, 1, msg=f"approve: {tool}", entries=[f"10:43 {hint}"], tokens=12500,
                           tokens_today=3900, prompt_obj=prompt(prompt_id, tool, hint)),
             "foto con un permiso pendiente"),
    ]
    return steps


def after_decision_steps() -> list[Step]:
    return [
        Step(0.5, snapshot(2, 1, 0, msg="trabajando", tokens=13000, tokens_today=4400), "foto sin permiso"),
        Step(0.5, turn_event("assistant", [{"type": "text", "text": "Listo, pasaron los tests."}]) or {},
             "fin de turno (tarea_lista)"),
        Step(0.5, command("char_begin", name="bufo", total=1024), "folder push (tiene que dar ok:false)"),
        Step(0.5, command("status"), "status otra vez"),
    ]


def burst_turns(count: int, size: int = MAX_TURN_EVENT_BYTES - 96) -> list[dict[str, Any]]:
    """`count` eventos turn de casi 4 KB cada uno, para mandarlos seguidos y ver
    si la cola de bytes del aparato aguanta (con tool_use: no son fin de turno)."""
    events = []
    for i in range(count):
        base = turn_event("assistant", [{"type": "text", "text": ""},
                                        {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}])
        filler = max(0, size - (len(encode(base)) - 1))
        event = turn_event("assistant", [{"type": "text", "text": f"{i:04d} " + "x" * max(0, filler - 5)},
                                         {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}])
        assert event is not None
        events.append(event)
    return events
