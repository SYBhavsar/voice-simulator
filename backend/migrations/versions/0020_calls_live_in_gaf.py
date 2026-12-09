"""drop the local copies of GAF's call tables: calls are read from GAF

Revision ID: 0020
Revises: 0019

One-way. voice-evals no longer stores calls (GAF is the system of record), so ``plivo_voice_calls``,
``whatsapp_voice_calls``, ``playground_voice_calls`` and the ``customers`` stand-in go. Eval results, runs, rubrics
and golden labels are keyed by call id and are kept.
"""
import sqlalchemy as sa
from alembic import op

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in ('plivo_voice_calls', 'whatsapp_voice_calls', 'playground_voice_calls', 'customers'):
        if inspector.has_table(table):
            op.drop_table(table)


def downgrade() -> None:
    raise NotImplementedError('the local call tables are gone for good: calls are read from GAF')
