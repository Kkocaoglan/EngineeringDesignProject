"""Tek tip hata biçimi: {"error": {"code": "...", "message": "..."}}"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str,
                 headers: dict[str, str] | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers  # ör. 429 için Retry-After


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
        headers=exc.headers,
    )


def _format_validation_errors(exc: RequestValidationError) -> str:
    """Alan adlarını ve nedeni toplar; gönderilen girdi değerini (input/ctx) koymaz."""
    errors = exc.errors()
    parts: list[str] = []
    for err in errors[:5]:
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = err.get("msg")
        if loc and msg:
            parts.append(f"{loc} ({msg})")
        elif loc:
            parts.append(loc)
        elif msg:
            parts.append(str(msg))
    if not parts:
        return "Geçersiz istek."
    suffix = " ..." if len(errors) > 5 else ""
    return f"Geçersiz istek: {', '.join(parts)}{suffix}"


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": _format_validation_errors(exc),
            }
        },
    )
