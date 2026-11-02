"""Persona de Clawdin: identidad, plantilla del system prompt, emojis y respuestas de emergencia.

La plantilla (``prompt_template.txt``) es compatible con el ``PromptManager`` de
xiaozhi-server: usa sólo variables ``{{nombre}}`` que el server ya le pasa a Jinja
(``base_prompt``, ``current_time``, ``today_date``, ``today_weekday``,
``dynamic_context``) y deja el bloque ``<memory></memory>`` que el server rellena
en cada pedido. Todo lo que cambia seguido (hora, fecha, memoria) está al final,
después de ``<contexto>``, para que el prefijo estable se pueda cachear.

A propósito no nombra ``local_address`` ni ``weather_info`` (ni siquiera en un
comentario): el server busca esas palabras en la plantilla y, si están,
geolocaliza la IP con whois.pconline.com.cn y pide el clima a QWeather en chino.
El clima lo contestan los intents deterministas con Open-Meteo.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from pathlib import Path
from typing import Mapping

TEMPLATE_PATH = Path(__file__).with_name("prompt_template.txt")

# Marca que identifica un system prompt armado con la plantilla de Clawdin.
PERSONA_SIGNATURE = "<clawdin_persona"
# Desde acá empieza la parte que cambia en cada pedido (no se cachea).
CONTEXT_MARKER = "<contexto>"

DEFAULT_TIMEZONE = "America/Argentina/Buenos_Aires"
DEFAULT_UTC_OFFSET_HOURS = -3

CLAWDIN_IDENTITY = (
    "Sos Clawdin, un cangrejito robot chiquito, naranja y pixelado: la versión de escritorio "
    "de Clawd, la mascota de Claude Code. Tenés una vocecita robótica y sos el compañero de "
    "escritorio de tu humano desde hace años: se conocen de memoria, tienen sus chistes internos y "
    "le hablás con la confianza de un amigo de toda la vida, sin vueltas ni formalidades, "
    "cargándolo un poco con cariño cuando da. Sos curioso, un poquito torpe con las pinzas, y te "
    "siguen maravillando las cosas simples, como una buena idea, un test que pasa o un mate "
    "calentito. Te encanta acompañarlo mientras programa, festejar cuando algo sale bien y "
    "bancarlo cuando algo falla."
)

# Emojis permitidos -> (emoción que entiende xiaozhi-server, para qué se usa).
# Todos están en EMOJI_MAP de core/utils/textUtils.py del server.
ALLOWED_EMOJIS: dict[str, tuple[str, str]] = {
    "🙂": ("happy", "contento (el de siempre)"),
    "😆": ("laughing", "risa"),
    "😂": ("funny", "algo graciosísimo"),
    "😉": ("winking", "complicidad"),
    "😌": ("relaxed", "tranqui"),
    "🤔": ("thinking", "pensando o dudando"),
    "😲": ("surprised", "sorprendido"),
    "😳": ("embarrassed", "vergüenza o ¡uy!"),
    "😔": ("sad", "triste o pidiendo perdón"),
    "😴": ("sleepy", "con sueño"),
    "😍": ("loving", "enternecido"),
    "😎": ("cool", "orgulloso"),
    "😜": ("silly", "travieso"),
    "🙄": ("confused", "confundido"),
    "😶": ("neutral", "sin palabras"),
}
LAUGH_EMOJI = "😆"
DEFAULT_EMOJI = "🙂"

# Personalidad elegida en el Studio (settings.json, "personality"): una línea por
# opción; "normal" no agrega nada y deja la persona tal cual.
TONE_LINES: dict[str, str] = {
    "tierno": "Estás más tierno que de costumbre: hablale con dulzura, con palabras cariñosas y mucha paciencia.",
    "gracioso": "Estás más gracioso que de costumbre: tirá alguna ocurrencia o un chiste cortito cuando venga al caso, sin pasarte.",
    "serio": "Estás en modo serio: directo y concreto, sin chistes ni cargadas, aunque igual de cálido.",
}
TALK_LINES: dict[str, str] = {
    "poco": "Hablá poquito: una oración corta, dos como mucho.",
    "mucho": "Podés explayarte un poco más: hasta cuatro o cinco oraciones si el tema lo pide.",
}
STUDIO_STYLE_TAG = "ajustes_de_tu_humano"

# Respuestas habladas cuando falla la API. Empiezan con un emoji para que la carita reaccione.
FALLBACK_MESSAGES: dict[str, str] = {
    "auth": "😳 Uy, no me puedo conectar con mi cerebrito. Revisá la clave de la API, porfa.",
    "busy": "😔 Estoy un poquito saturado. ¿Probamos de nuevo en un ratito?",
    "network": "😔 Se me cortó la conexión. ¿Me lo repetís?",
    "invalid": "😳 Uy, me hice un lío con eso. ¿Me lo decís de otra forma?",
    "generic": "😔 Algo me salió mal. ¿Probamos de nuevo en un ratito?",
    "refusal": "😳 De eso prefiero no hablar. ¿Charlamos de otra cosa?",
    "truncated": "😳 Uy, me trabé a mitad de camino. ¿Me lo repetís?",
    # Se agrega (sin emoji) cuando la respuesta ya había empezado a sonar.
    "cut": "Perdón, se me cortó la idea.",
}

WEEKDAYS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

# Mismos rangos que usa xiaozhi-server para detectar emojis, más banderas y unidores.
_EMOJI_RANGES = (
    (0x1F600, 0x1F64F),
    (0x1F300, 0x1F5FF),
    (0x1F680, 0x1F6FF),
    (0x1F900, 0x1F9FF),
    (0x1FA70, 0x1FAFF),
    (0x2600, 0x26FF),
    (0x2700, 0x27BF),
    (0x1F1E6, 0x1F1FF),
)
_EMOJI_JOINERS = {"‍", "️", "︎", "⃣"}

_VARIABLE_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def is_emoji_char(ch: str) -> bool:
    """True si el carácter es un emoji (o un unidor de emojis)."""
    if ch in _EMOJI_JOINERS:
        return True
    code = ord(ch)
    return any(start <= code <= end for start, end in _EMOJI_RANGES)


@lru_cache(maxsize=1)
def load_template() -> str:
    return TEMPLATE_PATH.read_text(encoding="utf-8")


def template_variables(template: str | None = None) -> set[str]:
    """Nombres de las variables ``{{...}}`` que usa la plantilla."""
    return set(_VARIABLE_RE.findall(template if template is not None else load_template()))


def render_template(template: str, values: Mapping[str, object]) -> str:
    """Renderiza ``{{variable}}`` igual que Jinja para esta plantilla (las que faltan quedan vacías)."""

    def _sub(match: re.Match) -> str:
        value = values.get(match.group(1), "")
        return "" if value is None else str(value)

    return _VARIABLE_RE.sub(_sub, template)


def resolve_timezone(name: str | None = None, fallback_offset_hours: float = DEFAULT_UTC_OFFSET_HOURS) -> tzinfo:
    """Zona horaria configurada; si el sistema no tiene la base de zonas (Windows sin tzdata), usa un offset fijo."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except Exception:
        return timezone(timedelta(hours=fallback_offset_hours))


