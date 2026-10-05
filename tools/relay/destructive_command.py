"""Port a Python de firmware/clawdin/director/destructive_command.cc.

Detecta comandos "obviamente destructivos" (rm -rf, git push --force, git reset
--hard, Remove-Item -Recurse y sus alias, rd /s, del /f, format, mkfs, dd,
la fork bomb, redirecciones a discos crudos...). El hook del relay lo usa para
no mandarle nunca al aparato un permiso que el aparato no puede aprobar: esos
se deciden en la compu.

Es una copia línea por línea del C++ (mismas funciones, mismo orden) para que
los dos digan lo mismo. Los casos de prueba viven en
firmware/clawdin/tests/destructive_vectors.json y los corren los tests de C++
(fw-host) y los de Python (relay): si cambiás uno de los dos archivos, cambiá el
otro y agregá el caso a los vectores.

Diferencias a propósito con el C++, todas para el lado conservador:
  - el C++ trabaja sobre bytes UTF-8 y esto sobre caracteres; todas las clases
    (espacios, comillas, separadores, letras) son ASCII, así que da lo mismo;
  - el C++ corta en el primer NUL (es un char*); acá se revisa el texto entero
    y también cada pedazo entre NULs.

Sólo biblioteca estándar.
"""

from __future__ import annotations

_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# Lo que PowerShell lee como ASCII y no lo es (FoldPowerShellPunctuation en el
# C++): las rayas que toma por '-' ("rm C:\p <U+2013>r" es Remove-Item -Recurse),
# sus comillas tipográficas y los espacios en los que corta.
_POWERSHELL_FOLD = str.maketrans({
    **{c: "-" for c in "\u2013\u2014\u2015"},
    **{c: "'" for c in "\u2018\u2019\u201a\u201b"},
    **{c: '"' for c in "\u201c\u201d\u201e"},
    **{c: " " for c in "\u00a0\u0085\u1680\u2028\u2029\u202f\u205f\u3000"},
    **{chr(c): " " for c in range(0x2000, 0x200B)},
})

_SPACE = " \t\n\r\v\f"
_QUOTES = "\"'"
_SEPARATORS = ";&|\n\r(){}`"

# Patrones que se ven mejor sin espacios ni comillas (fallan cerrado).
_COMPACT_PATTERNS = (
    ":(){", ">/dev/sd", ">/dev/nvme", ">/dev/hd", ">/dev/disk", ">/dev/mmcblk",
    "of=/dev/sd", "of=/dev/nvme", "of=/dev/hd", "of=/dev/disk", "of=/dev/mmcblk",
    "rm-rf", "rm-fr", "rm-r-f", "rm-f-r", "rm--recursive",
    "push--force", "push--mirror", "reset--hard", "format-volume", "clear-disk",
)

# Parámetros de Remove-Item que el chequeo de "-rf" leería mal (-Force tiene una r).
_POWERSHELL_PARAMS = (
    "-force", "-path", "-literalpath", "-include", "-exclude", "-filter", "-confirm",
    "-whatif", "-verbose", "-credential", "-stream", "-erroraction",
)


def _is_command_word(token: str, name: str) -> bool:
    # "rm", "/bin/rm", "rm.exe", "Microsoft.PowerShell.Management\Remove-Item"...
    return (token == name or token.endswith("/" + name) or token.endswith("\\" + name)
            or token == name + ".exe")


def _strip_quotes(token: str) -> str:
    b, e = 0, len(token)
    while b < e and token[b] in _QUOTES:
        b += 1
    while e > b and token[e - 1] in _QUOTES:
        e -= 1
    return token[b:e]


def _join_continuations(lower: str) -> str:
    """"rm \\<salto> -rf", "Remove-Item `<salto> -Recurse", "rd ^<salto> /s": una línea."""
    out = []
    i, n = 0, len(lower)
    while i < n:
        c = lower[i]
        if c in "\\`^":
            j = i + 1
            while j < n and lower[j] in " \t":  # "\ <salto>"
                j += 1
            if j < n and lower[j] == "\r":
                j += 1
            if j < n and lower[j] == "\n":
                out.append(" ")
                i = j + 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def _split_segments(lower: str) -> list[list[str]]:
    segments: list[list[str]] = [[]]
    current: list[str] = []

    def flush_token() -> None:
        if current:
            token = _strip_quotes("".join(current))
            if token:
                segments[-1].append(token)
            current.clear()

    for c in lower:
        if c in _SEPARATORS:
            flush_token()
            if segments[-1]:
                segments.append([])
        elif c in _SPACE:
            flush_token()
        else:
            current.append(c)
    flush_token()
    return segments


def _is_short_flag_cluster(t: str) -> bool:
    return len(t) >= 2 and t[0] == "-" and t[1] != "-"


def _is_switch_cluster(t: str) -> bool:
    """"/s", "/f/q" o "/q/s" de Windows (nunca una ruta como "/src")."""
    if len(t) < 2 or len(t) % 2 != 0:
        return False
    for i in range(0, len(t), 2):
        if t[i] != "/" or not ("a" <= t[i + 1] <= "z"):
            return False
    return True


def _switch_cluster_has(t: str, letter: str) -> bool:
    if not _is_switch_cluster(t):
        return False
    return any(t[i] == letter for i in range(1, len(t), 2))


def _param_name(t: str) -> str:
    colon = t.find(":")
    return t if colon < 0 else t[:colon]


