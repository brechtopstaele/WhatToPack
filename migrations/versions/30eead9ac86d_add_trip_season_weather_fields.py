"""Starting point: the trip and item tables

Works on a new database and on every older one: databases made by earlier
versions (which created tables without migrations) keep their data and only
get the columns and indexes they lack.

Revision ID: 30eead9ac86d
Revises:
Create Date: 2025-12-11 16:47:21.237658

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '30eead9ac86d'
down_revision = None
branch_labels = None
depends_on = None


def _trip_columns():
    return [
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(length=140), nullable=True),
        sa.Column('destination', sa.String(length=140), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('season', sa.String(length=20), nullable=True),
        sa.Column('temp_profile', sa.String(length=20), nullable=True),
        sa.Column('avg_temp_c', sa.Float(), nullable=True),
        sa.Column('precip_mm', sa.Float(), nullable=True),
        sa.Column('snowfall_mm', sa.Float(), nullable=True),
        sa.Column('weather_source', sa.String(length=40), nullable=True),
        sa.Column('laundry_every_n_days', sa.Integer(), nullable=True),
        sa.Column('carry_on_only', sa.Boolean(), nullable=True),
        sa.Column('activities', sa.String(length=240), nullable=True),
        sa.Column('latitude', sa.Float(), nullable=True),
        sa.Column('longitude', sa.Float(), nullable=True),
    ]


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()

    if 'trip' not in tables:
        op.create_table('trip', *_trip_columns())
    else:
        existing = {c['name']: c for c in inspector.get_columns('trip')}
        with op.batch_alter_table('trip', schema=None) as batch_op:
            for column in _trip_columns():
                if column.name not in existing:
                    batch_op.add_column(column)
            if 'temp_profile' in existing and not existing['temp_profile']['nullable']:
                batch_op.alter_column('temp_profile', existing_type=sa.String(length=20), nullable=True)

    if 'item' not in tables:
        op.create_table(
            'item',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('trip_id', sa.Integer(), sa.ForeignKey('trip.id'), nullable=False),
            sa.Column('name', sa.String(length=180), nullable=False),
            sa.Column('category', sa.String(length=80), nullable=True),
            sa.Column('quantity', sa.Integer(), nullable=True),
            sa.Column('packed', sa.Boolean(), nullable=True),
        )
        indexes = set()
    else:
        indexes = {i['name'] for i in inspector.get_indexes('item')}
    for column in ('trip_id', 'category', 'packed'):
        if f'ix_item_{column}' not in indexes:
            op.create_index(f'ix_item_{column}', 'item', [column], unique=False)


def downgrade():
    op.drop_table('item')
    op.drop_table('trip')
