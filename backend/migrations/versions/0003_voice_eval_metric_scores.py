"""per-call metric scores

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

import app.database

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('voice_eval_metric_scores',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('organization_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('run_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('call_id', sa.String(length=255), nullable=False),
    sa.Column('metric', sa.String(length=64), nullable=False),
    sa.Column('group', sa.String(length=16), nullable=False),
    sa.Column('method', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('value', sa.Float(), nullable=True),
    sa.Column('unit', sa.String(length=16), server_default='ratio', nullable=False),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.ForeignKeyConstraint(['run_id'], ['voice_eval_runs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('run_id', 'call_id', 'metric', name='voice_eval_metric_scores_unique')
    )


def downgrade() -> None:
    op.drop_table('voice_eval_metric_scores')
