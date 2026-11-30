"""SourcePilot FastAPI application entrypoint."""

from contextlib import asynccontextmanager
import logging
import time
import uuid
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.routes import router as v1_router
from app.api.v1.collaboration import router as collaboration_router
from app.api.v1.monitoring import router as monitoring_router
from app.api.v1.purchasing import router as purchasing_router
from app.config import get_settings
from app.db.store import init_db
from app.optimiser.solver import OptimisationInputError


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if get_settings().auth_mode == "local":
        await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="SourcePilot API",
        version="0.1.0",
        description="AI-powered procurement intelligence, quotation audit, Scrapingdog orchestration, and CP-SAT optimisation.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(v1_router)
    app.include_router(collaboration_router)
    app.include_router(monitoring_router)
    app.include_router(purchasing_router)
    @app.exception_handler(OptimisationInputError)
    async def invalid_optimisation_input(_request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    @app.middleware("http")
    async def correlate_requests(request, call_next):
        request_id = str(uuid.uuid4())
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        logging.getLogger("sourcepilot.requests").info("request_id=%s method=%s status=%s duration_ms=%s",
            request_id, request.method, response.status_code, round((time.perf_counter() - started) * 1000))
        return response
    return app


app = create_app()
