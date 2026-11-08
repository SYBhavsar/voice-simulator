"""voice character and replay mode on scenarios

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('character', sa.String(32), server_default='priya', nullable=False))
    op.add_column('simulation_scenarios', sa.Column('replay_mode', sa.String(16), nullable=True))
    # Cases promoted from production calls already replay a recording, with the caller's own voice.
    op.execute("UPDATE simulation_scenarios SET character = 'orig', replay_mode = 'strict' WHERE source_call_id IS NOT NULL")


def downgrade() -> None:
    op.drop_column('simulation_scenarios', 'replay_mode')
    op.drop_column('simulation_scenarios', 'character')
