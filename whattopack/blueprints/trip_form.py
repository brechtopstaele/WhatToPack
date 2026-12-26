"""Reads the trip form, for a new trip and for changing one."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional, Set

from flask_babel import gettext as _

from ..access import my_people
from ..i18n import ACTIVITIES, STAYS, TRANSPORTS
from ..models import Traveller, Trip
from ..services.trip_weather import UnknownPlace, look_up

DEFAULT_LAUNDRY_DAYS = 7
MAX_TRIP_DAYS = 366


class FormError(ValueError):
    """Something the user has to correct; the message is meant for them."""


def to_int(value, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _to_coordinate(value, limit: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and abs(number) <= limit else None


@dataclass
class PersonChoice:
    value: str
    name: str
    kind: str
    person_id: Optional[int]
    traveller: Optional[Traveller]


def people_choices(trip: Optional[Trip] = None) -> List[PersonChoice]:
    """Everyone who can be ticked, including travellers who were removed from People since."""
    travellers = list(trip.travellers) if trip else []
    by_person = {t.person_id: t for t in travellers if t.person_id}
    choices = [
        PersonChoice(str(p.id), p.name, p.kind, p.id, by_person.get(p.id))
        for p in my_people()
    ]
    choices += [PersonChoice(f"t{t.id}", t.name, t.kind, None, t) for t in travellers if not t.person_id]
    return choices


@dataclass
class TripValues:
    """What the form shows: as text, so a refused form keeps what was typed."""
    name: str = ""
    destination: str = ""
    destination_lat: str = ""
    destination_lon: str = ""
    destination_country: str = ""
    start_date: str = ""
    end_date: str = ""
    stay: str = "hotel"
    transport: str = "car"
    carry_on_only: bool = False
    laundry_every_n_days: str = str(DEFAULT_LAUNDRY_DAYS)
    activities: Set[str] = field(default_factory=set)
    people: Set[str] = field(default_factory=set)
    copy_from: str = ""
    unknown_place: str = ""  # the destination was not found; sending the same one again accepts it

    @classmethod
    def for_new_trip(cls) -> "TripValues":
        return cls(people={c.value for c in people_choices()})

    @classmethod
    def from_trip(cls, trip: Trip) -> "TripValues":
        def text(value) -> str:
            return "" if value is None else str(value)
        return cls(
            name=text(trip.name), destination=trip.destination,
            destination_lat=text(trip.latitude), destination_lon=text(trip.longitude),
            destination_country=text(trip.country_code),
            start_date=trip.start_date.isoformat(), end_date=trip.end_date.isoformat(),
            stay=trip.stay or "hotel", transport=trip.transport or "car",
            carry_on_only=bool(trip.carry_on_only), laundry_every_n_days=text(trip.laundry_every_n_days),
            activities=set((trip.activities or "").split(",")),
            people={c.value for c in people_choices(trip) if c.traveller},
        )

    @classmethod
    def copy_of(cls, trip: Trip) -> "TripValues":
        values = cls.from_trip(trip)
        values.start_date = values.end_date = ""
        values.copy_from = str(trip.id)
        values.people = {c.value for c in people_choices(trip) if c.traveller and c.person_id}
        return values

    @classmethod
    def from_form(cls, form) -> "TripValues":
        fields = (
            "name", "destination", "destination_lat", "destination_lon", "destination_country",
            "start_date", "end_date", "stay", "transport", "laundry_every_n_days", "copy_from", "unknown_place",
        )
        return cls(
            **{f: form.get(f, "").strip() for f in fields},
            carry_on_only=bool(form.get("carry_on_only")),
            activities=set(form.getlist("activities")), people=set(form.getlist("people")),
        )

    def _dates(self):
        if not self.destination or not self.start_date or not self.end_date:
            raise FormError(_("Destination and both dates are required."))
        try:
            start: date = datetime.strptime(self.start_date, "%Y-%m-%d").date()
            end: date = datetime.strptime(self.end_date, "%Y-%m-%d").date()
        except ValueError:
            raise FormError(_("These dates are not valid.")) from None
        if start.year < 2000:
            raise FormError(_("These dates are not valid."))
        if end < start:
            raise FormError(_("The end date must be after the start date."))
        if (end - start).days >= MAX_TRIP_DAYS:
            raise FormError(_("A trip can be at most one year long."))
        return start, end

    def find_place(self, trip: Optional[Trip] = None) -> None:
        """Look up a destination that was typed without picking a suggestion."""
        self._dates()  # first the mistakes that need no search
        if _to_coordinate(self.destination_lat, 90) is not None and _to_coordinate(self.destination_lon, 180) is not None:
            return
        accepted = self.destination in (self.unknown_place, trip.destination if trip else None)
        try:
            place = look_up(self.destination)
        except UnknownPlace:
            if accepted:
                return
            self.unknown_place = self.destination
            raise FormError(_(
                "“%(place)s” was not found. Check the spelling or pick a suggestion. To use it anyway, "
                "send the form again: the list then has no real weather and nothing for travel abroad.",
                place=self.destination,
            )) from None
        if place:
            self.destination = place["label"]
            self.destination_lat, self.destination_lon = str(place["lat"]), str(place["lon"])
            self.destination_country = place["country"]

    def apply_to(self, trip: Trip) -> None:
        """Fill the trip, or raise FormError before anything was changed."""
        start, end = self._dates()
        choices = people_choices(trip)
        ticked = [c for c in choices if c.value in self.people]
        if choices and not ticked:
            raise FormError(_("Tick at least one person."))

        destination = self.destination[:140]
        lat = _to_coordinate(self.destination_lat, 90)
        lon = _to_coordinate(self.destination_lon, 180)
        country = self.destination_country.upper()
        if lat is None or lon is None:
            lat, lon, country = None, None, ""

        # A name that came from the destination follows the destination.
        name = self.name[:140]
        if trip.destination and trip.destination != destination and name == trip.destination.split(",")[0]:
            name = ""
        trip.name = name or destination.split(",")[0]
        trip.destination = destination
        trip.latitude, trip.longitude = lat, lon
        trip.country_code = country if len(country) == 2 and country.isalpha() else None
        trip.start_date, trip.end_date = start, end
        trip.stay = self.stay if self.stay in STAYS else None
        trip.transport = self.transport if self.transport in TRANSPORTS else None
        trip.carry_on_only = self.carry_on_only and trip.transport == "plane"  # hidden otherwise
        trip.laundry_every_n_days = to_int(self.laundry_every_n_days, DEFAULT_LAUNDRY_DAYS, 1, MAX_TRIP_DAYS)
        trip.activities = ",".join(a for a in ACTIVITIES if a in self.activities)

        staying = {c.traveller for c in ticked if c.traveller}
        for traveller in [t for t in trip.travellers if t not in staying]:
            for item in [i for i in trip.items if i.traveller is traveller]:
                trip.items.remove(item)
            trip.travellers.remove(traveller)
        for choice in ticked:
            if choice.traveller:
                choice.traveller.name, choice.traveller.kind = choice.name, choice.kind
            else:
                trip.travellers.append(Traveller(person_id=choice.person_id, name=choice.name, kind=choice.kind))
