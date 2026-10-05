"""Dobles de prueba para el proveedor Claude: un cliente real de Anthropic sin red.

Se usa el SDK de verdad con un transporte HTTP falso (``httpx2.MockTransport``):
cada pedido queda registrado (JSON del cuerpo) y la respuesta es un stream SSE
armado a mano, igual al que manda la API. Así los tests ejercitan el parseo real
de eventos del SDK sin gastar tokens ni necesitar una API key.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Union

import anthropic
import httpx2

Responder = Union[list, tuple, Callable[[httpx2.Request], httpx2.Response], BaseException]


def sse_body(events: Iterable[dict]) -> bytes:
    chunks = [f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events]
    return "".join(chunks).encode("utf-8")


def message_start(input_tokens: int = 25, cache_read: int = 0, cache_write: int = 0, model: str = "claude-haiku-4-5") -> dict:
    return {
        "type": "message_start",
        "message": {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": 1,
                "cache_creation_input_tokens": cache_write,
                "cache_read_input_tokens": cache_read,
            },
        },
    }


def text_block(index: int, *chunks: str) -> list[dict]:
    events = [{"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}}]
    events += [
        {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": chunk}}
        for chunk in chunks
    ]
    events.append({"type": "content_block_stop", "index": index})
    return events


def tool_block(index: int, tool_id: str, name: str, *json_chunks: str, close: bool = True) -> list[dict]:
    events = [
        {
            "type": "content_block_start",
            "index": index,
            "content_block": {"type": "tool_use", "id": tool_id, "name": name, "input": {}},
        }
    ]
    events += [
        {"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": chunk}}
        for chunk in json_chunks
    ]
    if close:
        events.append({"type": "content_block_stop", "index": index})
    return events


def thinking_block(index: int, text: str = "") -> list[dict]:
    return [
        {"type": "content_block_start", "index": index, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": index, "delta": {"type": "thinking_delta", "thinking": text}},
        {"type": "content_block_delta", "index": index, "delta": {"type": "signature_delta", "signature": "c2ln"}},
        {"type": "content_block_stop", "index": index},
    ]


def message_end(stop_reason: str = "end_turn", output_tokens: int = 12) -> list[dict]:
    return [
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None}, "usage": {"output_tokens": output_tokens}},
        {"type": "message_stop"},
    ]


def text_response(*chunks: str, stop_reason: str = "end_turn", input_tokens: int = 25) -> list[dict]:
    return [message_start(input_tokens), {"type": "ping"}, *text_block(0, *chunks), *message_end(stop_reason)]


def api_error(status: int, error_type: str, message: str = "error de prueba") -> tuple[int, dict]:
    return status, {"type": "error", "error": {"type": error_type, "message": message}}


@dataclass
class RecordingTransport:
    """Transporte falso: devuelve respuestas en orden y guarda cada pedido."""

    responses: deque = field(default_factory=deque)
    requests: list[dict] = field(default_factory=list)
    headers: list[dict] = field(default_factory=list)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content.decode("utf-8")))
        self.headers.append(dict(request.headers))
        if not self.responses:
            raise AssertionError("El test no preparó más respuestas para la API falsa.")
        response = self.responses.popleft()
        if isinstance(response, BaseException):
            raise response
        if callable(response):
            return response(request)
        if isinstance(response, tuple):
            status, body = response
            return httpx2.Response(status, json=body, headers={"request-id": "req_test"})
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse_body(response))

    @property
    def last(self) -> dict:
        return self.requests[-1]


def make_client(*responses: Responder, max_retries: int = 0) -> tuple[anthropic.Anthropic, RecordingTransport]:
    """Cliente real de Anthropic que habla con ``RecordingTransport`` en vez de la red."""
    transport = RecordingTransport(responses=deque(responses))
    client = anthropic.Anthropic(
        api_key="sk-ant-test-key-que-no-existe-0000000000",
        max_retries=max_retries,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(transport.handle)),
    )
    return client, transport


class FakeMessages:
    """``client.messages`` mínimo para tests que no necesitan HTTP."""

    def __init__(self, events: list[Any]):
        self.events = events
        self.calls: list[dict] = []
        self.closed = False

    def create(self, **kwargs: Any) -> "FakeStream":
        self.calls.append(kwargs)
        return FakeStream(self, self.events)


class FakeStream:
    def __init__(self, owner: FakeMessages, events: list[Any]):
        self.owner = owner
        self.events = events

    def __iter__(self):
        return iter(self.events)

    def close(self) -> None:
        self.owner.closed = True


class FakeClient:
    def __init__(self, events: list[Any]):
        self.messages = FakeMessages(events)
