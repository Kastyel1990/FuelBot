"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-06-29
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# create_type=False: типы создаём/удаляем вручную в upgrade()/downgrade(),
# чтобы create_table не пытался выпустить CREATE TYPE повторно.
admin_role = postgresql.ENUM(
    "super", "admin", name="admin_role", create_type=False
)
round_status = postgresql.ENUM(
    "draft", "open", "closed", name="round_status", create_type=False
)
window_status = postgresql.ENUM(
    "free", "taken", name="window_status", create_type=False
)
talon_status = postgresql.ENUM(
    "issued", "cancelled", "no_show", "used", name="talon_status", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    admin_role.create(bind, checkfirst=True)
    round_status.create(bind, checkfirst=True)
    window_status.create(bind, checkfirst=True)
    talon_status.create(bind, checkfirst=True)

    op.create_table(
        "cities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "fuel_types",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "stations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "city_id",
            sa.Integer(),
            sa.ForeignKey("cities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("address", sa.String(255), nullable=True),
        sa.Column("work_start", sa.Time(), nullable=False, server_default="08:00"),
        sa.Column("work_end", sa.Time(), nullable=False, server_default="20:00"),
        sa.Column("interval_min", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("default_price", sa.Integer(), nullable=True),
        sa.Column(
            "canisters_allowed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_paused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "users",
        sa.Column("telegram_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("first_name", sa.String(128), nullable=True),
        sa.Column(
            "city_id", sa.Integer(), sa.ForeignKey("cities.id"), nullable=True
        ),
        sa.Column("car_brand", sa.String(80), nullable=True),
        sa.Column("car_plate", sa.String(20), nullable=True),
        sa.Column("privacy_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_banned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ban_reason", sa.String(255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_users_city_id", "users", ["city_id"])

    op.create_table(
        "admins",
        sa.Column("user_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column(
            "role", admin_role, nullable=False, server_default="admin"
        ),
        sa.Column("added_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "rounds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "station_id",
            sa.Integer(),
            sa.ForeignKey("stations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "fuel_type_id",
            sa.Integer(),
            sa.ForeignKey("fuel_types.id"),
            nullable=True,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("places_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("work_start", sa.Time(), nullable=False),
        sa.Column("work_end", sa.Time(), nullable=False),
        sa.Column("interval_min", sa.Integer(), nullable=False),
        sa.Column("price", sa.Integer(), nullable=True),
        sa.Column(
            "canisters_allowed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "status", round_status, nullable=False, server_default="draft"
        ),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "station_id", "fuel_type_id", "date", name="uq_round_slot"
        ),
    )
    op.create_index("ix_rounds_status", "rounds", ["status"])

    op.create_table(
        "windows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "round_id",
            sa.Integer(),
            sa.ForeignKey("rounds.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", window_status, nullable=False, server_default="free"
        ),
        sa.Column("taken_by", sa.BigInteger(), nullable=True),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_windows_round_id", "windows", ["round_id"])
    op.create_index("ix_windows_status", "windows", ["status"])

    op.create_table(
        "talons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "round_id",
            sa.Integer(),
            sa.ForeignKey("rounds.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "window_id",
            sa.Integer(),
            sa.ForeignKey("windows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("car_brand", sa.String(80), nullable=False),
        sa.Column("car_plate", sa.String(20), nullable=False),
        sa.Column("active_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", talon_status, nullable=False, server_default="issued"
        ),
        sa.Column(
            "issued_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("window_id", name="uq_talon_window"),
        sa.UniqueConstraint("round_id", "user_id", name="uq_talon_round_user"),
    )
    op.create_index("ix_talons_user_id", "talons", ["user_id"])
    op.create_index("ix_talons_status", "talons", ["status"])

    op.create_table(
        "settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("admin_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_audit_log_admin_id", "audit_log", ["admin_id"])


def downgrade() -> None:
    op.drop_table("audit_log")
    op.drop_table("settings")
    op.drop_table("talons")
    op.drop_table("windows")
    op.drop_table("rounds")
    op.drop_table("admins")
    op.drop_table("users")
    op.drop_table("stations")
    op.drop_table("fuel_types")
    op.drop_table("cities")

    bind = op.get_bind()
    talon_status.drop(bind, checkfirst=True)
    window_status.drop(bind, checkfirst=True)
    round_status.drop(bind, checkfirst=True)
    admin_role.drop(bind, checkfirst=True)
