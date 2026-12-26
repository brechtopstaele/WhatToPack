"""Add households, accounts and account links

Revision ID: e8f1a64b2c97
Revises: d5b83e07f1c4
Create Date: 2026-12-26 23:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'e8f1a64b2c97'
down_revision = 'd5b83e07f1c4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('household', sa.Column('id', sa.Integer(), primary_key=True))
    op.create_table(
        'user',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('household_id', sa.Integer(), sa.ForeignKey('household.id'), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('name_key', sa.String(length=120), nullable=False, unique=True),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('session_key', sa.String(length=32), nullable=False),
        sa.Column('language', sa.String(length=5), nullable=False),
        sa.Column('is_admin', sa.Boolean(), nullable=False),
    )
    op.create_index('ix_user_household_id', 'user', ['household_id'], unique=False)
    op.create_table(
        'account_link',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token_hash', sa.String(length=64), nullable=False, unique=True),
        sa.Column('household_id', sa.Integer(), sa.ForeignKey('household.id'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
    )
    for table in ('person', 'trip'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('household_id', sa.Integer(), nullable=True))
            batch_op.create_foreign_key(f'fk_{table}_household', 'household', ['household_id'], ['id'])
            batch_op.create_index(f'ix_{table}_household_id', ['household_id'], unique=False)


def downgrade():
    for table in ('trip', 'person'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_index(f'ix_{table}_household_id')
            batch_op.drop_constraint(f'fk_{table}_household', type_='foreignkey')
            batch_op.drop_column('household_id')
    op.drop_table('account_link')
    op.drop_table('user')
    op.drop_table('household')
