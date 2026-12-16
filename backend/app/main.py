import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import i18n
from app.api.analyze import router as analyze_router
from app.api.auth import router as auth_router
from app.api.me import router as me_router
from app.api.saved_analyses import router as saved_analyses_router
from app.services.rate_limit import RateLimitExceeded

# Uvicorn only sets up its own loggers, so without a handler the app's INFO lines
# (such as the time each analysis took) would never be printed.
_app_logger = logging.getLogger("app")
if not _app_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    _app_logger.addHandler(_handler)
    _app_logger.setLevel(logging.INFO)

app = FastAPI(title="ConstantaE API", version="0.1.0")

# The extension calls the API from its background worker, whose origin is
# chrome-extension://<id> or moz-extension://<id>.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(chrome|moz)-extension://.*$",
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Retry-After"],
)


@app.exception_handler(RequestValidationError)
def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 echoes the rejected input, which could be a password.

    Keep the same shape but drop `input` and `ctx` from every error.
    """
    errors = [
        {key: value for key, value in error.items() if key not in ("input", "ctx")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


def _request_language(request: Request) -> i18n.Language:
    return i18n.language_from_header(request.headers.get("accept-language"))


@app.exception_handler(StarletteHTTPException)
async def localized_http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> Response:
    """Endpoints raise English details; send them in the Accept-Language language (#81)."""
    detail = i18n.error_detail(exc.detail, _request_language(request))
    localized = StarletteHTTPException(exc.status_code, detail, headers=exc.headers)
    return await http_exception_handler(request, localized)


@app.exception_handler(RateLimitExceeded)
def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": i18n.error_detail(exc.detail, _request_language(request))},
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(analyze_router)
app.include_router(auth_router)
app.include_router(me_router)
app.include_router(saved_analyses_router)
