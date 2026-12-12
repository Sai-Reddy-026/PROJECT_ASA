from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ai.provider_client import get_ai_status
from app.config.settings import settings
from app.database.mongo import mongo
from app.middleware.security import ApiSecurityMiddleware
from app.routes.auth import router as auth_router
from app.routes.health import ai_status_router, public_health_router
from app.routes.ingest import router as ingest_router
from app.routes.projects import cancel_active_review_tasks, router as projects_router
from app.services.auth_service import get_otp_delivery_channel
from app.utils.http import AppError


async def _log_startup_ai_status() -> None:
    try:
        status_info = await get_ai_status()
        ollama = status_info["ollama"]
        openai = status_info["openai"]
        ollama_summary = (
            f"reachable ({len(ollama['models'])} model(s): {', '.join(ollama['models']) or 'none'})"
            if ollama["reachable"]
            else f"offline ({ollama['error']})"
        )
        openai_summary = (
            f"configured ({openai['baseUrl']})"
            if openai["hasServerKey"]
            else "no server key (session key supported via Settings)"
        )
        print(f"[ASA AI] Ollama={ollama_summary} | OpenAI-compatible={openai_summary}")
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db_connected = False
    try:
        await mongo.connect()
        db_connected = True
    except Exception as exc:
        print(f"[ASA MongoDB] Startup connection failed: {exc}")
        print(
            "[ASA MongoDB] Server staying online in degraded mode (/api/health reports connected=false)."
        )
    if settings.node_env != "test":
        print(f"ASA listening on port {settings.port}")
        db_state = "connected" if db_connected else "disconnected"
        print(
            f"[ASA Config] env={settings.node_env} host={settings.host} "
            f"db=mongodb ({mongo.safe_target_summary()}) status={db_state} otp={get_otp_delivery_channel()}"
        )
        asyncio.create_task(_log_startup_ai_status())
    try:
        yield
    finally:
        await cancel_active_review_tasks()
        await mongo.disconnect()


def create_app(use_lifespan: bool = True) -> FastAPI:
    app = FastAPI(
        title="ASA · Autonomous Security Analyst",
        version="2.0.0",
        lifespan=lifespan if use_lifespan else None,
        docs_url=None if settings.node_env == "production" else "/docs",
        redoc_url=None,
    )

    app.add_middleware(ApiSecurityMiddleware)

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status, content={"error": exc.message})

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _exc: RequestValidationError):
        return JSONResponse(
            status_code=400, content={"error": "Invalid request parameters."}
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api"):
            msg = (
                "Unknown API endpoint."
                if exc.status_code == 404
                else str(exc.detail or "Request failed.")
            )
            return JSONResponse(status_code=exc.status_code, content={"error": msg})
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": str(exc.detail or "Not found.")},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception):
        print("[Server error]", repr(exc))
        return JSONResponse(
            status_code=500,
            content={"error": "Request failed. Check server configuration and retry."},
        )

    @app.exception_handler(PyMongoError)
    async def handle_mongo_error(_request: Request, _exc: PyMongoError):
        print("[ASA MongoDB] Database request failed; check database connectivity.")
        return JSONResponse(
            status_code=503,
            content={
                "error": "MongoDB is unavailable. Check database connectivity and retry."
            },
        )

    app.include_router(public_health_router)
    app.include_router(auth_router)
    app.include_router(ingest_router)
    app.include_router(ai_status_router)
    app.include_router(projects_router)

    @app.api_route(
        "/api/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"],
    )
    async def api_not_found(_rest: str):
        return JSONResponse(
            status_code=404, content={"error": "Unknown API endpoint."}
        )

    dist_dir = settings.frontend_dist_dir
    dist_index = dist_dir / "index.html"
    if dist_index.exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount(
                "/assets",
                StaticFiles(directory=str(assets_dir)),
                name="frontend-assets",
            )

        dist_root = dist_dir.resolve()

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            candidate = (dist_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and candidate.is_relative_to(dist_root)
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_index))

    return app


app = create_app(use_lifespan=True)


if __name__ == "__main__":
    import os
    import uvicorn

    disable_reload = os.getenv("ASA_DISABLE_RELOAD", "").strip() == "1"
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.node_env == "development" and not disable_reload,
    )
