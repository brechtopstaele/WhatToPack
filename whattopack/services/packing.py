"""Keeps a trip's lists in step with the rules without undoing what people changed."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set

from flask import current_app

from ..domain.engine import MADE_UP_KEY, RuleEngine
from ..extensions import db
from ..i18n import localized
from ..models import Item, Traveller, Trip
from .preferences import apply_preferences
from .rules_storage import load_rules


def visible_items(trip_id: int):
    """The items people see; deleted rule items stay in the table so they do not come back."""
    return Item.query.filter_by(trip_id=trip_id, removed=False)


def progress(trip_id: int) -> dict:
    items = visible_items(trip_id)
    return {"packed": items.filter_by(packed=True).count(), "total": items.count()}


def structure(trip: Trip) -> str:
    """Changes when the trip page has to be loaded again: anything but ticks and quantities."""
    parts = [trip.name, trip.destination, trip.start_date, trip.end_date, trip.weather_source, trip.avg_temp_c, trip.homeward, trip.changes]
    parts += [(t.id, t.name, t.kind) for t in trip.travellers]
    parts += [(i.id, i.traveller_id, i.category, i.name, i.rule_key, i.last_minute) for i in visible_items(trip.id).order_by(Item.id)]
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def _identity(traveller: Optional[Traveller], key: Optional[str], name: str):
    return traveller, key or name


def _by_name(trip: Trip, traveller: Optional[Traveller], name: str, known: Set[str]) -> List[Item]:
    return [
        i for i in trip.items
        if i.from_rules and i.traveller is traveller and i.name == name
        and (not i.rule_key or i.rule_key.startswith(MADE_UP_KEY)) and i.rule_key not in known
    ]


def sync_items(trip: Trip) -> List[Dict[str, Any]]:
    """Add what the rules now ask for and drop what they no longer ask for. Returns what changed.

    Left alone: items added or edited by hand, packed items, changed quantities,
    and items that were deleted (they stay deleted).
    """
    present = defaultdict(list)
    for item in trip.items:
        present[_identity(item.traveller, item.rule_key, item.name)].append(item)
    wanted = set()
    changes: List[Dict[str, Any]] = []

    def note(change: str, item: Item) -> None:
        changes.append({
            "change": change, "key": item.rule_key, "name": item.name, "quantity": item.quantity,
            "list": item.traveller.name if item.traveller else None,
        })

    from_rules = RuleEngine(load_rules(), current_app.config["HOME_COUNTRY"]).compute(trip)
    computed_items = apply_preferences(trip, from_rules)
    known_keys = {c.key for c in computed_items if c.key}
    for computed in computed_items:
        name = localized(computed.name)
        identity = _identity(computed.traveller, computed.key, name)
        if identity not in present and computed.key and computed.key.startswith(MADE_UP_KEY):
            # Made before the rule had this key: recognise it by name.
            for earlier in _by_name(trip, computed.traveller, name, known_keys):
                present[_identity(earlier.traveller, earlier.rule_key, earlier.name)].remove(earlier)
                earlier.rule_key = computed.key
                present[identity].append(earlier)
        wanted.add(identity)
        if identity not in present:
            item = Item(
                traveller=computed.traveller, rule_key=computed.key, name=name, category=computed.category,
                quantity=computed.quantity, packed=False, from_rules=True, edited=False, removed=False,
                last_minute=computed.last_minute,
            )
            trip.items.append(item)
            note("added", item)
            continue
        for item in present[identity]:
            if item.from_rules and not item.removed and not item.packed:
                item.category = computed.category
                if not item.edited:
                    item.last_minute = computed.last_minute
                    if item.quantity != computed.quantity:
                        item.quantity = computed.quantity
                        note("quantity", item)

    for identity, items in present.items():
        for item in items:
            if item.from_rules and identity not in wanted and not (item.packed or item.edited or item.removed):
                note("removed", item)
                trip.items.remove(item)
    return changes


def record_changes(trip: Trip, changes: List[Dict[str, Any]]) -> None:
    """Add to what the trip page tells about updates since someone last read it."""
    known = {(c["list"], c["key"] or c["name"]): c for c in json.loads(trip.changes or "[]")}
    for change in changes:
        identity = (change["list"], change["key"] or change["name"])
        earlier = known.pop(identity, None)
        kinds = (earlier["change"] if earlier else None, change["change"])
        if kinds in (("added", "removed"), ("removed", "added")):
            continue  # back to how it was
        if kinds == ("added", "quantity"):
            change = {**change, "change": "added"}
        known[identity] = change
    trip.changes = json.dumps(list(known.values()), ensure_ascii=False) if known else None


def copy_changes(source: Trip, trip: Trip) -> None:
    """Take over what was changed by hand on an earlier trip, for the people who come along again."""
    travellers = {t.person_id: t for t in trip.travellers if t.person_id}
    for item in source.items:
        by_hand = not item.from_rules and not item.removed
        if not (by_hand or item.edited or (item.from_rules and item.removed)):
            continue
        traveller = travellers.get(item.traveller.person_id) if item.traveller else None
        if item.traveller and not traveller:
            continue
        trip.items.append(Item(
            traveller=traveller, rule_key=item.rule_key, name=item.name, category=item.category,
            quantity=item.quantity, packed=False, last_minute=item.last_minute,
            from_rules=item.from_rules, edited=item.edited, removed=item.removed,
        ))


def edit_item(item: Item, name: str, shown_name: str, category: str, quantity: int,
              traveller: Optional[Traveller], last_minute: bool) -> None:
    """Change an item by hand. From then on the rules leave it alone."""
    renamed = name != shown_name
    if item.from_rules and (renamed or traveller is not item.traveller or category != item.category):
        # Remember that the original was replaced, so the rules do not add it again.
        db.session.add(Item(
            trip_id=item.trip_id, traveller=item.traveller, rule_key=item.rule_key, name=item.name,
            category=item.category, quantity=item.quantity, packed=False,
            from_rules=True, edited=False, removed=True,
        ))
        item.from_rules = False
    if renamed:
        item.rule_key = None
        item.name = name
    if quantity != item.quantity or last_minute != item.last_minute:
        item.edited = True
    item.category, item.quantity, item.traveller = category, quantity, traveller
    item.last_minute = last_minute
