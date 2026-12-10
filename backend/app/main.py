from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import api_admin, api_public
from .config import Settings
from .db import Database
from .errors import ApiError, YouTubeError
from .events import log_event
from .logging_setup import configure
from .queue_service import GenerationQueue
from .quota import QuotaTracker
from .ratelimit import limiter
from .recaps import RecapStore
from .settings_service import RuntimeSettings, seed
from .youtube import YouTubeClient


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logger = configure(settings.log_dir)
    db = Database(settings.db_path)
    runtime = RuntimeSettings(db, settings)
    quota = QuotaTracker(db, settings.daily_quota)
    youtube = YouTubeClient(settings, quota)
    store = RecapStore(db, runtime)
    queue = GenerationQueue(
        db=db,
        runtime=runtime,
        store=store,
        youtube=youtube,
        workers=max(4, settings.max_parallel + 2),
    )
    settings.admin_dir.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init(settings.migrations_dir)
        seed(db, settings)
        await queue.start()
        cleanup_task = asyncio.create_task(_cleanup_loop(app), name="recap-cleanup")
        try:
            yield
        finally:
            cleanup_task.cancel()
            await asyncio.gather(cleanup_task, return_exceptions=True)
            await queue.stop()
            await youtube.close()
            db.close()

    async def _cleanup_loop(app: FastAPI) -> None:
        while True:
            try:
                await asyncio.sleep(3600)
                app.state.store.cleanup()
                limiter.cleanup()
            except asyncio.CancelledError:
                return
            except Exception:
                logger.exception("cleanup failed")

    app = FastAPI(
        title="YouTube Wrapped 2026 API",
        version=settings.version,
        docs_url="/docs" if settings.env != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.env != "production" else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.runtime = runtime
    app.state.store = store
    app.state.youtube = youtube
    app.state.queue = queue
    app.state.started_at = time.time()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
        max_age=600,
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"}:
            raw = request.headers.get("content-length")
            if raw and raw.isdigit() and int(raw) > 1_048_576:
                return JSONResponse(
                    status_code=413,
                    content={"error": {"code": "payload_too_large", "message": "Слишком большой запрос."}},
                )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        if request.url.path.startswith("/admin"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'",
            )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        headers = {}
        if hasattr(exc, "retry_after"):
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(status_code=exc.status, content=exc.payload(), headers=headers)

    @app.exception_handler(YouTubeError)
    async def youtube_error(request: Request, exc: YouTubeError):
        status = 503 if exc.code in {"quota_exceeded", "youtube_unavailable"} else 502
        return JSONResponse(
            status_code=status,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": "Проверь параметры запроса."}},
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.exception("unhandled error on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Внутренняя ошибка сервера."}},
        )

    app.include_router(api_public.router)
    app.include_router(api_admin.auth_router)
    app.include_router(api_admin.router)

    @app.get("/", include_in_schema=False)
    def root():
        return {"service": "youtube-wrapped-backend", "status": "ok", "year": settings.year}

    @app.get("/admin", include_in_schema=False)
    def admin_redirect():
        return RedirectResponse(url="/admin/", status_code=307)

    app.mount("/admin", StaticFiles(directory=str(settings.admin_dir), html=True), name="admin")

    @app.on_event("startup")
    async def _startup_log():
        log_event(db, settings, "backend_start", "info", meta={"version": settings.version})

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
