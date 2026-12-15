from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from routers import game, admin
from core.database import engine
from core.config import settings
from core.utils import finite
from core.schema import ensure_schema
from retention.scheduler import RetentionScheduler
from retention.settings import RetentionSettings

# An unknown RETENTION_SWEEP_MODE stops the start here (a bad EVENT_ENDED_AT is logged and ignored).
retention_settings = RetentionSettings.from_env()

ensure_schema(engine)

retention_scheduler = RetentionScheduler(engine, retention_settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    retention_scheduler.start()
    yield
    retention_scheduler.stop()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.DOMAIN],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    """FastAPI's own 422 response; a NaN or infinite input is echoed as null, so it is still valid JSON."""
    detail = jsonable_encoder(exc.errors(), custom_encoder={float: lambda value: finite(value, None)})
    return JSONResponse(status_code=422, content={"detail": detail})


app.include_router(game.router, prefix="/api/game")
app.include_router(admin.router, prefix="/api/admin")
