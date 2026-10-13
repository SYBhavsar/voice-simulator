"""rule versions and per-run snapshots

Revision ID: 0002
Revises: 0001
"""
import hashlib
import json
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

import app.database

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('eval_rule_versions',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('rule_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('definition', sa.JSON(), nullable=False),
    sa.Column('definition_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', app.database.UTCDateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('rule_id', 'version', name='eval_rule_versions_rule_version_unique')
    )
    with op.batch_alter_table('eval_rules', schema=None) as batch_op:
        batch_op.add_column(sa.Column('version', sa.Integer(), server_default='1', nullable=False))
    with op.batch_alter_table('voice_eval_run_results', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rule_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True))
        batch_op.add_column(sa.Column('rule_version', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('prompt_hash', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('judge_provider', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('judge_model', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('findings', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('turn_count', sa.Integer(), server_default='0', nullable=False))

    # Existing rules become version 1 of themselves.
    connection = op.get_bind()
    rules = connection.execute(sa.text("SELECT id, name, definition FROM eval_rules")).all()
    now = datetime.now(UTC).replace(tzinfo=None)
    for rule_id, name, definition in rules:
        parsed = json.loads(definition) if isinstance(definition, str) else definition
        digest = hashlib.sha256(
            json.dumps({"name": name, "definition": parsed}, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        connection.execute(
            sa.text(
                "INSERT INTO eval_rule_versions (rule_id, version, name, definition, definition_hash, created_at) "
                "VALUES (:rule_id, 1, :name, :definition, :hash, :now)"
            ).bindparams(sa.bindparam("definition", type_=sa.JSON())),
            {"rule_id": rule_id, "name": name, "definition": parsed, "hash": digest, "now": now},
        )


def downgrade() -> None:
    with op.batch_alter_table('voice_eval_run_results', schema=None) as batch_op:
        for column in ('turn_count', 'findings', 'judge_model', 'judge_provider', 'prompt_hash', 'rule_version', 'rule_id'):
            batch_op.drop_column(column)
    with op.batch_alter_table('eval_rules', schema=None) as batch_op:
        batch_op.drop_column('version')
    op.drop_table('eval_rule_versions')
