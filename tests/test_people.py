from datetime import date

import pytest

from whattopack.domain.countries import has_other_plugs, is_abroad
from whattopack.domain.engine import RuleEngine
from whattopack.models import Person, Traveller, Trip
from whattopack.services.rules_storage import default_rules

FAMILY = [("An", "adult"), ("Bert", "adult"), ("Cas", "child"), ("Dina", "baby")]


@pytest.fixture
def family(client):
    for name, kind in FAMILY:
        client.post("/people", data={"name": name, "kind": kind})
    return ["1", "2", "3", "4"]


def lists(client, trip_id=1):
    """{traveller name, or None for shared: [item keys]}"""
    found = {}
    for item in client.get(f"/trips/{trip_id}/export").json["items"]:
        found.setdefault(item["traveller"], []).append(item["key"])
    return found


def test_family_trip_gives_a_list_each_and_a_shared_one(client, family, july):
    client.post("/plan", data={"destination": "Gent", "people": family, "stay": "rental", "transport": "car", **july})
    found = lists(client)
    assert set(found) == {None, "An", "Bert", "Cas", "Dina"}
    assert found["An"] == found["Bert"]
    assert "toothpaste" in found[None] and "bed-linen-and-towels-if-not-provided" in found[None]
    assert "driving-licence" in found["An"] and "driving-licence" not in found["Cas"]
    assert "car-seat-or-booster" in found["Cas"] and "car-seat-or-booster" in found["Dina"]
    assert "nappies" in found["Dina"] and "underwear" not in found["Dina"]
    page = client.get("/trips/1").get_data(as_text=True)
    assert "Gedeeld" in page and "Dina (baby)" in page and "Vakantiehuis" in page


def test_only_ticked_people_come_along(client, family, july):
    client.post("/plan", data={"destination": "Gent", "people": ["2"], **july})
    assert set(lists(client)) == {None, "Bert"}
    assert client.post("/plan", data={"destination": "Gent", **july}).location.endswith("/plan")


def test_without_people_there_is_one_adult_list(client, july):
    client.post("/plan", data={"destination": "Gent", **july})
    found = lists(client)
    assert set(found) == {None}
    assert {"toothpaste", "underwear"} <= set(found[None]) and "nappies" not in found[None]


def test_changing_people_leaves_past_trips_alone(client, app, family, july):
    client.post("/plan", data={"destination": "Gent", "people": ["3", "4"], **july})
    before = lists(client)
    client.post("/people/4", data={"name": "Dina", "kind": "child"})
    client.post("/people/3/delete")
    assert lists(client) == before
    client.post("/trips/1/regenerate", data={"replace": "on"})
    assert lists(client) == before
    client.post("/plan", data={"destination": "Gent", "people": ["4"], **july})
    assert "nappies" not in lists(client, 2)["Dina"]
    client.post("/trips/1/delete")
    with app.app_context():
        assert [t.name for t in Traveller.query] == ["Dina"]
        assert Person.query.count() == 3


@pytest.mark.parametrize("data", [{"name": " ", "kind": "adult"}, {"name": "Ed", "kind": "dog"}, {}])
def test_incomplete_people_are_refused(client, app, data):
    client.post("/people", data=data)
    with app.app_context():
        assert Person.query.count() == 0


def test_marking_a_category_packed_stays_on_one_list(client, family, july):
    client.post("/plan", data={"destination": "Gent", "people": family, **july})
    items = client.get("/trips/1/export").json["items"]
    client.post("/trips/1/category/mark_all", data={"category": "Clothing", "traveller_id": "1"})
    packed = [i for i in client.get("/trips/1/export").json["items"] if i["packed"]]
    assert packed and {i["traveller"] for i in packed} == {"An"}
    assert len(packed) == len([i for i in items if i["traveller"] == "An" and i["category"] == "Clothing"])


def test_import_puts_items_back_on_their_list(client, family, july):
    client.post("/plan", data={"destination": "Gent", "people": ["1"], **july})
    client.post("/trips/1/import", json={"items": [
        {"name": "Kite", "traveller": "An"}, {"name": "Ball", "traveller": "Zed"}, {"name": "Net", "traveller": 4},
    ]})
    owners = {i["name"]: i["traveller"] for i in client.get("/trips/1/export").json["items"]}
    assert (owners["Kite"], owners["Ball"], owners["Net"]) == ("An", None, None)


@pytest.mark.parametrize("country, abroad, other_plugs", [
    ("BE", False, False), ("FR", True, False), ("GB", True, True), ("CH", True, True), ("BR", True, True), (None, None, None),
])
def test_abroad_and_plugs_from_belgium(country, abroad, other_plugs):
    assert is_abroad(country, "BE") is abroad
    assert has_other_plugs(country, "BE") is other_plugs


def compute(kinds=("adult", "child", "baby"), days=7, **trip):
    trip = Trip(
        start_date=date(2027, 1, 1), end_date=date(2027, 1, days), laundry_every_n_days=7,
        travellers=[Traveller(name=k, kind=k) for k in kinds], **trip,
    )
    return trip, RuleEngine(default_rules(), "BE").compute(trip)


SAMPLE_TRIPS = {
    "rainy weekend": dict(days=3, temp_profile="mild", precip_mm=12, stay="rental", transport="car", activities="hiking", country_code="BE"),
    "beach": dict(days=10, temp_profile="hot", stay="hotel", transport="plane", carry_on_only=True, activities="beach", country_code="ES"),
    "ski": dict(temp_profile="cold", snowfall_mm=80, stay="rental", transport="car", activities="ski", country_code="AT"),
    "London": dict(days=3, temp_profile="mild", precip_mm=9, stay="hotel", transport="train", activities="citytrip", country_code="GB"),
    "camping": dict(days=14, temp_profile="warm", stay="tent", transport="car", activities="cycling,swimming", country_code="FR"),
    "business": dict(days=2, temp_profile="mild", stay="hotel", transport="train", activities="business", country_code="DE"),
    "diving": dict(days=8, temp_profile="hot", stay="hotel", transport="plane", activities="diving,photography", country_code="EG"),
}


def test_sample_trips_use_every_rule_without_duplicates():
    used = set()
    for name, details in SAMPLE_TRIPS.items():
        _, items = compute(**details)
        names = [(i.traveller.name if i.traveller else None, i.name["en"]) for i in items]
        assert len(names) == len(set(names)), name
        used |= {i.key for i in items}
    assert used == {r["key"] for r in default_rules()["items"]}


def test_quantities_and_conditions():
    trip, items = compute(kinds=("adult",), **SAMPLE_TRIPS["London"])
    shared = {i.key: i.quantity for i in items if i.traveller is None}
    own = {i.key: i.quantity for i in items if i.traveller is trip.travellers[0]}
    assert shared["plug-adapter"] == 2 and "umbrella" in shared
    assert own["underwear"] == 4 and own["socks-cold"] == 4 and own["t-shirts-cold"] == 2
    assert "travel-size-bottles-and-clear-bag" not in shared  # only when flying
    _, dry = compute(temp_profile="mild", precip_mm=13, country_code=None)  # under 2 mm a day
    assert not {"umbrella", "plug-adapter", "health-insurance-card"} & {i.key for i in dry}
