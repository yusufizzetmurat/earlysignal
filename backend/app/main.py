import logging

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import (
    RequestIdMiddleware,
    UnhandledErrorMiddleware,
    register_error_handlers,
)
from app.api.middleware.response_sanitiser import ResponseSanitiser
from app.api.routes import companies, market, reports, screener
from app.config import Settings, get_settings
from app.database import get_db

API_PREFIX = "/api/v1"

health_router = APIRouter(tags=["health"])


@health_router.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


def _configure_logging() -> None:
    """uvicorn configures only its own loggers."""
    logger = logging.getLogger("app")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    _configure_logging()
    app = FastAPI(
        title="KAP filings explorer",
        description="Read-only API over an imported archive of KAP filings.",
        version="1.0.0",
    )
    register_error_handlers(app)

    # Starlette runs the last-added middleware first, so this list is innermost-first.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(ResponseSanitiser)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(RequestIdMiddleware)

    for router in (
        health_router,
        companies.router,
        reports.company_router,
        reports.router,
        market.router,
        market.summary_router,
        screener.search_router,
        screener.router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
