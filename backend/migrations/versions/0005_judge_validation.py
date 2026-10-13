"""golden labels and judge calibrations

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

import app.database

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    op.create_table('golden_labels',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('organization_id', _ID, nullable=False),
    sa.Column('call_id', sa.String(length=255), nullable=False),
    sa.Column('criterion_id', sa.String(length=64), nullable=False),
    sa.Column('passed', sa.Boolean(), nullable=False),
    sa.Column('labeled_by', sa.String(length=255), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.Column('updated_at', app.database.UTCDateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'call_id', 'criterion_id', name='golden_labels_unique')
    )
    op.create_table('judge_calibrations',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('organization_id', _ID, nullable=False),
    sa.Column('rule_id', _ID, nullable=False),
    sa.Column('rule_version', sa.Integer(), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=False),
    sa.Column('model', sa.String(length=255), nullable=True),
    sa.Column('repeats', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='running', nullable=False),
    sa.Column('total_calls', sa.Integer(), server_default='0', nullable=False),
    sa.Column('errored_calls', sa.Integer(), server_default='0', nullable=False),
    sa.Column('started_at', app.database.UTCDateTime(), nullable=False),
    sa.Column('completed_at', app.database.UTCDateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('judge_calibration_results',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('calibration_id', _ID, nullable=False),
    sa.Column('call_id', sa.String(length=255), nullable=False),
    sa.Column('criterion_id', sa.String(length=64), nullable=False),
    sa.Column('human_passed', sa.Boolean(), nullable=False),
    sa.Column('judge_pass_votes', sa.Integer(), nullable=False),
    sa.Column('repeats', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['calibration_id'], ['judge_calibrations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('calibration_id', 'call_id', 'criterion_id', name='judge_calibration_results_unique')
    )


def downgrade() -> None:
    op.drop_table('judge_calibration_results')
    op.drop_table('judge_calibrations')
    op.drop_table('golden_labels')
