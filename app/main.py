"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import warnings

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.db import run_migrations
from app.routes import edition, export, finish, home, sources, summaries
from app.settings import get_config

warnings.filterwarnings("ignore", message=".*SOCKS support.*")  # urllib3 via trafilatura; unused
STATIC_DIR = Path(__file__).resolve().parent / "static"


def configure_logging() -> None:
    cfg = get_config()
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(getattr(h, "_dailyclips", False) for h in root.handlers):
        return
    handler = RotatingFileHandler(cfg.log_dir / "dailyclips.log", maxBytes=2_000_000, backupCount=10,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler._dailyclips = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    run_migrations()
    from app.services.runner import recover_interrupted

    recover_interrupted()
    logging.getLogger(__name__).info("startup version=%s", __version__)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Daily Clips", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    for module in (home, edition, export, summaries, finish, sources):
        app.include_router(module.router)
    return app


app = create_app()
