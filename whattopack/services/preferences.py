"""What someone always or never wants on their list, on every trip."""
from __future__ import annotations

import secrets
from dataclasses import replace
from typing import Any, List, Optional

from ..domain.engine import PackingItem
from ..extensions import db
from ..i18n import localized
from ..models import Item, Person, Preference, Traveller, Trip
from .rules_storage import item_names

ALWAYS, NEVER = "always", "never"
OWN_KEY = "own-"  # start of the keys of things no rule knows


def can_have(traveller: Optional[Traveller]) -> bool:
    """The shared list, and people who are still in the household."""
    return traveller is None or traveller.person_id is not None


def _for_list(household_id: int, person_id: Optional[int]):
    return Preference.query.filter_by(household_id=household_id, person_id=person_id)


def preference_name(preference: Preference) -> str:
    return localized(item_names().get(preference.rule_key, preference.name))


def preferences_of(household_id: int, person: Optional[Person]) -> List[Preference]:
    return _for_list(household_id, person.id if person else None).order_by(Preference.id).all()


def current(item: Item) -> Optional[Preference]:
    if not item.rule_key or not can_have(item.traveller):
        return None
    person_id = item.traveller.person_id if item.traveller else None
    return _for_list(item.trip.household_id, person_id).filter_by(rule_key=item.rule_key).first()


def add_always(household_id: int, person_id: Optional[int], name: str, category: str, quantity: int,
               rule_key: Optional[str] = None) -> Preference:
    preference = Preference(
        household_id=household_id, person_id=person_id, kind=ALWAYS,
        rule_key=rule_key or f"{OWN_KEY}{secrets.token_hex(8)}", name=name, category=category, quantity=quantity,
    )
    db.session.add(preference)
    return preference


def always(item: Item) -> None:
    known = current(item)
    if known and known.kind == ALWAYS:
        return
    forget(item)
    person_id = item.traveller.person_id if item.traveller else None
    preference = add_always(
        item.trip.household_id, person_id, item.name, item.category or "Misc", item.quantity, item.rule_key,
    )
    preference.own_quantity = item.edited
    item.rule_key = preference.rule_key
    item.from_rules = True


def never(item: Item) -> None:
    forget(item)
    if item.rule_key and not item.rule_key.startswith(OWN_KEY):
        db.session.add(Preference(
            household_id=item.trip.household_id, person_id=item.traveller.person_id if item.traveller else None,
            kind=NEVER, rule_key=item.rule_key, name=item.name, category=item.category or "Misc",
            quantity=item.quantity,
        ))
    item.removed = True


def forget(item: Item) -> None:
    preference = current(item)
    if preference:
        db.session.delete(preference)
        if item.rule_key.startswith(OWN_KEY):  # no rule asks for it, so it is again something typed by hand
            item.rule_key, item.from_rules = None, False


def apply_preferences(trip: Trip, computed: List[PackingItem]) -> List[PackingItem]:
    names: dict[str, Any] = item_names()
    result = list(computed)
    for traveller in [None, *trip.travellers]:
        if not can_have(traveller):
            continue
        for preference in _for_list(trip.household_id, traveller.person_id if traveller else None):
            def same(item, key=preference.rule_key, owner=traveller):
                return item.traveller is owner and item.key == key
            if preference.kind == NEVER:
                result = [i for i in result if not same(i)]
            elif any(same(i) for i in result):
                if preference.own_quantity:
                    result = [replace(i, quantity=preference.quantity) if same(i) else i for i in result]
            else:
                result.append(PackingItem(
                    preference.rule_key, names.get(preference.rule_key, preference.name), preference.category,
                    preference.quantity, traveller,
                ))
    return result
