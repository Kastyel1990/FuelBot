"""Сборка пользовательских роутеров."""
from aiogram import Router

from app.handlers.user import booking, registration, start, talon


def get_user_router() -> Router:
    router = Router(name="user")
    router.include_router(start.router)
    router.include_router(registration.router)
    router.include_router(booking.router)
    router.include_router(talon.router)
    return router
