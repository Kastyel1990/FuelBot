"""talon uniqueness only for active (issued) talons

Revision ID: 0003_partial_talon_unique
Revises: 0002_fuel_price
Create Date: 2026-06-30
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_partial_talon_unique"
down_revision: Union[str, None] = "0002_fuel_price"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Снимаем жёсткие уникальные ограничения (они учитывали и отменённые талоны,
    # из-за чего после отмены нельзя было записаться заново / занять окно).
    op.drop_constraint("uq_talon_window", "talons", type_="unique")
    op.drop_constraint("uq_talon_round_user", "talons", type_="unique")

    # Частичные уникальные индексы — только для активных (issued) талонов.
    op.create_index(
        "uq_talon_window_active",
        "talons",
        ["window_id"],
        unique=True,
        postgresql_where=sa.text("status = 'issued'"),
    )
    op.create_index(
        "uq_talon_round_user_active",
        "talons",
        ["round_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'issued'"),
    )


def downgrade() -> None:
    op.drop_index("uq_talon_round_user_active", table_name="talons")
    op.drop_index("uq_talon_window_active", table_name="talons")
    op.create_unique_constraint("uq_talon_window", "talons", ["window_id"])
    op.create_unique_constraint(
        "uq_talon_round_user", "talons", ["round_id", "user_id"]
    )
