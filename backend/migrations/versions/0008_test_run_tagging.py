"""scenario quarantine flag for the release check

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('quarantined', sa.Boolean(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'quarantined')
