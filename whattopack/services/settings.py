from __future__ import annotations

from flask import g

from ..extensions import db


def weather_is_on() -> bool:
    return g.user.household.weather_on


def set_weather_on(on: bool) -> None:
    g.user.household.weather_on = on
    db.session.commit()
