from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.security import SESSION_COOKIE, clear_session_cookies

PROBLEM = "application/problem+json"
_CODES = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "file_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


class ApiError(HTTPException):
    """HTTP error with an API.md `code`, rendered as problem+json."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str | None = None,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(status, detail, dict(headers) if headers else None)
        self.code = code
        self.extra = dict(extra or {})  # extension members of the problem object


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def problem(
    request: Request,
    status: int,
    code: str | None = None,
    detail: str | None = None,
    errors: list[dict[str, object]] | None = None,
    headers: Mapping[str, str] | None = None,
    extra: Mapping[str, object] | None = None,
) -> JSONResponse:
    rid = _request_id(request)
    body: dict[str, object] = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "code": code or _CODES.get(status, "error"),
        "detail": detail,
        "request_id": rid,
    }
    if errors:
        body["errors"] = errors
    body |= dict(extra or {})
    merged = dict(headers or {})
    if rid:
        merged["X-Request-ID"] = rid
    return JSONResponse(body, status_code=status, media_type=PROBLEM, headers=merged)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else None
        code = getattr(exc, "code", None)
        extra = getattr(exc, "extra", None)
        response = problem(request, exc.status_code, code, detail, headers=exc.headers, extra=extra)
        if exc.status_code == 401 and SESSION_COOKIE in request.cookies:
            clear_session_cookies(response, request.app.state.settings.cookie_secure)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return problem(request, 422, detail="Request validation failed", errors=errors)

    # Unhandled exceptions are answered by RequestContextMiddleware, which never re-raises.
