"""Saf ASGI ara yazılımları (SSE akışlarını bozmamak için BaseHTTPMiddleware kullanılmaz)."""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_PAYLOAD_TOO_LARGE_BODY = json.dumps(
    {"error": {"code": "PAYLOAD_TOO_LARGE", "message": "İstek gövdesi çok büyük."}},
    ensure_ascii=False,
).encode("utf-8")

_BODY_LESS_METHODS = {"GET", "HEAD", "OPTIONS"}


async def _send_payload_too_large(send: Send, *, head: bool = False) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(_PAYLOAD_TOO_LARGE_BODY)).encode("ascii")),
            ],
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": b"" if head else _PAYLOAD_TOO_LARGE_BODY,
            "more_body": False,
        }
    )


class BodySizeLimitMiddleware:
    """HTTP istek gövdesini belirli baytla sınırlar; websocket ve lifespan'a dokunmaz."""

    def __init__(self, app: ASGIApp, max_body_bytes: int = 65536) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "").upper()
        is_head = method == "HEAD"
        content_length: int | None = None
        has_transfer_encoding = False
        for name, value in scope.get("headers", ()):
            lower = name.lower()
            if lower == b"content-length":
                try:
                    parsed = int(value)
                except ValueError:
                    continue
                if parsed > self.max_body_bytes:
                    await _send_payload_too_large(send, head=is_head)
                    return
                if parsed >= 0:
                    content_length = parsed
            elif lower == b"transfer-encoding":
                has_transfer_encoding = True

        # Gövdesiz okuma istekleri (örn. GET /health, GET /stream SSE) doğrudan geçer.
        if not has_transfer_encoding and (
            content_length == 0 or (content_length is None and method in _BODY_LESS_METHODS)
        ):
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue
            chunk = message.get("body", b"")
            if chunk:
                total += len(chunk)
                if total > self.max_body_bytes:
                    await _send_payload_too_large(send, head=is_head)
                    return
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        body_sent = False

        async def replay_receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)
