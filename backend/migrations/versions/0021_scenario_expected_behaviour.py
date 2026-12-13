"""a case can say in words what the agent is expected to do, which the rubric judge scores

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('simulation_scenarios') as batch:
        batch.add_column(sa.Column('expected_behaviour', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('simulation_scenarios') as batch:
        batch.drop_column('expected_behaviour')