def _is_powershell_recurse(t: str) -> bool:
    """-Recurse de PowerShell con cualquier abreviatura ("-rec", "-r", "-Recurse:$true")."""
    if len(t) < 2 or t[0] != "-" or t[1] != "r":
        return False
    name = _param_name(t)
    return "-recurse".startswith(name) or name == "-r"


def _is_powershell_parameter(t: str) -> bool:
    if len(t) < 3 or t[0] != "-" or t[1] == "-":
        return False
    name = _param_name(t)
    return any(len(name) <= len(p) and p.startswith(name) for p in _POWERSHELL_PARAMS)


def _rm_is_destructive(seg: list[str], cmd_index: int) -> bool:
    for t in seg[cmd_index + 1:]:
        if t == "--":
            break
        if t.startswith("--"):
            if t.startswith("--recursive"):
                return True
            continue
        if _is_powershell_recurse(t):
            return True
        if _is_powershell_parameter(t):
            continue
        if _is_short_flag_cluster(t) and "r" in t:  # -rf, -fr, -R
            return True
    return False


def _has_recurse_option(seg: list[str], cmd_index: int) -> bool:
    return any(_is_powershell_recurse(t) for t in seg[cmd_index + 1:])


def _git_is_destructive(seg: list[str], git_index: int) -> bool:
    # El subcomando: el primer token después de "git" que no es una opción
    # (ni el valor de -C / -c).
    i = git_index + 1
    while i < len(seg):
        t = seg[i]
        if t in ("-c", "--git-dir", "--work-tree"):  # en minúsculas: incluye -C
            i += 2
            continue
        if t and t[0] == "-":
            i += 1
            continue
        break
    if i >= len(seg):
        return False
    sub = seg[i]
    if sub == "push":
        for t in seg[i + 1:]:
            if t.startswith("--force") or t in ("--mirror", "--delete"):
                return True
            if _is_short_flag_cluster(t) and ("f" in t or "d" in t):
                return True
            # "+main" fuerza esa rama; ":main" la borra en el remoto.
            if t and (t[0] == "+" or (t[0] == ":" and len(t) > 1)):
                return True
    elif sub == "reset":
        return "--hard" in seg[i + 1:]
    return False


def _is_drive_spec(a: str) -> bool:
    return (len(a) >= 2 and a[1] == ":" and "a" <= a[0] <= "z"
            and (len(a) == 2 or a[2] in "\\/"))


def _segment_is_destructive(seg: list[str]) -> bool:
    for i, t in enumerate(seg):
        if _is_command_word(t, "rm") and _rm_is_destructive(seg, i):
            return True
        if _is_command_word(t, "git") and _git_is_destructive(seg, i):
            return True
        if _is_command_word(t, "remove-item") or _is_command_word(t, "ri"):
            if _has_recurse_option(seg, i):
                return True
        if _is_command_word(t, "rd") or _is_command_word(t, "rmdir"):
            if any(_switch_cluster_has(a, "s") for a in seg[i + 1:]):  # cmd: rd /s
                return True
            if _has_recurse_option(seg, i):  # alias de PowerShell: rd -r
                return True
        if _is_command_word(t, "del") or _is_command_word(t, "erase"):
            if any(_switch_cluster_has(a, "f") or _switch_cluster_has(a, "s") for a in seg[i + 1:]):
                return True
            if _has_recurse_option(seg, i):
                return True
        if _is_command_word(t, "format") or t == "format.com":
            for a in seg[i + 1:]:
                if (_is_drive_spec(a) or a.startswith("/fs:") or a.startswith("/v:")
                        or a.startswith("/a:") or a in ("/q", "/x", "/y", "/u")
                        or (_is_switch_cluster(a) and (_switch_cluster_has(a, "q")
                                                       or _switch_cluster_has(a, "x")))):
                    return True
        if (t.startswith("format-volume") or _is_command_word(t, "format-volume")
                or _is_command_word(t, "clear-disk")):
            return True
        if t.startswith("mkfs") or "/mkfs" in t:
            return True
        if _is_command_word(t, "dd"):
            if any(a.startswith("if=") or a.startswith("of=/dev/") for a in seg[i + 1:]):
                return True
    return False


def _is_destructive_one(text: str) -> bool:
    if not text:
        return False
    lower = _join_continuations(text.translate(_POWERSHELL_FOLD).translate(_LOWER))
    # Sin espacios ni comillas: lo que se esconde detrás de comillas o variables
    # (X="rm -rf /"; $X).
    compact = "".join(c for c in lower if c not in _SPACE and c not in _QUOTES)
    if any(pattern in compact for pattern in _COMPACT_PATTERNS):
        return True
    if "remove-item" in compact and "-recurse" in compact:
        return True
    if "dd if=" in lower:
        return True
    return any(_segment_is_destructive(seg) for seg in _split_segments(lower))


def is_destructive_command(text: str | None) -> bool:
    """True si `text` tiene un comando que no se puede aprobar desde el aparato."""
    if not text:
        return False
    if _is_destructive_one(text):
        return True
    return "\0" in text and any(_is_destructive_one(part) for part in text.split("\0"))


def prompt_needs_pc(tool: str, hint: str) -> bool:
    """Como PromptNeedsPc del director: la herramienta, el texto o los dos juntos."""
    return (is_destructive_command(hint) or is_destructive_command(tool)
            or is_destructive_command(f"{tool} {hint}"))
