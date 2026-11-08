"""run limits: concurrency cap, spend cap and spend

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('voice_eval_runs', sa.Column('spend_cap', sa.Float(), nullable=True))
    op.add_column('voice_eval_runs', sa.Column('spent', sa.Float(), server_default='0', nullable=False))
    op.add_column('voice_eval_runs', sa.Column('max_concurrent', sa.Integer(), server_default='1', nullable=False))


def downgrade() -> None:
    op.drop_column('voice_eval_runs', 'max_concurrent')
    op.drop_column('voice_eval_runs', 'spent')
    op.drop_column('voice_eval_runs', 'spend_cap')
