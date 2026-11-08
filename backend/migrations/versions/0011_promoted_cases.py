"""cases promoted from production calls keep their source call and findings

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('simulation_scenarios', sa.Column('source_call_id', sa.String(length=255), nullable=True))
    op.add_column('simulation_scenarios', sa.Column('origin_findings', sa.JSON(), server_default='[]', nullable=False))
    op.create_index(
        'simulation_scenarios_source_call_unique', 'simulation_scenarios', ['organization_id', 'source_call_id'],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index('simulation_scenarios_source_call_unique', table_name='simulation_scenarios')
    op.drop_column('simulation_scenarios', 'origin_findings')
    op.drop_column('simulation_scenarios', 'source_call_id')
