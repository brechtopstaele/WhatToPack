from datetime import date

import pytest

from whattopack.domain.engine import RuleEngine, cond_pass
from whattopack.models import Trip
from whattopack.services import weather

TODAY = date(2027, 3, 1)


def answer(unit="cm"):
    return {
        "daily_units": {"snowfall_sum": unit},
        "daily": {"temperature_2m_max": [4, None], "temperature_2m_min": [0, 1],
                  "precipitation_sum": [3, 2], "snowfall_sum": [1.5, None]},
    }


def get(start, end, **kwargs):
    return weather.get_trip_weather(47, 11, start, end, today=TODAY, **kwargs)


def test_forecast_within_sixteen_days(fake_get):
    calls = fake_get({weather.FORECAST_URL: answer()})
    result = get(date(2027, 3, 14), date(2027, 3, 16))
    assert (result.source, result.avg_temp_c, result.temp_profile) == ("forecast", 2, "cold")
    assert (result.precip_mm, result.snowfall_mm) == (5, 15)  # 1.5 cm is 15 mm
    assert calls[0][1]["start_date"] == "2027-03-14"


def test_snowfall_unit_comes_from_the_answer(fake_get):
    fake_get({weather.FORECAST_URL: answer(unit="mm")})
    assert get(date(2027, 3, 2), date(2027, 3, 3)).snowfall_mm == 1.5


@pytest.mark.parametrize("start, end, past", [
    (date(2027, 3, 16), date(2027, 3, 17), ("2026-03-16", "2026-03-17")),
    (date(2027, 12, 28), date(2028, 1, 4), ("2026-12-28", "2027-01-04")),
    (date(2028, 2, 27), date(2028, 2, 29), ("2026-02-27", "2026-02-28")),
])
def test_later_trips_use_the_last_known_year(fake_get, start, end, past):
    calls = fake_get({weather.ARCHIVE_URL: answer()})
    assert get(start, end).source == "typical"
    (url, params), = calls
    assert (params["start_date"], params["end_date"]) == past


def test_refused_forecast_falls_back(fake_get):
    fake_get({weather.FORECAST_URL: 429, weather.ARCHIVE_URL: answer()})
    assert get(date(2027, 3, 2), date(2027, 3, 3)).source == "typical"
    fake_get({weather.FORECAST_URL: 429, weather.ARCHIVE_URL: 429})
    result = get(date(2027, 7, 2), date(2027, 7, 3))
    assert (result.source, result.temp_profile, result.snowfall_mm) == ("season", "warm", None)


def test_weather_off_makes_no_requests(fake_get):
    calls = fake_get({})
    assert get(date(2027, 1, 2), date(2027, 1, 3), online=False).temp_profile == "cold"
    assert calls == []


@pytest.mark.parametrize("condition", ["avg_temp_c_lt", "avg_temp_c_ge", "precip_mm_gt", "snowfall_mm_gt"])
def test_unknown_weather_never_matches(condition):
    assert not cond_pass({condition: -50}, {"avg_temp_c": None, "precip_mm": None, "snowfall_mm": None})


@pytest.mark.parametrize("calc", ["precip_mm / 2", "3 if precip_mm > 5 else 1"])
def test_formula_with_unknown_weather_gives_one(calc):
    trip = Trip(start_date=TODAY, end_date=TODAY, laundry_every_n_days=3)
    rules = {"items": [{"name": "Towel", "category": "Misc", "conditions": {"always": True}, "quantity": {"calc": calc}}]}
    assert [i.quantity for i in RuleEngine(rules, "BE").compute(trip)] == [1]
