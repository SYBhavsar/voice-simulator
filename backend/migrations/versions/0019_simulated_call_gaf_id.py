"""a simulated call placed through GAF keeps GAF's call id, not a copy of the call

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('simulated_calls') as batch:
        batch.add_column(sa.Column('gaf_call_id', sa.String(255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('simulated_calls') as batch:
        batch.drop_column('gaf_call_id')
