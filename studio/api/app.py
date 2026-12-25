"""FastAPI application factory for Nepatrix Studio (design §9)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..core.config import Config, ConfigError
from ..core.index import IndexBuildError
from ..core.schemas import SchemaValidationError
from .deps import AppState, HFClientFactory
from .routers import assembly, events, jobs, scripts, sources, storage, stories, sync


def create_app(
    config: Config | str | Path | None = None,
    hf_factory: HFClientFactory | None = None,
) -> FastAPI:
    app = FastAPI(title="Nepatrix Studio API", version="0.1.0")
    app.state.studio_state = AppState(config=config, hf_factory=hf_factory)

    @app.exception_handler(ConfigError)
    async def _config_error(_: Request, exc: ConfigError) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    @app.exception_handler(IndexBuildError)
    async def _index_error(_: Request, exc: IndexBuildError) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    @app.exception_handler(SchemaValidationError)
    async def _schema_error(
        _: Request, exc: SchemaValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": {"message": str(exc), "errors": exc.errors}},
        )

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(stories.router)
    app.include_router(scripts.router)
    app.include_router(sources.router)
    app.include_router(jobs.router)
    app.include_router(assembly.router)
    app.include_router(storage.router)
    app.include_router(sync.router)
    app.include_router(events.router)
    return app


app = create_app()
