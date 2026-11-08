"""per-scenario tool mocks

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('mocked_tools', sa.JSON(), server_default='[]', nullable=False))


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'mocked_tools')
