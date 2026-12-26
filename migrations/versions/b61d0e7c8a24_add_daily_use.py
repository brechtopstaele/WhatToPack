"""Teenagers, preferences, last-minute items and automatic weather

Revision ID: b61d0e7c8a24
Revises: f2c7b90d3e15
Create Date: 2026-12-27 14:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b61d0e7c8a24'
down_revision = 'f2c7b90d3e15'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'preference',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('household_id', sa.Integer(), sa.ForeignKey('household.id'), nullable=False),
        sa.Column('person_id', sa.Integer(), sa.ForeignKey('person.id'), nullable=True),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('rule_key', sa.String(length=80), nullable=False),
        sa.Column('name', sa.String(length=180), nullable=False),
        sa.Column('category', sa.String(length=80), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('own_quantity', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_preference_household_id', 'preference', ['household_id'], unique=False)
    with op.batch_alter_table('trip', schema=None) as batch_op:
        batch_op.add_column(sa.Column('weather_checked_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('uid', sa.String(length=16), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('changes', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('homeward', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE trip SET uid = lower(hex(randomblob(8)))")
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_minute', sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('person_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_user_person', 'person', ['person_id'], ['id'])


def downgrade():
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_constraint('fk_user_person', type_='foreignkey')
        batch_op.drop_column('person_id')
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.drop_column('last_minute')
    with op.batch_alter_table('trip', schema=None) as batch_op:
        for name in ('homeward', 'changes', 'uid', 'weather_checked_at'):
            batch_op.drop_column(name)
    op.drop_table('preference')
