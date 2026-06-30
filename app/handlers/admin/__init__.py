"""Сборка админских роутеров (с фильтром IsAdmin на весь поддиспетчер)."""
from aiogram import Router

from app.filters import IsAdmin
from app.handlers.admin import (
    admins,
    broadcast,
    moderation,
    panel,
    rounds,
    stations,
    stats,
)


def get_admin_router() -> Router:
    router = Router(name="admin")
    # Все апдейты в админских роутерах доступны только админам.
    router.message.filter(IsAdmin())
    router.callback_query.filter(IsAdmin())

    router.include_router(panel.router)
    router.include_router(rounds.router)
    router.include_router(stations.router)
    router.include_router(broadcast.router)
    router.include_router(moderation.router)
    router.include_router(admins.router)
    router.include_router(stats.router)
    return router
