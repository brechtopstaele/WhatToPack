"""Languages, and display names for the values the app stores."""
from __future__ import annotations

from flask import Flask, session
from flask_babel import Babel, format_date, get_locale, lazy_gettext as _l

LANGUAGES = {"nl": "Nederlands", "en": "English"}
DEFAULT_LANGUAGE = "nl"

ACTIVITIES = {
    "ski": _l("Skiing"),
    "hiking": _l("Hiking"),
    "citytrip": _l("City trip"),
    "beach": _l("Beach"),
    "swimming": _l("Swimming"),
    "cycling": _l("Cycling"),
    "business": _l("Business"),
    "photography": _l("Photography"),
    "diving": _l("Diving"),
}
PERSON_KINDS = {
    "adult": _l("Adult"),
    "teen": _l("Teenager"),
    "child": _l("Child"),
    "baby": _l("Baby"),
}
STAYS = {
    "hotel": _l("Hotel"),
    "rental": _l("Holiday home"),
    "tent": _l("Tent"),
    "family": _l("With family or friends"),
}
TRANSPORTS = {
    "car": _l("Car"),
    "plane": _l("Plane"),
    "train": _l("Train"),
}
SEASONS = {
    "winter": _l("Winter"),
    "spring": _l("Spring"),
    "summer": _l("Summer"),
    "autumn": _l("Autumn"),
    "tropical": _l("Tropical"),
}
TEMPERATURES = {
    "cold": _l("Cold"),
    "mild": _l("Mild"),
    "warm": _l("Warm"),
    "hot": _l("Hot"),
}
# 'open-meteo', 'heuristic' and 'none' are values stored by earlier versions.
WEATHER_SOURCES = {
    "forecast": _l("Forecast"),
    "typical": _l("Typical weather (last year)"),
    "season": _l("Season estimate"),
    "open-meteo": _l("Forecast"),
    "heuristic": _l("Season estimate"),
    "none": _l("Season estimate"),
}


def current_language() -> str:
    return session.get("language", DEFAULT_LANGUAGE)


def localized(value) -> str:
    """Pick the current language from {"nl": ..., "en": ...}; plain strings pass through."""
    if isinstance(value, dict):
        lang = str(get_locale())
        return value.get(lang) or value.get(DEFAULT_LANGUAGE) or next(iter(value.values()), "")
    return value


def init_i18n(app: Flask) -> None:
    Babel(app, default_locale=DEFAULT_LANGUAGE, locale_selector=current_language)
    app.jinja_env.filters["date"] = lambda d: format_date(d, "medium")

    @app.context_processor
    def inject_labels():
        return {
            "languages": LANGUAGES,
            "language": current_language(),
            "person_kinds": PERSON_KINDS,
            "stay_names": STAYS,
            "transport_names": TRANSPORTS,
            "season_names": SEASONS,
            "temperature_names": TEMPERATURES,
            "weather_source_names": WEATHER_SOURCES,
        }
