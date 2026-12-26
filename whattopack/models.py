from __future__ import annotations
from .extensions import db

class Person(db.Model):
    """Someone who can be ticked when planning a trip."""
    __tablename__ = "person"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    kind = db.Column(db.String(10), nullable=False, default="adult")  # see i18n.PERSON_KINDS


class Traveller(db.Model):
    """A person as they were when the trip was planned.

    A copy, so renaming, growing up or deleting a person leaves past trips alone.
    """
    __tablename__ = "traveller"

    id = db.Column(db.Integer, primary_key=True)
    trip_id = db.Column(db.Integer, db.ForeignKey("trip.id"), nullable=False, index=True)
    person_id = db.Column(db.Integer, db.ForeignKey("person.id"))
    name = db.Column(db.String(60), nullable=False)
    kind = db.Column(db.String(10), nullable=False)


class Trip(db.Model):
    __tablename__ = "trip"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140))
    destination = db.Column(db.String(140), nullable=False)

    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)

    # Inferred fields
    season = db.Column(db.String(20))          # winter/spring/summer/autumn/tropical
    temp_profile = db.Column(db.String(20))    # cold/mild/warm/hot
    avg_temp_c = db.Column(db.Float)
    precip_mm = db.Column(db.Float)
    snowfall_mm = db.Column(db.Float)
    weather_source = db.Column(db.String(40))  # see i18n.WEATHER_SOURCES

    # Preferences
    laundry_every_n_days = db.Column(db.Integer, default=3)
    carry_on_only = db.Column(db.Boolean, default=True)
    activities = db.Column(db.String(240), default="")  # comma-separated

    stay = db.Column(db.String(20))        # see i18n.STAYS
    transport = db.Column(db.String(20))   # see i18n.TRANSPORTS

    # Optional geocoded
    country_code = db.Column(db.String(2))
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)

    travellers = db.relationship("Traveller", backref="trip", cascade="all, delete-orphan", lazy=True,
                                 order_by="Traveller.id")
    items = db.relationship("Item", backref="trip", cascade="all, delete-orphan", lazy=True)


class Item(db.Model):
    __tablename__ = "item"

    id = db.Column(db.Integer, primary_key=True)
    trip_id = db.Column(db.Integer, db.ForeignKey("trip.id"), nullable=False, index=True)
    # Whose list this is on; empty for the shared list.
    traveller_id = db.Column(db.Integer, db.ForeignKey("traveller.id"), index=True)
    traveller = db.relationship("Traveller")
    # Key of the rule that produced this item; its name then follows the reader's language.
    rule_key = db.Column(db.String(80))
    name = db.Column(db.String(180), nullable=False)
    category = db.Column(db.String(80), default="Misc", index=True)
    quantity = db.Column(db.Integer, default=1)
    packed = db.Column(db.Boolean, default=False, index=True)

    # How the item relates to the rules, see services/packing.py
    from_rules = db.Column(db.Boolean, nullable=False, default=False)  # else added or changed by hand
    edited = db.Column(db.Boolean, nullable=False, default=False)      # quantity set by hand
    removed = db.Column(db.Boolean, nullable=False, default=False)     # deleted; stays away
