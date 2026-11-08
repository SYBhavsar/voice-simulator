"""per-scenario line conditions and caller behaviors

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('conditions', sa.JSON(), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'conditions')
