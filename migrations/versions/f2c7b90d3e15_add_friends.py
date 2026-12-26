"""Rules and weather setting per household, site owner, login attempts

Revision ID: f2c7b90d3e15
Revises: e8f1a64b2c97
Create Date: 2026-12-27 10:00:00

"""
from alembic import op
import sqlalchemy as sa
from flask import current_app

from whattopack.services.earlier_files import read_earlier_files


revision = 'f2c7b90d3e15'
down_revision = 'e8f1a64b2c97'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rules', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('weather_on', sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_owner', sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table('account_link', schema=None) as batch_op:
        batch_op.alter_column('household_id', existing_type=sa.Integer(), nullable=True)
    op.create_table(
        'login_attempt',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('bucket', sa.String(length=64), nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_login_attempt_bucket', 'login_attempt', ['bucket'], unique=False)

    op.execute('UPDATE "user" SET is_owner = 1 WHERE id = (SELECT min(id) FROM "user" WHERE is_admin)')
    # Rules and the weather setting used to be files that every household shared.
    household = sa.table('household', sa.column('rules'), sa.column('weather_on'))
    op.execute(household.update().values(**read_earlier_files(current_app.instance_path)))


def downgrade():
    op.drop_table('login_attempt')
    op.execute("DELETE FROM account_link WHERE household_id IS NULL")
    with op.batch_alter_table('account_link', schema=None) as batch_op:
        batch_op.alter_column('household_id', existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_column('is_owner')
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.drop_column('weather_on')
        batch_op.drop_column('rules')
