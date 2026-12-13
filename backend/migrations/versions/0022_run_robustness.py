"""runs can be stopped, resumed and retried: each call keeps its real stage, error class, cost and time

Revision ID: 0022
Revises: 0021
"""
import sqlalchemy as sa
from alembic import op

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('simulated_calls') as batch:
        batch.add_column(sa.Column('stage', sa.String(16), nullable=False, server_default='queued'))
        batch.add_column(sa.Column('error_class', sa.String(32), nullable=True))
        batch.add_column(sa.Column('cost', sa.Float(), nullable=True))
        batch.add_column(sa.Column('elapsed_seconds', sa.Float(), nullable=True))
    with op.batch_alter_table('voice_eval_runs') as batch:
        batch.add_column(sa.Column('fingerprint', sa.String(64), nullable=True))
    # Calls that already ran keep the stage their result implies.
    op.execute(
        "UPDATE simulated_calls SET stage = COALESCE((SELECT CASE r.status WHEN 'errored' THEN 'errored' "
        "WHEN 'skipped' THEN 'skipped' ELSE 'scored' END FROM voice_eval_run_results r "
        "WHERE r.run_id = simulated_calls.run_id AND r.call_id = simulated_calls.call_id), 'scoring')"
    )


def downgrade() -> None:
    with op.batch_alter_table('voice_eval_runs') as batch:
        batch.drop_column('fingerprint')
    with op.batch_alter_table('simulated_calls') as batch:
        batch.drop_column('elapsed_seconds')
        batch.drop_column('cost')
        batch.drop_column('error_class')
        batch.drop_column('stage')
