"""Add item.rule_key

Revision ID: 7c1f0b2a9d34
Revises: 30eead9ac86d
Create Date: 2026-12-26 20:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '7c1f0b2a9d34'
down_revision = '30eead9ac86d'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rule_key', sa.String(length=80), nullable=True))


def downgrade():
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.drop_column('rule_key')
