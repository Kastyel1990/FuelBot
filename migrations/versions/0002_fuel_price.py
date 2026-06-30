"""price moves from station to fuel type

Revision ID: 0002_fuel_price
Revises: 0001_initial
Create Date: 2026-06-29
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_fuel_price"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Цена теперь привязана к виду топлива, а не к АЗС.
    op.add_column("fuel_types", sa.Column("price", sa.Integer(), nullable=True))
    op.drop_column("stations", "default_price")


def downgrade() -> None:
    op.add_column(
        "stations", sa.Column("default_price", sa.Integer(), nullable=True)
    )
    op.drop_column("fuel_types", "price")
