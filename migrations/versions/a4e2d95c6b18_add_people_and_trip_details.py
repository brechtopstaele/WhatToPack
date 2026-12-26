"""Add people, travellers and trip details

Revision ID: a4e2d95c6b18
Revises: 7c1f0b2a9d34
Create Date: 2026-12-26 21:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a4e2d95c6b18'
down_revision = '7c1f0b2a9d34'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'person',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
    )
    op.create_table(
        'traveller',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('trip_id', sa.Integer(), sa.ForeignKey('trip.id'), nullable=False),
        sa.Column('person_id', sa.Integer(), sa.ForeignKey('person.id'), nullable=True),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
    )
    op.create_index('ix_traveller_trip_id', 'traveller', ['trip_id'], unique=False)
    with op.batch_alter_table('trip', schema=None) as batch_op:
        batch_op.add_column(sa.Column('stay', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('transport', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('country_code', sa.String(length=2), nullable=True))
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('traveller_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_item_traveller', 'traveller', ['traveller_id'], ['id'])
        batch_op.create_index('ix_item_traveller_id', ['traveller_id'], unique=False)
    # Camping moved from the activities to where you stay.
    op.execute("UPDATE trip SET stay = 'tent' WHERE ',' || activities || ',' LIKE '%,camping,%'")


def downgrade():
    with op.batch_alter_table('item', schema=None) as batch_op:
        batch_op.drop_index('ix_item_traveller_id')
        batch_op.drop_constraint('fk_item_traveller', type_='foreignkey')
        batch_op.drop_column('traveller_id')
    with op.batch_alter_table('trip', schema=None) as batch_op:
        batch_op.drop_column('country_code')
        batch_op.drop_column('transport')
        batch_op.drop_column('stay')
    op.drop_table('traveller')
    op.drop_table('person')
