import io
import json

import pytest

from conftest import sign_up
from whattopack.models import Item, Trip
from whattopack.services import places, weather

GENT = {"results": [{"name": "Gent", "latitude": 51.05, "longitude": 3.72, "admin1": "Vlaams Gewest", "country": "België", "country_code": "BE"}]}


def daily(high, low, rain=0, snow=0, unit="cm"):
    return {
        "daily_units": {"snowfall_sum": unit},
        "daily": {
            "temperature_2m_max": [high, high], "temperature_2m_min": [low, low],
            "precipitation_sum": [rain, rain], "snowfall_sum": [snow, None],
        },
    }


def items_of(client, trip_id=1):
    return {i["key"]: i for i in client.get(f"/trips/{trip_id}/export").json["items"]}


def import_rules(client, content):
    if not isinstance(content, bytes):
        content = json.dumps(content).encode()
    return client.post("/rules/import", data={"file": (io.BytesIO(content), "rules.json")}, follow_redirects=True)


def rule(**changes):
    return {"items": [{"name": "Kite", "category": "Beach", "conditions": {"always": True}, "quantity": {"calc": "1"}, **changes}]}


@pytest.mark.parametrize("path", ["/", "/trips", "/plan", "/rules", "/rules/export"])
def test_pages_open(client, path):
    assert client.get(path, follow_redirects=True).status_code == 200


# Planning

def test_offline_july_trip_gets_summer_clothes(client, july):
    client.post("/settings/weather")  # off
    response = client.post("/plan", data={"destination": "Gent", "activities": "hiking", **july}, follow_redirects=True)
    items = items_of(client)
    assert "t-shirts-warm" in items and "shorts-skirts-or-dresses" in items
    assert "hat-gloves-and-scarf" not in items and "warm-sweater-or-fleece" not in items
    page = response.get_data(as_text=True)
    assert "Zomer" in page and "Schatting op basis van het seizoen" in page


def test_weather_services_down_still_gives_a_list(client, app, july):
    client.post("/plan", data={"destination": "Gent", **july})
    assert items_of(client)
    with app.app_context():
        assert Trip.query.one().weather_source == "season"


def test_typed_destination_is_looked_up_and_uses_last_year(client, app, fake_get, july):
    calls = fake_get({places.SEARCH_URL: GENT, weather.ARCHIVE_URL: daily(9, 5, rain=9)})
    client.post("/plan", data={"destination": "Gent, België", **july})
    assert [url for url, _ in calls] == [places.SEARCH_URL, weather.ARCHIVE_URL]
    with app.app_context():
        trip = Trip.query.one()
        assert (trip.name, trip.latitude, trip.temp_profile, trip.weather_source) == ("Gent", 51.05, "mild", "typical")
    assert "umbrella" in items_of(client)


def test_chosen_destination_is_not_looked_up_again(client, fake_get, july):
    calls = fake_get({weather.ARCHIVE_URL: daily(30, 22)})
    client.post("/plan", data={"destination": "Sydney", "destination_lat": "-33.9", "destination_lon": "151.2", **july})
    assert [url for url, _ in calls] == [weather.ARCHIVE_URL]
    assert client.get("/trips/1/export").json["trip"]["season"] == "winter"


@pytest.mark.parametrize("changes", [
    {"laundry_every_n_days": "x"}, {"laundry_every_n_days": "-4"},
    {"destination_lat": "nan", "destination_lon": "5"}, {"destination_lat": "north"},
    {"activities": "<script>"},
])
def test_odd_values_do_not_break_planning(client, july, changes):
    assert client.post("/plan", data={"destination": "Gent", **july, **changes}).location.endswith("/trips/1")


@pytest.mark.parametrize("changes", [
    {"destination": ""}, {"start_date": ""}, {"end_date": "2020-01-01"}, {"start_date": "soon"}, {"start_date": "0001-01-01", "end_date": "0001-01-03"}, {"end_date": "9999-01-01"},
])
def test_incomplete_trips_are_refused(client, app, july, changes):
    response = client.post("/plan", data={"destination": "Gent", **july, **changes})
    assert response.status_code == 400
    with app.app_context():
        assert Trip.query.count() == 0


def test_refresh_keeps_known_weather_when_service_is_down(client, app, fake_get, july):
    fake_get({places.SEARCH_URL: GENT, weather.ARCHIVE_URL: daily(30, 20)})
    client.post("/plan", data={"destination": "Gent", **july})
    fake_get({})
    client.post("/trips/1/weather")
    with app.app_context():
        assert Trip.query.one().avg_temp_c == 25
    fake_get({weather.ARCHIVE_URL: daily(12, 8)})
    client.post("/trips/1/weather")
    with app.app_context():
        assert Trip.query.one().avg_temp_c == 10


