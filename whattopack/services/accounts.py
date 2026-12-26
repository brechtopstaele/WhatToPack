"""Accounts, passwords and the single-use links that create or recover them."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from flask import current_app
from flask_babel import gettext as _
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db
from ..models import AccountLink, Household, Person, Preference, Trip, User
from .earlier_files import read_earlier_files

LINK_DAYS = 7
MIN_PASSWORD = 10
MAX_PASSWORD = 200
# Checked when the name is unknown, so a wrong name takes as long as a wrong password.
_NO_ONE = generate_password_hash(secrets.token_hex(16))


class AccountError(ValueError):
    """Something the user has to correct; the message is meant for them."""


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def find_user(name: str) -> Optional[User]:
    return User.query.filter_by(name_key=name.strip().casefold()).first()


def check_login(name: str, password: str) -> Optional[User]:
    user = find_user(name)
    matches = check_password_hash(user.password_hash if user else _NO_ONE, password[:MAX_PASSWORD + 1])
    return user if user and matches else None


def set_password(user: User, password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(_("Use at least %(count)s characters for the password.", count=MIN_PASSWORD))
    if len(password) > MAX_PASSWORD:
        raise AccountError(_("This password is too long."))
    user.password_hash = generate_password_hash(password)
    user.session_key = secrets.token_hex(16)  # signs out every other device


def _new_user(household: Household, name: str, password: str, language: str, **roles: bool) -> User:
    name = name.strip()
    if not name:
        raise AccountError(_("Fill in a name."))
    if len(name) > 60:
        raise AccountError(_("This name is too long."))
    if find_user(name):
        raise AccountError(_("This name is already taken."))
    user = User(name=name, name_key=name.casefold(), language=language, **roles)
    set_password(user, password)
    user.household = household
    db.session.add(user)
    return user


def needs_setup() -> bool:
    return db.session.query(func.count(User.id)).scalar() == 0


def create_first_account(name: str, password: str, language: str) -> User:
    """The first account runs the household, which gets everything made before there were accounts."""
    household = Household(**read_earlier_files(current_app.instance_path))
    user = _new_user(household, name, password, language, is_admin=True, is_owner=True)
    db.session.flush()
    for model in (Trip, Person):
        model.query.filter_by(household_id=None).update({model.household_id: household.id})
    db.session.commit()
    return user


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_link(household_id: Optional[int], user: Optional[User] = None) -> str:
    """A token to join the household (None: start a new one), or to choose a new password for `user`."""
    AccountLink.query.filter(AccountLink.expires_at < now()).delete()
    if user:
        AccountLink.query.filter_by(user_id=user.id).delete()  # only the newest link works
    token = secrets.token_urlsafe(24)
    db.session.add(AccountLink(
        token_hash=_hash(token), household_id=household_id, user_id=user.id if user else None,
        expires_at=now() + timedelta(days=LINK_DAYS),
    ))
    db.session.commit()
    return token


def find_link(token: str) -> Optional[AccountLink]:
    return AccountLink.query.filter(AccountLink.token_hash == _hash(token), AccountLink.expires_at >= now()).first()


def use_link(link: AccountLink, name: str, password: str, language: str) -> User:
    if link.user:
        user = link.user
        set_password(user, password)
    elif link.household:
        user = _new_user(link.household, name, password, language, is_admin=False)
    else:
        user = _new_user(Household(), name, password, language, is_admin=True)
    if not AccountLink.query.filter_by(id=link.id).delete():
        db.session.rollback()
        raise AccountError(_("This link was already used."))
    db.session.commit()
    return user


def remove_user(user: User) -> None:
    AccountLink.query.filter_by(user_id=user.id).delete()
    db.session.delete(user)
    db.session.commit()


def remove_household(household: Household) -> None:
    """Remove a household with everything in it."""
    for trip in Trip.query.filter_by(household_id=household.id):
        db.session.delete(trip)  # with its lists
    db.session.flush()
    for model in (Preference, AccountLink, User, Person):
        model.query.filter_by(household_id=household.id).delete()
    db.session.delete(household)
    db.session.commit()
