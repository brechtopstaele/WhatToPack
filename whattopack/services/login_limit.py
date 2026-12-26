"""Slows down password guessing: a limited number of wrong passwords per name and per address."""
from __future__ import annotations

import hashlib
import ipaddress
from datetime import timedelta
from typing import List, Optional

from ..extensions import db
from ..models import LoginAttempt
from .accounts import now

WINDOW_MINUTES = 15
MAX_ATTEMPTS = 20


def _bucket(kind: str, value: str) -> str:
    # Hashed: people sometimes type their password in the name field.
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()


def _buckets(name: str, address: Optional[str]) -> List[str]:
    buckets = [_bucket("name", name.strip().casefold())]
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return buckets
    if not ip.is_loopback:  # without a real address everyone would share one limit
        # One connection usually has a whole /64 of IPv6 addresses.
        network = ipaddress.ip_network((ip, 64 if ip.version == 6 else 32), strict=False)
        buckets.append(_bucket("address", str(network)))
    return buckets


def start_attempt(name: str, address: Optional[str]) -> Optional[List[int]]:
    """Count an attempt, before the password is checked. None: too many, refuse it."""
    LoginAttempt.query.filter(LoginAttempt.at < now() - timedelta(minutes=WINDOW_MINUTES)).delete()
    buckets = _buckets(name, address)
    if any(LoginAttempt.query.filter_by(bucket=b).count() >= MAX_ATTEMPTS for b in buckets):
        db.session.commit()
        return None
    attempts = [LoginAttempt(bucket=b, at=now()) for b in buckets]
    db.session.add_all(attempts)
    db.session.commit()
    return [a.id for a in attempts]


def forgive(attempt: List[int]) -> None:
    """The password was right: do not count it."""
    LoginAttempt.query.filter(LoginAttempt.id.in_(attempt)).delete()
    db.session.commit()
