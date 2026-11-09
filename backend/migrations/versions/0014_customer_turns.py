"""when the customer spoke in the original call, for strict replay

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('customer_turns', sa.JSON(), server_default='[]', nullable=False))
    # Cases promoted before timings were kept have none, so they can only replay from their script.
    op.execute("UPDATE simulation_scenarios SET replay_mode = 'script' WHERE replay_mode = 'strict'")


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'customer_turns')
