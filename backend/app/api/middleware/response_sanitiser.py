"""Strip advice-shaped keys from every JSON response."""

import json
import logging
import unicodedata
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)

BLOCKED_FIELDS = frozenset(
    {
        "recommendation",
        "action",
        "buy",
        "sell",
        "hold",
        "signal_type",
        "tavsiye",
        "al",
        "sat",
        "tut",
        "öneri",
    }
)

_PASS_THROUGH_TYPES = (
    b"text/html",
    b"text/css",
    b"text/javascript",
    b"application/javascript",
    b"application/pdf",
    b"application/octet-stream",
    b"image/",
    b"font/",
)
_NO_BODY_STATUSES = frozenset({204, 304})

_WITHHELD = json.dumps(
    {"type": "about:blank", "title": "Response withheld", "status": 500}
).encode()


def normalise_key(key: str) -> str:
    decomposed = unicodedata.normalize("NFKD", key)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.casefold().replace("ı", "i")


_BLOCKED_NORMALISED = frozenset(normalise_key(k) for k in BLOCKED_FIELDS)


def is_blocked(key: str) -> bool:
    return normalise_key(key) in _BLOCKED_NORMALISED


def strip_blocked(value: Any, removed: list[str] | None = None, path: str = "$") -> Any:
    """Return ``value`` without blocked keys; append the JSON paths removed to ``removed``."""
    if isinstance(value, dict):
        kept: dict[Any, Any] = {}
        for key, child in value.items():
            if isinstance(key, str) and is_blocked(key):
                if removed is not None:
                    removed.append(f"{path}.{key}")
                continue
            kept[key] = strip_blocked(child, removed, f"{path}.{key}")
        return kept
    if isinstance(value, list):
        return [strip_blocked(child, removed, f"{path}[{i}]") for i, child in enumerate(value)]
    return value


class ResponseSanitiser:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start: Message | None = None
        chunks: list[bytes] = []

        async def capture(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                if _passes_through(message):
                    await send(message)
                else:
                    start = message
                return
            if message["type"] == "http.response.body" and start is not None:
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    await _send_sanitised(scope, start, b"".join(chunks), send)
                return
            await send(message)

        await self.app(scope, receive, capture)


def _content_type(start: Message) -> bytes:
    for name, value in start.get("headers", []):
        if name.lower() == b"content-type":
            return bytes(value).lower()
    return b""


def _passes_through(start: Message) -> bool:
    content_type = _content_type(start)
    return start["status"] in _NO_BODY_STATUSES or content_type.startswith(_PASS_THROUGH_TYPES)


async def _send_sanitised(scope: Scope, start: Message, body: bytes, send: Send) -> None:
    status = start["status"]
    headers = list(start.get("headers", []))
    declared_json = b"json" in _content_type(start)
    looks_json = body.lstrip()[:1] in (b"{", b"[")

    if not body.strip() or not (declared_json or looks_json):
        await send(start)
        await send({"type": "http.response.body", "body": body})
        return

    path = scope.get("path", "?")
    try:
        parsed = json.loads(body)
    except ValueError:
        if not declared_json:  # looked like JSON but is not: plain text, leave it
            await send(start)
            await send({"type": "http.response.body", "body": body})
            return
        log.error("sanitiser withheld unparseable JSON response: %s %s", path, status)
        status, cleaned = 500, _WITHHELD
        headers = _replace_header(headers, b"content-type", b"application/problem+json")
    else:
        removed: list[str] = []
        cleaned = json.dumps(strip_blocked(parsed, removed), ensure_ascii=False).encode()
        if removed:
            log.warning("sanitiser removed blocked keys from %s: %s", path, ", ".join(removed))

    headers = _replace_header(headers, b"content-length", str(len(cleaned)).encode())
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": cleaned})


def _replace_header(
    headers: list[tuple[bytes, bytes]], name: bytes, value: bytes
) -> list[tuple[bytes, bytes]]:
    return [(n, v) for n, v in headers if n.lower() != name] + [(name, value)]
