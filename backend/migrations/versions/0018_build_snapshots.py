"""pinned build snapshots, and the copy of one each run keeps

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'build_snapshots',
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), primary_key=True, autoincrement=True),
        sa.Column('organization_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
        sa.Column('version', sa.String(64), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('model', sa.String(64), nullable=True),
        sa.Column('settings', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('organization_id', 'version', name='build_snapshots_org_version_unique'),
    )
    op.add_column('voice_eval_runs', sa.Column('build_snapshot', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('voice_eval_runs', 'build_snapshot')
    op.drop_table('build_snapshots')
