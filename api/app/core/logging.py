import json
import logging
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

access_log = logging.getLogger("helix.access")
error_log = logging.getLogger("helix.errors")


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level, format="%(message)s")


def _canonical_uuid(value: str) -> str | None:
    # uuid.UUID() tolerates braces, urn prefixes and stray hyphens; accept only the 36-char form.
    if len(value) != 36:
        return None
    try:
        parsed = str(uuid.UUID(value))
    except ValueError:
        return None
    return parsed if parsed == value.lower() else None


def _problem_500(rid: str) -> tuple[list[tuple[bytes, bytes]], bytes]:
    body = json.dumps(
        {
            "type": "about:blank",
            "title": "Internal Server Error",
            "status": 500,
            "code": "internal_error",
            "detail": None,
            "request_id": rid,
        }
    ).encode()
    headers = [
        (b"content-type", b"application/problem+json"),
        (b"content-length", str(len(body)).encode()),
        (b"x-request-id", rid.encode()),
        (b"cache-control", b"no-store"),
    ]
    return headers, body


class RequestContextMiddleware:
    """Assigns X-Request-ID (client value only if a canonical UUID), writes one JSON access
    line, and turns any unhandled exception into a 500 problem without logging its message."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = _canonical_uuid(incoming) or str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = rid
        status = 500
        started = False
        start = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k != b"x-request-id"]
                headers.append((b"x-request-id", rid.encode()))
                # API responses carry user data: no cache keeps them unless a route says so
                if not any(k.lower() == b"cache-control" for k, _ in headers):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            # Type only: messages and tracebacks can carry user data or secrets.
            error_log.error(json.dumps({"request_id": rid, "error": type(exc).__name__}))
            if not started:
                headers, body = _problem_500(rid)
                await send({"type": "http.response.start", "status": 500, "headers": headers})
                await send({"type": "http.response.body", "body": body})
        finally:
            access_log.info(
                json.dumps(
                    {
                        "request_id": rid,
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "latency_ms": round((time.perf_counter() - start) * 1000),
                    }
                )
            )
