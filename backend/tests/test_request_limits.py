"""İstek gövdesi sınırı (413) ve doğrulama hata biçimi (422) testleri (Issue #79)."""

import json

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.main import app
from app.middleware import BodySizeLimitMiddleware


async def test_large_content_length_returns_413(client):
    limit = get_settings().max_body_bytes
    r = await client.post(
        "/auth/login",
        json={"email": "a@example.com", "password": "x" * (limit + 100)},
    )
    assert r.status_code == 413
    assert r.json() == {
        "error": {"code": "PAYLOAD_TOO_LARGE", "message": "İstek gövdesi çok büyük."}
    }


async def test_large_content_length_header_rejects_without_reading_body():
    called = False

    async def inner_app(scope, receive, send):
        nonlocal called
        called = True

    async def fail_receive():
        raise AssertionError("Content-Length sınırı aştığında gövde okunmamalı")

    sent = []

    async def capture_send(message):
        sent.append(message)

    middleware = BodySizeLimitMiddleware(inner_app, max_body_bytes=100)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "headers": [(b"content-length", b"101")],
    }
    await middleware(scope, fail_receive, capture_send)

    assert not called
    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"]) == {
        "error": {"code": "PAYLOAD_TOO_LARGE", "message": "İstek gövdesi çok büyük."}
    }


async def test_chunked_large_body_returns_413(client):
    limit = get_settings().max_body_bytes
    chunk = b"x" * (limit // 4 + 1)

    async def big_chunks():
        for _ in range(5):
            yield chunk

    r = await client.post(
        "/auth/login",
        content=big_chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 413
    assert r.json() == {
        "error": {"code": "PAYLOAD_TOO_LARGE", "message": "İstek gövdesi çok büyük."}
    }


async def test_short_password_register_returns_422_without_echoing_input(client):
    secret = "gizli12"
    r = await client.post(
        "/auth/register",
        json={"email": "ayse@example.com", "password": secret},
    )
    assert r.status_code == 422
    body = r.json()
    assert "detail" not in body
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "password" in body["error"]["message"]
    assert secret not in r.text


async def test_small_normal_request_works(client):
    r_reg = await client.post(
        "/auth/register",
        json={"email": "normal@example.com", "password": "guclu-sifre-123"},
    )
    assert r_reg.status_code == 201

    payload = json.dumps({"email": "normal@example.com", "password": "guclu-sifre-123"}).encode()

    async def small_chunks():
        mid = len(payload) // 2
        yield payload[:mid]
        yield payload[mid:]

    r_login = await client.post(
        "/auth/login",
        content=small_chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert r_login.status_code == 200


async def test_413_preserves_cors_header_for_frontend_origin(client):
    settings = get_settings()
    r = await client.post(
        "/auth/login",
        headers={"Origin": settings.frontend_origin},
        json={"email": "a@example.com", "password": "x" * (settings.max_body_bytes + 100)},
    )
    assert r.status_code == 413
    assert r.headers.get("access-control-allow-origin") == settings.frontend_origin


async def test_health_endpoint_unaffected(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_non_http_scopes_pass_through():
    seen = []

    async def inner_app(scope, receive, send):
        seen.append(scope["type"])

    async def noop(*args):
        return {}

    middleware = BodySizeLimitMiddleware(inner_app, max_body_bytes=10)
    await middleware({"type": "lifespan"}, noop, noop)
    await middleware({"type": "websocket"}, noop, noop)
    assert seen == ["lifespan", "websocket"]


@pytest.mark.parametrize("bad_limit", [0, -1, -100])
def test_settings_rejects_non_positive_max_body_bytes(bad_limit):
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://u:p@localhost/db",
            secret_key="ci-test-secret-key-en-az-32-karakter-uzun",
            max_body_bytes=bad_limit,
        )
    assert exc.value.errors()[0]["loc"] == ("max_body_bytes",)


def test_settings_accepts_positive_max_body_bytes():
    s = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@localhost/db",
        secret_key="ci-test-secret-key-en-az-32-karakter-uzun",
        max_body_bytes=1,
    )
    assert s.max_body_bytes == 1


def test_openapi_422_uses_error_body_schema():
    schema = app.openapi()
    schemas = schema["components"]["schemas"]
    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas
    assert "HTTPValidationError" not in json.dumps(schema)

    error_obj = schemas["ErrorBody"]["properties"]["error"]
    assert error_obj["properties"]["code"]["type"] == "string"
    assert error_obj["properties"]["message"]["type"] == "string"
    assert set(error_obj["required"]) == {"code", "message"}

    orders_422 = schema["paths"]["/orders"]["post"]["responses"]["422"]
    assert orders_422["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorBody"
    }


async def test_head_request_413_sends_empty_body():
    called = False

    async def inner_app(scope, receive, send):
        nonlocal called
        called = True

    async def fail_receive():
        raise AssertionError("Content-Length sınırı aştığında gövde okunmamalı")

    sent = []

    async def capture_send(message):
        sent.append(message)

    middleware = BodySizeLimitMiddleware(inner_app, max_body_bytes=100)
    scope = {
        "type": "http",
        "method": "HEAD",
        "path": "/auth/login",
        "headers": [(b"content-length", b"101")],
    }
    await middleware(scope, fail_receive, capture_send)

    assert not called
    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 413
    assert sent[1]["type"] == "http.response.body"
    assert sent[1]["body"] == b""
    assert sent[1]["more_body"] is False


async def test_head_chunked_413_sends_empty_body():
    called = False

    async def inner_app(scope, receive, send):
        nonlocal called
        called = True

    async def big_receive():
        return {"type": "http.request", "body": b"x" * 101, "more_body": False}

    sent = []

    async def capture_send(message):
        sent.append(message)

    middleware = BodySizeLimitMiddleware(inner_app, max_body_bytes=100)
    scope = {
        "type": "http",
        "method": "HEAD",
        "path": "/auth/login",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    await middleware(scope, big_receive, capture_send)

    assert not called
    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 413
    assert sent[1]["type"] == "http.response.body"
    assert sent[1]["body"] == b""
    assert sent[1]["more_body"] is False
