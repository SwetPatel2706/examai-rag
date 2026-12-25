import logging
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import settings
from app.routes import (
    admin,
    analytics,
    auth,
    chat,
    flashcards,
    health,
    materials,
    me,
    quizzes,
    subjects,
)
from app.schemas.common import StandardResponse
from app.utils.body_limit import BodySizeLimitMiddleware


def _configure_logging() -> None:
    """Emit the ``app.*`` loggers at LOG_LEVEL. Only our own namespace is
    touched, so third-party loggers (httpx logs full URLs) stay quiet."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(settings.LOG_LEVEL)
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_logger.addHandler(handler)


_configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # Release the shared httpx connection pools.
    from app.auth.supabase_client import supabase_auth
    from app.utils.storage import close_shared_client
    await close_shared_client()
    await supabase_auth.aclose()


app = FastAPI(
    title="ExamAI API",
    description="Backend API for ExamAI RAG-based exam prep platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Registered first, so it is the innermost: its 413s still get a request ID and
# CORS headers from the middleware below.
app.add_middleware(BodySizeLimitMiddleware)


@app.middleware("http")
async def add_request_id_and_timing(request: Request, call_next):
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    start_time = time.time()

    try:
        response = await call_next(request)
    except Exception as exc:
        # Handled here rather than by Starlette's outermost error handler,
        # which sits outside CORSMiddleware: without CORS headers the browser
        # hides the 500 and the UI can only report a network failure.
        logger.exception("Unhandled error on %s %s", request.method, request.url.path,
                         extra={"request_id": request_id})
        response = await global_exception_handler(request, exc)

    process_time = time.time() - start_time
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time"] = f"{process_time:.4f}s"
    return response


# CORS middleware — registered last so it is the outermost user middleware and
# every response, including error responses, carries CORS headers.
# Wildcards for allow_methods/allow_headers are intentionally avoided:
# combining allow_credentials=True with wildcard methods/headers is a
# security anti-pattern (browsers ignore the wildcard restriction for
# credentialed cross-origin requests in some implementations).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    error_response = StandardResponse.error_response(
        code="INTERNAL_SERVER_ERROR",
        message=str(exc) if settings.APP_ENV == "local" else "An unexpected error occurred.",
        request_id=request_id
    )
    return JSONResponse(
        status_code=500,
        content=error_response.model_dump()
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    error_response = StandardResponse.error_response(
        code="HTTP_ERROR",
        message=str(exc.detail),
        request_id=request_id
    )
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content=error_response.model_dump()
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    error_response = StandardResponse.error_response(
        code="VALIDATION_ERROR",
        message="Request validation failed.",
        details=_json_safe_validation_errors(exc.errors()),
        request_id=request_id
    )
    return JSONResponse(
        status_code=422,
        content=error_response.model_dump()
    )


def _json_safe_validation_errors(errors: list) -> list:
    """Pydantic v2 embeds the original exception in each error's ``ctx``
    (e.g. a ValueError raised by a model_validator). That object is not
    JSON-serializable, so convert non-scalar ctx values to strings before
    returning them in the 422 envelope. ``input`` is dropped: it echoes the
    submitted value, which can be a password."""
    safe = []
    for error in errors:
        error = {key: value for key, value in error.items() if key != "input"}
        ctx = error.get("ctx")
        if isinstance(ctx, dict):
            error["ctx"] = {
                key: (value if value is None or isinstance(value, (str, int, float, bool)) else str(value))
                for key, value in ctx.items()
            }
        safe.append(error)
    return safe


# Include routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(subjects.router)
app.include_router(materials.router)
app.include_router(chat.router)
app.include_router(flashcards.router)
app.include_router(quizzes.router)
app.include_router(analytics.router)
app.include_router(me.router)
