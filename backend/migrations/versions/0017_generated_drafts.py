"""draft cases generated for a person to keep or discard, and where each one came from

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('draft', sa.Boolean(), server_default='0', nullable=False))
    op.add_column('simulation_scenarios', sa.Column('origin', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'origin')
    op.drop_column('simulation_scenarios', 'draft')
