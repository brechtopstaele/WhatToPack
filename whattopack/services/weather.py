"""Weather for a trip: forecast, else the same dates in a past year, else the season."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

import requests

from ..domain.util import decide_temp_profile, infer_meteorological_season

log = logging.getLogger(__name__)

# Open-Meteo is open source: point these at your own server if you run one.
FORECAST_URL = os.environ.get("OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
ARCHIVE_URL = os.environ.get("OPEN_METEO_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
TIMEOUT = 12
FORECAST_DAYS = 16  # today included
ARCHIVE_DELAY = timedelta(days=7)  # the archive runs a few days behind


@dataclass(frozen=True)
class TripWeather:
    season: str
    temp_profile: str
    source: str  # 'forecast' | 'typical' | 'season'
    avg_temp_c: Optional[float] = None
    precip_mm: Optional[float] = None
    snowfall_mm: Optional[float] = None


def _years_back(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # 29 February
        return d.replace(year=d.year - years, day=28)


def _past_dates(start: date, end: date, today: date) -> Tuple[date, date]:
    """The same dates in the most recent year the archive fully covers."""
    years = 1
    while _years_back(end, years) > today - ARCHIVE_DELAY:
        years += 1
    return _years_back(start, years), _years_back(end, years)


def _total(values: Optional[List[Any]]) -> Optional[float]:
    known = [v for v in values or [] if v is not None]
    return sum(known) if known else None


def _fetch(url: str, lat: float, lon: float, start: date, end: date) -> Optional[Dict[str, Any]]:
    try:
        response = requests.get(
            url,
            params={
                "latitude": lat,
                "longitude": lon,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum",
                "timezone": "auto",
            },
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
        daily = data["daily"]
        days = [
            (high + low) / 2
            for high, low in zip(daily["temperature_2m_max"], daily["temperature_2m_min"])
            if high is not None and low is not None
        ]
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        log.warning("Weather request to %s failed: %s", url, exc)
        return None
    if not days:
        return None
    snowfall = _total(daily.get("snowfall_sum"))
    # Open-Meteo states the unit in each answer; we store millimetres.
    if snowfall is not None and (data.get("daily_units") or {}).get("snowfall_sum", "cm") == "cm":
        snowfall *= 10
    return {
        "avg_temp_c": sum(days) / len(days),
        "precip_mm": _total(daily.get("precipitation_sum")),
        "snowfall_mm": snowfall,
    }


def season_estimate(lat: Optional[float], start: date) -> TripWeather:
    season = infer_meteorological_season(lat, start)
    return TripWeather(season=season, temp_profile=decide_temp_profile(None, season), source="season")


def get_trip_weather(
    lat: Optional[float], lon: Optional[float], start: date, end: date,
    online: bool = True, today: Optional[date] = None,
) -> TripWeather:
    estimate = season_estimate(lat, start)
    if not online or lat is None or lon is None:
        return estimate

    today = today or date.today()
    values, source = None, "forecast"
    if end <= today + timedelta(days=FORECAST_DAYS - 1):
        values = _fetch(FORECAST_URL, lat, lon, start, end)
    if values is None:
        source = "typical"
        values = _fetch(ARCHIVE_URL, lat, lon, *_past_dates(start, end, today))
    if values is None:
        return estimate
    return TripWeather(
        season=estimate.season,
        temp_profile=decide_temp_profile(values["avg_temp_c"], estimate.season),
        source=source,
        **values,
    )
