"""Run WhatToPack with a demo family and made-up weather, for trying things in a browser.

    python .claude/skills/whattopack/scripts/demo_server.py [--port 5055] [--forecast 8] [--last-year 24]

Sign in as "An" with the password "demo password". Everything lives in a temporary folder that is
removed when the server stops, so real data in `instance` is never touched.
"""
import argparse
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from flask_migrate import upgrade  # noqa: E402

from whattopack import create_app  # noqa: E402
from whattopack.services import places, weather  # noqa: E402

PLACES = {
    "gent": ("Gent", 51.05, 3.72, "België", "BE"),
    "benidorm": ("Benidorm", 38.54, -0.13, "Spanje", "ES"),
    "innsbruck": ("Innsbruck", 47.27, 11.39, "Oostenrijk", "AT"),
    "london": ("London", 51.51, -0.13, "Verenigd Koninkrijk", "GB"),
}


class Answer:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def fake_open_meteo(forecast, last_year):
    def get(url, params=None, timeout=None):
        if url == places.SEARCH_URL:
            typed = params["name"].casefold()
            return Answer({"results": [
                {"name": name, "latitude": lat, "longitude": lon, "country": country, "country_code": code}
                for key, (name, lat, lon, country, code) in PLACES.items() if key.startswith(typed.split(",")[0])
            ]})
        average = forecast if url == weather.FORECAST_URL else last_year
        return Answer({
            "daily": {
                "temperature_2m_max": [average + 4], "temperature_2m_min": [average - 4],
                "precipitation_sum": [3], "snowfall_sum": [0],
            },
            "daily_units": {"snowfall_sum": "cm"},
        })
    return get


def add_demo_family(app):
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    client.post("/setup", data={"name": "An", "password": "demo password"})
    for name, kind in (("An", "adult"), ("Bert", "adult"), ("Cas", "teen"), ("Dina", "baby")):
        client.post("/people", data={"name": name, "kind": kind})
    for name, place, days_away, activity in (("Weekend", "Gent", 5, "citytrip"), ("Zomer", "Benidorm", 120, "beach")):
        start = date.today() + timedelta(days=days_away)
        response = client.post("/plan", data={
            "name": name, "destination": place, "start_date": start, "end_date": start + timedelta(days=4),
            "people": ["1", "2", "3", "4"], "stay": "hotel", "transport": "car", "activities": [activity],
        })
        assert response.status_code == 302, response.get_data(as_text=True)
    app.config["WTF_CSRF_ENABLED"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=5055)
    parser.add_argument("--forecast", type=float, default=8, help="average °C for trips that are close")
    parser.add_argument("--last-year", type=float, default=24, help="average °C for trips further away")
    options = parser.parse_args()
    requests.get = fake_open_meteo(options.forecast, options.last_year)
    with tempfile.TemporaryDirectory() as folder:
        database = f"sqlite:///{Path(folder) / 'demo.sqlite'}"
        app = create_app({"SQLALCHEMY_DATABASE_URI": database}, instance_path=folder)
        with app.app_context():
            upgrade()
        add_demo_family(app)
        app.run(port=options.port)


if __name__ == "__main__":
    main()
