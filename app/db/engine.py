"""Async SQLAlchemy engine и фабрика сессий."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import settings

# pool_size/max_overflow ограничивают число одновременных коннектов к БД —
# это защищает PostgreSQL от шторма при пиковой нагрузке. Бизнес-гонку за
# окнами гасит Redis, поэтому большой пул не нужен.
engine = create_async_engine(
    settings.database_url,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
    pool_timeout=30,
    echo=False,
)

session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)