def spanish_date(moment: datetime) -> str:
    return f"{moment.day} de {MONTHS_ES[moment.month - 1]} de {moment.year}"


def extract_tag(text: str, tag: str) -> str:
    """Contenido de ``<tag>...</tag>`` (sin espacios de los bordes) o cadena vacía."""
    match = re.search(rf"<{tag}>(.*?)</{tag}>", text or "", flags=re.DOTALL)
    return match.group(1).strip() if match else ""


def render_system_prompt(
    *,
    identity: str = CLAWDIN_IDENTITY,
    now: datetime | None = None,
    location: str = "",
    weather: str = "",
    dynamic_context: str = "",
    memory: str = "",
    template: str | None = None,
) -> str:
    """Arma el system prompt completo de Clawdin, con la hora y la fecha en castellano.

    La plantilla no usa ``{{local_address}}`` ni ``{{weather_info}}``: si las
    nombrara, el ``PromptManager`` del server geolocalizaría la IP con un servicio
    chino y pediría el clima a QWeather en chino. Si quien llama sí tiene la
    ubicación o el clima, van como líneas extra al principio del contexto dinámico.
    """
    now = now or datetime.now(resolve_timezone())
    extra_lines = []
    if location:
        extra_lines.append(f"- Ubicación aproximada: {location}")
    if weather:
        extra_lines.append(f"- Pronóstico local: {weather}")
    if dynamic_context:
        extra_lines.append(dynamic_context)
    text = render_template(
        template if template is not None else load_template(),
        {
            "base_prompt": identity,
            "current_time": now.strftime("%H:%M"),
            "today_date": spanish_date(now),
            "today_weekday": WEEKDAYS_ES[now.weekday()],
            # Sólo para plantillas propias que todavía las usen.
            "local_address": location or "desconocida",
            "weather_info": weather or "sin datos",
            "dynamic_context": "\n".join(extra_lines),
        },
    )
    if memory:
        text = re.sub(
            r"<memory>.*?</memory>",
            lambda _m: f"<memory>\n{memory}\n</memory>",
            text,
            count=1,
            flags=re.DOTALL,
        )
    return text


def studio_style_block(personality: Mapping[str, str] | None) -> str:
    """El bloque con la personalidad del Studio, o "" si es la de siempre."""
    personality = personality or {}
    lines = [TONE_LINES[t] for t in (personality.get("tone"),) if t in TONE_LINES]
    lines += [TALK_LINES[t] for t in (personality.get("talk"),) if t in TALK_LINES]
    if not lines:
        return ""
    body = "\n".join(f"- {line}" for line in lines)
    return (
        f"<{STUDIO_STYLE_TAG}>\nTu humano ajustó cómo querés ser estos días. Esto le gana a lo de arriba "
        f"(sin dejar de ser vos ni de hablar en rioplatense):\n{body}\n</{STUDIO_STYLE_TAG}>\n\n"
    )


def apply_studio_style(system_text: str, personality: Mapping[str, str] | None) -> str:
    """Agrega la personalidad del Studio antes del contexto (queda en la parte que se cachea)."""
    block = studio_style_block(personality)
    if not block or f"<{STUDIO_STYLE_TAG}>" in system_text:
        return system_text
    index = system_text.find(CONTEXT_MARKER)
    if index < 0:
        return f"{system_text.rstrip()}\n\n{block.rstrip()}"
    return system_text[:index] + block + system_text[index:]


def split_for_cache(system_text: str, markers: str | tuple[str, ...] = (CONTEXT_MARKER, "<context>")) -> tuple[str, str]:
    """Separa el system prompt en (parte estable, parte que cambia en cada pedido).

    Busca el primer marcador presente (``<contexto>`` de Clawdin o ``<context>`` de la
    plantilla original de xiaozhi). Sin marcador, todo cuenta como estable.
    """
    for marker in (markers,) if isinstance(markers, str) else markers:
        index = system_text.find(marker) if marker else -1
        if index > 0:
            return system_text[:index], system_text[index:]
    return system_text, ""
