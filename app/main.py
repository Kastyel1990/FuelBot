"""Точка входа: инициализация бота, middlewares, роутеров; запуск polling/webhook."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import (
    BotCommand,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)

from app.cache import keys
from app.cache.redis import redis
from app.config import settings
from app.db import repo
from app.db.engine import session_factory
from app.db.models import AdminRole
from app.handlers.admin import get_admin_router
from app.handlers.user import get_user_router
from app.middlewares.concurrency import ConcurrencyMiddleware
from app.middlewares.context import ContextMiddleware
from app.middlewares.throttling import ThrottlingMiddleware
from app.services import rounds as rounds_svc

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("fuelbot")

ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]


def build_dispatcher() -> Dispatcher:
    storage = RedisStorage.from_url(settings.redis_url)
    dp = Dispatcher(storage=storage)

    # Outer middlewares: выполняются ДО фильтрации, поэтому фильтр IsAdmin
    # и хендлеры получают session/user/is_admin.
    # Порядок (снаружи внутрь): throttling (дешёвый отсев) → concurrency
    # (глобальные «ворота») → context (сессия БД/пользователь/бан/админ).
    # Семафор один на оба обсервера, чтобы лимит был общим, а не на каждый тип.
    concurrency = ConcurrencyMiddleware(settings.max_concurrent_updates)
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(ThrottlingMiddleware(redis, settings.throttle_ms))
        observer.outer_middleware(concurrency)
        observer.outer_middleware(ContextMiddleware(redis))

    # Админский роутер первым: при не-админе фильтр пропускает дальше к user.
    dp.include_router(get_admin_router())
    dp.include_router(get_user_router())

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    return dp


async def on_startup(bot: Bot) -> None:
    async with session_factory() as session:
        # Сидинг супер-админов из .env.
        for sid in settings.super_admin_ids:
            await repo.add_admin(session, sid, AdminRole.super)
        await session.commit()
        # Прогрев открытых раздач в Redis.
        warmed = await rounds_svc.warm_all_open(redis, session)
    # Сброс кеша админов (перечитается из БД при первом обращении).
    try:
        await redis.delete(keys.admins_set())
    except Exception:
        log.warning("startup: redis unavailable for admin-cache reset")

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="admin", description="Админ-панель"),
        ]
    )

    # Кнопка-меню рядом с полем ввода: открывает Mini App (если настроен).
    if settings.miniapp_enabled and settings.miniapp_url:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(
                text="Приложение", web_app=WebAppInfo(url=settings.miniapp_url)
            )
        )
    else:
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())

    log.info("Bot started. Warmed open rounds: %s", warmed)


async def on_shutdown(bot: Bot) -> None:
    await bot.session.close()
    try:
        await redis.aclose()
    except Exception:
        pass
    log.info("Bot stopped.")


async def run_polling() -> None:
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()
    # drop_pending_updates: не разгребаем «завал» накопившихся апдейтов после простоя.
    await bot.delete_webhook(drop_pending_updates=True)

    runner = None
    if settings.miniapp_enabled:
        from app.webapp.server import run_webapp

        runner = await run_webapp(bot)

    try:
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        if runner is not None:
            await runner.cleanup()


async def run_webhook() -> None:
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()

    await bot.set_webhook(
        url=settings.webhook_base_url.rstrip("/") + settings.webhook_path,
        secret_token=settings.webhook_secret or None,
        allowed_updates=ALLOWED_UPDATES,
        drop_pending_updates=True,
    )

    app = web.Application()
    SimpleRequestHandler(
        dispatcher=dp, bot=bot, secret_token=settings.webhook_secret or None
    ).register(app, path=settings.webhook_path)
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host=settings.webapp_host, port=settings.webapp_port)
    await site.start()
    log.info("Webhook server on %s:%s", settings.webapp_host, settings.webapp_port)
    # Держим процесс живым.
    await asyncio.Event().wait()


def main() -> None:
    try:
        import uvloop  # noqa

        uvloop.install()
    except Exception:
        pass

    if settings.run_mode == "webhook":
        asyncio.run(run_webhook())
    else:
        asyncio.run(run_polling())


if __name__ == "__main__":
    main()
