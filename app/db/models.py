"""ORM-модели (SQLAlchemy 2.0)."""
from __future__ import annotations

import enum
from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------- Enums ----------

class AdminRole(str, enum.Enum):
    super = "super"
    admin = "admin"


class RoundStatus(str, enum.Enum):
    draft = "draft"      # создана, окна сгенерированы, но запись закрыта
    open = "open"        # запись открыта — пользователи могут брать талоны
    closed = "closed"    # запись закрыта


class WindowStatus(str, enum.Enum):
    free = "free"
    taken = "taken"


class TalonStatus(str, enum.Enum):
    issued = "issued"        # выдан, активен
    cancelled = "cancelled"  # отменён пользователем/админом
    no_show = "no_show"      # не приехал (для бана)
    used = "used"            # использован на АЗС


# ---------- Справочники ----------

class City(Base):
    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    stations: Mapped[list["Station"]] = relationship(back_populates="city")


class FuelType(Base):
    __tablename__ = "fuel_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)  # АИ-92, АИ-95, ДТ
    price: Mapped[int | None] = mapped_column(Integer)  # цена/сумма к оплате, ₽
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Station(Base):
    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(String(255))
    work_start: Mapped[time] = mapped_column(Time, default=time(8, 0))
    work_end: Mapped[time] = mapped_column(Time, default=time(20, 0))
    interval_min: Mapped[int] = mapped_column(Integer, default=30)
    canisters_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False)  # «временно не работает»
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    city: Mapped["City"] = relationship(back_populates="stations")


# ---------- Пользователи / админы ----------

class User(Base):
    __tablename__ = "users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))

    # Город фиксируется при регистрации и не меняется.
    city_id: Mapped[int | None] = mapped_column(ForeignKey("cities.id"))
    car_brand: Mapped[str | None] = mapped_column(String(80))
    car_plate: Mapped[str | None] = mapped_column(String(20))  # нормализованный
    privacy_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    is_banned: Mapped[bool] = mapped_column(Boolean, default=False)
    ban_reason: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def is_registered(self) -> bool:
        return bool(self.city_id and self.car_brand and self.car_plate)


class Admin(Base):
    __tablename__ = "admins"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    role: Mapped[AdminRole] = mapped_column(
        Enum(AdminRole, name="admin_role"), default=AdminRole.admin
    )
    added_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ---------- Раздачи / окна / талоны ----------

class Round(Base):
    """Раздача = (АЗС, топливо, дата) с лимитом мест."""

    __tablename__ = "rounds"
    __table_args__ = (
        UniqueConstraint("station_id", "fuel_type_id", "date", name="uq_round_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id", ondelete="CASCADE"))
    fuel_type_id: Mapped[int | None] = mapped_column(ForeignKey("fuel_types.id"))
    date: Mapped[date] = mapped_column(Date)

    places_total: Mapped[int] = mapped_column(Integer, default=0)
    work_start: Mapped[time] = mapped_column(Time)
    work_end: Mapped[time] = mapped_column(Time)
    interval_min: Mapped[int] = mapped_column(Integer)

    price: Mapped[int | None] = mapped_column(Integer)
    canisters_allowed: Mapped[bool] = mapped_column(Boolean, default=False)

    status: Mapped[RoundStatus] = mapped_column(
        Enum(RoundStatus, name="round_status"), default=RoundStatus.draft, index=True
    )
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    station: Mapped["Station"] = relationship()
    fuel_type: Mapped["FuelType | None"] = relationship()


class Window(Base):
    """Временно́е окно. Вместимость = 1 талон."""

    __tablename__ = "windows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    round_id: Mapped[int] = mapped_column(
        ForeignKey("rounds.id", ondelete="CASCADE"), index=True
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[WindowStatus] = mapped_column(
        Enum(WindowStatus, name="window_status"), default=WindowStatus.free, index=True
    )
    taken_by: Mapped[int | None] = mapped_column(BigInteger)
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Talon(Base):
    """Выданный талон. Барьер от переподписки — на уникальных ограничениях."""

    __tablename__ = "talons"
    __table_args__ = (
        # Частичные уникальные индексы: ограничение действует только для
        # АКТИВНЫХ (issued) талонов. Отменённые не мешают повторной записи и
        # не блокируют освобождённое окно.
        # Одно окно — максимум один активный талон.
        Index(
            "uq_talon_window_active",
            "window_id",
            unique=True,
            postgresql_where=text("status = 'issued'"),
        ),
        # Один пользователь — максимум один активный талон в раздаче.
        Index(
            "uq_talon_round_user_active",
            "round_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'issued'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    round_id: Mapped[int] = mapped_column(ForeignKey("rounds.id", ondelete="CASCADE"))
    window_id: Mapped[int] = mapped_column(ForeignKey("windows.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)

    code: Mapped[str] = mapped_column(String(8))
    car_brand: Mapped[str] = mapped_column(String(80))
    car_plate: Mapped[str] = mapped_column(String(20))

    active_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[TalonStatus] = mapped_column(
        Enum(TalonStatus, name="talon_status"), default=TalonStatus.issued, index=True
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- Прочее ----------

class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_id: Mapped[int] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
