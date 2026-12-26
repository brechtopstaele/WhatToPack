"""Keeps a trip's lists in step with the rules without undoing what people changed."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Optional

from flask import current_app

from ..domain.engine import RuleEngine
from ..extensions import db
from ..i18n import localized
from ..models import Item, Traveller, Trip
from .rules_storage import load_rules


def visible_items(trip_id: int):
    """The items people see; deleted rule items stay in the table so they do not come back."""
    return Item.query.filter_by(trip_id=trip_id, removed=False)


def progress(trip_id: int) -> dict:
    items = visible_items(trip_id)
    return {"packed": items.filter_by(packed=True).count(), "total": items.count()}


def structure(trip: Trip) -> str:
    """Changes when the trip page has to be loaded again: anything but ticks and quantities."""
    parts = [trip.name, trip.destination, trip.start_date, trip.end_date, trip.weather_source, trip.avg_temp_c]
    parts += [(t.id, t.name, t.kind) for t in trip.travellers]
    parts += [(i.id, i.traveller_id, i.category, i.name, i.rule_key) for i in visible_items(trip.id).order_by(Item.id)]
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def _identity(traveller: Optional[Traveller], key: Optional[str], name: str):
    return traveller, key or name


def sync_items(trip: Trip) -> None:
    """Add what the rules now ask for and drop what they no longer ask for.

    Left alone: items added or edited by hand, packed items, changed quantities,
    and items that were deleted (they stay deleted).
    """
    present = defaultdict(list)
    for item in trip.items:
        present[_identity(item.traveller, item.rule_key, item.name)].append(item)
    wanted = set()
    for computed in RuleEngine(load_rules(), current_app.config["HOME_COUNTRY"]).compute(trip):
        name = localized(computed.name)
        identity = _identity(computed.traveller, computed.key, name)
        wanted.add(identity)
        if identity not in present:
            trip.items.append(Item(
                traveller=computed.traveller, rule_key=computed.key, name=name, category=computed.category,
                quantity=computed.quantity, packed=False, from_rules=True, edited=False, removed=False,
            ))
            continue
        for item in present[identity]:
            if item.from_rules and not item.removed and not item.packed:
                item.category = computed.category
                if not item.edited:
                    item.quantity = computed.quantity

    for identity, items in present.items():
        for item in items:
            if item.from_rules and identity not in wanted and not (item.packed or item.edited or item.removed):
                trip.items.remove(item)


def remove_item(item: Item) -> None:
    if item.from_rules:
        item.removed = True
    else:
        db.session.delete(item)


def edit_item(item: Item, name: str, shown_name: str, category: str, quantity: int, traveller: Optional[Traveller]) -> None:
    """Change an item by hand. From then on the rules leave it alone."""
    renamed = name != shown_name
    if renamed or traveller is not item.traveller:
        if item.from_rules:
            # Remember that the original was replaced, so the rules do not add it again.
            db.session.add(Item(
                trip_id=item.trip_id, traveller=item.traveller, rule_key=item.rule_key, name=item.name,
                category=item.category, quantity=item.quantity, packed=False,
                from_rules=True, edited=False, removed=True,
            ))
        item.from_rules = False
    elif category != item.category:
        item.from_rules = False
    if renamed:
        item.rule_key = None
        item.name = name
    if quantity != item.quantity:
        item.edited = True
    item.category, item.quantity, item.traveller = category, quantity, traveller