# Places

def test_place_search(client, fake_get):
    calls = fake_get({places.SEARCH_URL: GENT})
    expected = [{"name": "Gent", "label": "Gent, Vlaams Gewest, België", "lat": 51.05, "lon": 3.72, "country": "BE"}]
    assert client.get("/api/places?q=Gen").json == {"places": expected}
    assert client.get("/api/places?q=gen").json == {"places": expected}
    assert len(calls) == 1 and calls[0][1]["language"] == "nl"
    assert client.get("/api/places?q=G").json == {"places": []}


def test_place_search_unavailable(client):
    assert client.get("/api/places?q=Gent").status_code == 503


# Rules

def test_own_rules_and_reset(client, july):
    page = import_rules(client, rule()).get_data(as_text=True)
    assert "eigen regels (1)" in page
    client.post("/plan", data={"destination": "Gent", **july})
    assert [i["name"] for i in client.get("/trips/1/export").json["items"]] == ["Kite"]
    assert "standaardregels (106)" in client.post("/rules/reset", follow_redirects=True).get_data(as_text=True)


@pytest.mark.parametrize("content, message", [
    (b"{oops", "geen geldig JSON-bestand"),
    ([], "geen lijst"),
    ({"items": []}, "bevat geen regels"),
    (rule(name=""), "Regel 1: de naam"),
    (rule(conditions={}), "Regel 1 (Kite): de voorwaarden"),
    (rule(conditions={"moon": "full"}), "onbekende voorwaarde"),
    (rule(conditions={"any": [{"days_ge": "3"}]}), "days_ge"),
    (rule(conditions={"stay_in": ["castle"]}), "stay_in"),
    (rule(conditions={"rainy": 1}), "rainy"),
    (rule(**{"for": "everyone"}), "'for'"),
    (rule(**{"for": ["adult", "dog"]}), "'for'"),
    (rule(quantity={"calc": "ceil("}), "kan niet berekend worden"),
    (rule(quantity={"calc": "days / 0"}), "kan niet berekend worden"),
    (rule(quantity={"calc": "'a' * 9999999999"}), "kan niet berekend worden"),
    (rule(quantity={"calc": "__import__('os')"}), "kan niet berekend worden"),
])
def test_faulty_rules_are_refused(client, content, message):
    import html
    import_rules(client, rule())
    page = html.unescape(import_rules(client, content).get_data(as_text=True))
    assert "niet gewijzigd" in page and message in page
    assert client.get("/rules/export").json["items"][0]["name"] == "Kite"


@pytest.mark.parametrize("content", ['{"rules_version": "1.0", "items": []}', "{broken"])
def test_empty_or_broken_rules_file_falls_back_to_defaults(app, tmp_path, content):
    (tmp_path / "instance" / "rules.json").write_text(content)
    assert len(sign_up(app).get("/rules/export").json["items"]) == 106


# Lists

def test_item_names_follow_the_language(client, july):
    client.post("/plan", data={"destination": "Gent", **july})
    assert "Tandenborstel" in client.get("/trips/1").get_data(as_text=True)
    client.post("/settings/language", data={"language": "en"})
    page = client.get("/trips/1").get_data(as_text=True)
    assert "Toothbrush" in page and "Tandenborstel" not in page
    assert client.post("/settings/language", data={"language": "xx"}).status_code == 400


def test_list_export_and_import(client, app, july):
    client.post("/plan", data={"destination": "Gent", **july})
    exported = client.get("/trips/1/export").json
    count = len(exported["items"])
    assert client.post("/trips/1/import", json=exported).json == {"ok": True, "added": count}
    odd = {"items": [{"name": "Kite", "qty": "x"}, {"name": 5}, "text", {"name": " "}]}
    assert client.post("/trips/1/import", json=odd).json["added"] == 1
    assert client.post("/trips/1/import", json=[1]).status_code == 400
    with app.app_context():
        assert Item.query.count() == 2 * count + 1


def test_item_buttons_and_regenerate(client, july):
    client.post("/plan", data={"destination": "Gent", **july})
    count = len(client.get("/trips/1/export").json["items"])
    assert client.post("/api/items/1/toggle").json["progress"] == {"packed": 1, "total": count}
    assert client.post("/api/items/1/qty", json={"delta": 10**30}).json["quantity"] == 999
    assert client.post("/api/items/1/delete").json["progress"]["total"] == count - 1
    client.post("/trips/1/regenerate", data={})
    assert len(client.get("/trips/1/export").json["items"]) == count - 1  # deleted stays deleted
