"""aiohttp-сервер Telegram Mini App: статика + JSON API.

Запускается в одном процессе с ботом (общие БД, Redis и ядро выдачи талонов).
"""
from __future__ import annotations

import logging
from pathlib import Path

from aiohttp import web

from app.config import settings
from app.webapp.api import setup_routes

log = logging.getLogger("webapp")

STATIC_DIR = Path(__file__).parent / "static"


async def _index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "index.html")


def create_app(bot) -> web.Application:
    app = web.Application()
    app["bot"] = bot
    app.router.add_get("/", _index)
    app.router.add_get("/app", _index)
    setup_routes(app)
    app.router.add_static("/static/", STATIC_DIR, name="static")
    return app


async def run_webapp(bot) -> web.AppRunner:
    """Поднять веб-сервер Mini App. Возвращает runner (для остановки)."""
    app = create_app(bot)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.webapp_host, settings.webapp_port)
    await site.start()
    log.info("Mini App слушает %s:%s", settings.webapp_host, settings.webapp_port)
    return runner
