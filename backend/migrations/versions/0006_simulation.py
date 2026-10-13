"""simulation scenarios, simulated calls, run source

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

import app.database

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    op.create_table('simulation_scenarios',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('organization_id', _ID, nullable=False),
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('persona', sa.Text(), nullable=False),
    sa.Column('goal', sa.Text(), nullable=False),
    sa.Column('user_script', sa.JSON(), nullable=False),
    sa.Column('expected_tool_calls', sa.JSON(), nullable=False),
    sa.Column('forbidden_tool_calls', sa.JSON(), nullable=False),
    sa.Column('adversarial', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'key', name='simulation_scenarios_org_key_unique')
    )
    with op.batch_alter_table('voice_eval_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('source', sa.String(length=16), server_default='production', nullable=False))
        batch_op.add_column(sa.Column('agent_version', sa.String(length=64), nullable=True))
    op.create_table('simulated_calls',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('organization_id', _ID, nullable=False),
    sa.Column('run_id', _ID, nullable=False),
    sa.Column('call_id', sa.String(length=255), nullable=False),
    sa.Column('scenario_id', _ID, nullable=True),
    sa.Column('scenario_key', sa.String(length=64), nullable=False),
    sa.Column('scenario_title', sa.String(length=255), nullable=False),
    sa.Column('trial', sa.Integer(), nullable=False),
    sa.Column('agent_version', sa.String(length=64), nullable=False),
    sa.Column('recording_path', sa.String(length=500), nullable=True),
    sa.Column('duration_seconds', sa.Float(), nullable=True),
    sa.Column('conversation', sa.JSON(), nullable=False),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.ForeignKeyConstraint(['run_id'], ['voice_eval_runs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('call_id', name='simulated_calls_call_id_unique')
    )


def downgrade() -> None:
    op.drop_table('simulated_calls')
    with op.batch_alter_table('voice_eval_runs', schema=None) as batch_op:
        batch_op.drop_column('agent_version')
        batch_op.drop_column('source')
    op.drop_table('simulation_scenarios')
