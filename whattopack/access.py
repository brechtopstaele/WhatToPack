"""Finds the trips, items and people of the household that is signed in.

Views use these instead of Trip.query and the like, so another household's data
answers with "not found".
"""
from __future__ import annotations

from typing import Optional

from flask import g

from .models import Item, Person, Trip


def my_trips():
    return Trip.query.filter_by(household_id=g.user.household_id)


def get_trip(trip_id: int) -> Trip:
    return my_trips().filter_by(id=trip_id).first_or_404()


def get_item(item_id: int, removed: bool = False) -> Item:
    return (
        Item.query.filter_by(id=item_id, removed=removed)
        .join(Trip).filter(Trip.household_id == g.user.household_id)
        .first_or_404()
    )


def my_people():
    return Person.query.filter_by(household_id=g.user.household_id).order_by(Person.id)


def get_person(person_id: int) -> Person:
    return my_people().filter_by(id=person_id).first_or_404()


def own_person() -> Optional[Person]:
    """Who the signed-in account is on a trip: as chosen, or else the person with the same name."""
    people = my_people().all()
    chosen = next((p for p in people if p.id == g.user.person_id), None)
    return chosen or next((p for p in people if p.name.strip().casefold() == g.user.name_key), None)
