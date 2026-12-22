import math
from http import HTTPStatus

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# The framework's own refusals (unknown address, wrong method, unreadable body).
FRAMEWORK_CODES = {400: "request_malformed", 404: "route_not_found", 405: "method_not_allowed"}


class AppError(HTTPException):
    """A refusal with a stable code: clients choose their text by it, detail is the Turkish fallback."""

    def __init__(self, code: str, status: int, detail: str):
        super().__init__(status_code=status, detail=detail)
        self.code = code


def problem(code: str, status: int, detail: str, headers=None):
    return JSONResponse(
        status_code=status,
        content={
            "type": "about:blank",
            "title": HTTPStatus(status).phrase,
            "status": status,
            "detail": detail,
            "code": code,
        },
        headers=headers,
        media_type="application/problem+json",
    )


async def http_error(request: Request, exc: StarletteHTTPException):
    code = getattr(exc, "code", None) or FRAMEWORK_CODES.get(exc.status_code, "http_error")
    return problem(code, exc.status_code, exc.detail, exc.headers)


async def validation_error(request: Request, exc: RequestValidationError):
    """FastAPI's own 422 response plus the code. detail is a list here, so this is not a problem+json body.
    A NaN or infinite input is echoed as null, so it is still valid JSON."""
    detail = jsonable_encoder(exc.errors(), custom_encoder={float: lambda value: value if math.isfinite(value) else None})
    return JSONResponse(status_code=422, content={"detail": detail, "code": "validation_failed"})


async def unexpected_error(request: Request, exc: Exception):
    """Starlette raises the exception again after this response, so the server logs it with its traceback."""
    return problem("internal_error", 500, "Beklenmeyen bir hata oluştu.")


def add_error_handlers(app: FastAPI):
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, unexpected_error)
