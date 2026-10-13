"""pre-recorded calls that stand in for live simulated ones

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

import app.database

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('scenario_recordings',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('organization_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('scenario_key', sa.String(length=64), nullable=False),
    sa.Column('agent_version', sa.String(length=64), nullable=False),
    sa.Column('label', sa.String(length=255), nullable=False),
    sa.Column('recording_path', sa.String(length=500), nullable=False),
    sa.Column('placeholder_audio', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('duration_seconds', sa.Float(), nullable=True),
    sa.Column('turns', sa.JSON(), nullable=True),
    sa.Column('tool_calls', sa.JSON(), nullable=False),
    sa.Column('source_file', sa.String(length=500), nullable=False),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'source_file', name='scenario_recordings_source_unique')
    )


def downgrade() -> None:
    op.drop_table('scenario_recordings')
