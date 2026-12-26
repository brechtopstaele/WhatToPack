"""Where a trip goes and what weather it gets, including later updates."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import or_

from ..extensions import db
from ..i18n import current_language
from ..models import Trip
from .packing import record_changes, sync_items
from .places import PlaceSearchError, search_places
from .settings import weather_is_on
from .weather import FORECAST_DAYS, get_trip_weather

CHECK_EVERY = timedelta(hours=6)


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UnknownPlace(Exception):
    """The place search works, but does not know this name."""


def look_up(destination: str) -> Optional[Dict[str, Any]]:
    """The place, or None when the search is unavailable. Raises UnknownPlace."""
    try:
        places = search_places(destination, current_language())
    except PlaceSearchError:
        return None
    if not places:
        raise UnknownPlace(destination)
    return places[0]


def _locate(trip: Trip) -> None:
    """Try again for a trip that was made while the place search was unavailable."""
    if trip.latitude is not None and trip.longitude is not None:
        return
    try:
        place = look_up(trip.destination)
    except UnknownPlace:
        return
    if place:
        trip.latitude, trip.longitude = place["lat"], place["lon"]
        trip.country_code = place["country"] or None
        trip.destination = place["label"][:140]


def set_weather(trip: Trip) -> None:
    weather = get_trip_weather(
        trip.latitude, trip.longitude, trip.start_date, trip.end_date, online=weather_is_on(),
    )
    trip.season = weather.season
    trip.temp_profile = weather.temp_profile
    trip.avg_temp_c = weather.avg_temp_c
    trip.precip_mm = weather.precip_mm
    trip.snowfall_mm = weather.snowfall_mm
    trip.weather_source = weather.source
    trip.weather_checked_at = now()


def renew(trip: Trip) -> bool:
    """Fetch the weather again and update the lists. False: nothing better was available."""
    before = {
        name: getattr(trip, name)
        for name in ("season", "temp_profile", "avg_temp_c", "precip_mm", "snowfall_mm", "weather_source")
    }
    _locate(trip)
    set_weather(trip)
    better = trip.avg_temp_c is not None and not (
        before["weather_source"] == "forecast" and trip.weather_source != "forecast"
    )
    if not better and before["avg_temp_c"] is not None:
        for name, value in before.items():  # keep what we had rather than replace it with a guess
            setattr(trip, name, value)
    record_changes(trip, sync_items(trip))
    db.session.commit()
    return better


def is_due(trip: Trip, today: Optional[date] = None) -> bool:
    """Whether newer weather may exist for a trip that has not started yet."""
    today = today or date.today()
    if trip.start_date < today or not weather_is_on():
        return False
    if trip.weather_checked_at and now() - trip.weather_checked_at < CHECK_EVERY:
        return False
    in_reach = trip.end_date <= today + timedelta(days=FORECAST_DAYS - 1)
    return in_reach or trip.weather_source not in ("forecast", "typical")


def renew_if_due(trip: Trip) -> bool:
    """Runs from the trip page. Only the first of several open pages does the work."""
    if not is_due(trip):
        return False
    claimed = Trip.query.filter(
        Trip.id == trip.id,
        or_(Trip.weather_checked_at.is_(None), Trip.weather_checked_at <= now() - CHECK_EVERY),
    ).update({Trip.weather_checked_at: now()}, synchronize_session=False)
    db.session.commit()
    return bool(claimed) and renew(trip)
