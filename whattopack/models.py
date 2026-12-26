from __future__ import annotations

import secrets
from .extensions import db

class Household(db.Model):
    """The people who share trips. Everything below belongs to one household."""
    __tablename__ = "household"

    id = db.Column(db.Integer, primary_key=True)
    rules = db.Column(db.Text)  # own rules as JSON; empty: the default rules
    weather_on = db.Column(db.Boolean, nullable=False, default=True)


class User(db.Model):
    """An account to sign in with; not the same as a Person on a trip."""
    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True)
    household_id = db.Column(db.Integer, db.ForeignKey("household.id"), nullable=False, index=True)
    household = db.relationship("Household")
    name = db.Column(db.String(60), nullable=False)
    name_key = db.Column(db.String(120), nullable=False, unique=True)  # name without capitals, to sign in with
    password_hash = db.Column(db.String(255), nullable=False)
    session_key = db.Column(db.String(32), nullable=False)  # a new one signs out every device
    language = db.Column(db.String(5), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)  # manages the household
    person_id = db.Column(db.Integer, db.ForeignKey("person.id"))  # whose list opens first
    is_owner = db.Column(db.Boolean, nullable=False, default=False)  # also invites other households


class AccountLink(db.Model):
    """A single-use link to join a household or, with a user, to choose a new password.

    Without a household it starts a new one.
    """
    __tablename__ = "account_link"

    id = db.Column(db.Integer, primary_key=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    household_id = db.Column(db.Integer, db.ForeignKey("household.id"))
    household = db.relationship("Household")
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    user = db.relationship("User")
    expires_at = db.Column(db.DateTime, nullable=False)  # UTC


class LoginAttempt(db.Model):
    """A recent wrong password, see services/login_limit.py"""
    __tablename__ = "login_attempt"

    id = db.Column(db.Integer, primary_key=True)
    bucket = db.Column(db.String(64), nullable=False, index=True)
    at = db.Column(db.DateTime, nullable=False)  # UTC


class Person(db.Model):
    """Someone who can be ticked when planning a trip."""
    __tablename__ = "person"

    id = db.Column(db.Integer, primary_key=True)
    # Empty only for what was made before there were accounts, until the first account claims it.
    household_id = db.Column(db.Integer, db.ForeignKey("household.id"), index=True)
    name = db.Column(db.String(60), nullable=False)
    kind = db.Column(db.String(10), nullable=False, default="adult")  # see i18n.PERSON_KINDS


class Preference(db.Model):
    """Something that always or never belongs on someone's list, see services/preferences.py"""
    __tablename__ = "preference"

    id = db.Column(db.Integer, primary_key=True)
    household_id = db.Column(db.Integer, db.ForeignKey("household.id"), nullable=False, index=True)
    person_id = db.Column(db.Integer, db.ForeignKey("person.id"))  # empty: the shared list
    kind = db.Column(db.String(10), nullable=False)  # always | never
    rule_key = db.Column(db.String(80), nullable=False)  # of a rule, or "own-..." for something else
    name = db.Column(db.String(180), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    own_quantity = db.Column(db.Boolean, nullable=False, default=False)  # also when a rule says otherwise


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
    household_id = db.Column(db.Integer, db.ForeignKey("household.id"), index=True)  # as in Person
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

    weather_checked_at = db.Column(db.DateTime)  # UTC
    changes = db.Column(db.Text)  # JSON: what an update did to the lists, until someone has read it
    uid = db.Column(db.String(16), nullable=False, default=lambda: secrets.token_hex(8))  # ids can be used again
    homeward = db.Column(db.Boolean, nullable=False, default=False)  # packing to go home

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

    last_minute = db.Column(db.Boolean, nullable=False, default=False)  # pack it on the day itself

    # How the item relates to the rules, see services/packing.py
    from_rules = db.Column(db.Boolean, nullable=False, default=False)  # else added or changed by hand
    edited = db.Column(db.Boolean, nullable=False, default=False)      # quantity or last_minute set by hand
    removed = db.Column(db.Boolean, nullable=False, default=False)     # deleted; stays away
