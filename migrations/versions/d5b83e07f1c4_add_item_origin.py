"""Add item.from_rules, item.edited and item.removed

Revision ID: d5b83e07f1c4
Revises: a4e2d95c6b18
Create Date: 2026-12-26 22:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'd5b83e07f1c4'
down_revision = 'a4e2d95c6b18'
branch_labels = None
depends_on = None

# Items made before rules had keys are recognised by these names.
FIRST_RULES = """
Passport/ID | Wallet (cards, cash) | Phone | Phone charger + cable | Travel adapter | Power bank
| Medications | Toothbrush | Toothpaste | Deodorant | Sunscreen | Underwear | Socks | T-shirts
(quick-dry) | Long-sleeve tops | Sweater/Fleece | Pants | Shorts | Sleepwear | Light rain jacket
| Warm jacket/coat | Comfortable shoes | Cap/sun hat | Beanie + gloves | Umbrella or rain cover
| Hand warmers | Travel-size bottles | Hiking socks | Quick-dry shirts | Trekking pants | Trail
shoes/boots | Daypack | Ski jacket | Ski pants | Thermal base layers | Ski socks | Goggles |
Swimwear | Flip-flops | Beach towel (microfiber) | Nicer outfit | Laptop + charger
"""


def upgrade():
    with op.batch_alter_table('item', schema=None) as batch_op:
        for name in ('from_rules', 'edited', 'removed'):
            batch_op.add_column(sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()))
    item = sa.table('item', sa.column('name'), sa.column('rule_key'), sa.column('from_rules'))
    names = [n.strip() for n in ' '.join(FIRST_RULES.split()).split(' | ')]
    op.execute(
        item.update().values(from_rules=True).where(sa.or_(item.c.rule_key.isnot(None), item.c.name.in_(names)))
    )


def downgrade():
    op.execute("DELETE FROM item WHERE removed")
    with op.batch_alter_table('item', schema=None) as batch_op:
        for name in ('removed', 'edited', 'from_rules'):
            batch_op.drop_column(name)
