"""Undo, own preferences, copies, automatic weather, last-minute items and changing rules in the app."""
import re
from datetime import date, datetime, timedelta

import pytest

from conftest import PASSWORD, sign_up
from test_app import GENT, daily
from test_changes import find, item_id, items, save, trip  # noqa: F401 (trip is a fixture)
from whattopack.domain.validation import validate_rules
from whattopack.models import Item, Preference, Trip
from whattopack.services import places, trip_weather, weather
from whattopack.services.rule_form import _calc, _conditions, values_of
from whattopack.services.rules_storage import default_rules


def page(client, url="/trips/1"):
    return client.get(url).get_data(as_text=True)


def soon(days=3):
    start = date.today() + timedelta(days=5)
    return {"start_date": start.isoformat(), "end_date": (start + timedelta(days=days)).isoformat()}


# Trip page

def test_your_own_list_opens_first(client, trip):
    opened = r'id="list-(\d)" data-list="\d" open'
    assert re.findall(opened, page(client)) == ["1"]  # nobody is called Ann: the shared list
    client.post("/account/person", data={"person_id": "2"})
    assert re.findall(opened, page(client)) == ["3"]
    client.post("/people/2/delete")
    client.post("/people/1", data={"name": "ann", "kind": "adult"})
    assert re.findall(opened, page(client)) == ["2"]  # the same name as the account


def test_ticking_several_items_can_be_undone(client, app, trip):
    ids = [item_id(app, "underwear", "An"), item_id(app, "socks-warm", "An")]
    client.post(f"/api/items/{ids[0]}/toggle")
    answer = client.post("/api/trips/1/packed", json={"ids": ids + [9999], "packed": True}).json
    assert answer["changed"] == [ids[1]] and answer["progress"]["packed"] == 2
    client.post("/api/trips/1/packed", json={"ids": answer["changed"], "packed": False})
    assert [i["key"] for i in items(client) if i["packed"]] == ["underwear"]


@pytest.mark.parametrize("data", [None, [], {}, {"ids": 3, "packed": True}, {"ids": ["1"], "packed": True}, {"ids": [1]}])
def test_faulty_ticks_are_refused(client, trip, data):
    assert client.post("/api/trips/1/packed", json=data).status_code == 400


def test_a_deleted_item_can_be_restored(client, app, trip):
    client.post("/trips/1/items", data={"name": "Kite", "category": "Misc"})
    with app.app_context():
        kite = Item.query.filter_by(name="Kite").one().id
    for id_ in (kite, item_id(app, "toothpaste")):
        before = client.get("/trips/1/export").json
        client.post(f"/api/items/{id_}/delete")
        assert client.post(f"/api/items/{id_}/restore").json["ok"]
        assert client.get("/trips/1/export").json == before
        assert client.post(f"/api/items/{id_}/restore").status_code == 404  # not deleted


def test_last_minute_items_are_a_group_of_their_own(client, app, trip):
    assert find(client, "toothbrush", "An")["last_minute"] and not find(client, "socks-warm", "An")["last_minute"]
    assert "Op het laatste moment" in page(client)
    save(client, item_id(app, "socks-warm", "An"), name="Sokken", quantity=8, traveller_id=1, last_minute="1")
    client.post("/trips/1/regenerate")
    assert find(client, "socks-warm", "An")["last_minute"]


def test_packing_to_go_home(client, app, trip):
    assert "Inpakken voor de terugreis" not in page(client)  # not left yet
    with app.app_context():
        from whattopack.extensions import db
        Trip.query.one().start_date = date.today()
        db.session.commit()
    client.post(f"/api/items/{item_id(app, 'house-keys')}/toggle")
    assert "Inpakken voor de terugreis" in page(client)
    count = len(items(client))
    client.post("/trips/1/homeward")
    assert len(items(client)) == count and not any(i["packed"] for i in items(client))
    assert "terugreis" in page(client) and "Inpakken voor de terugreis" not in page(client)


def test_trips_are_ordered_by_date_and_past_ones_folded(client):
    today = date.today()
    for name, start in (("Later", 90), ("Past", -30), ("Soon", 9), ("Now", -1), ("Long ago", -400)):
        day = today + timedelta(days=start)
        client.post("/plan", data={"destination": "Gent", "name": name, "start_date": day, "end_date": day + timedelta(days=3)})
    assert re.findall(r"<h3><a[^>]*>([^<]+)</a>", page(client, "/trips")) == ["Now", "Soon", "Later", "Past", "Long ago"]
    assert "Voorbije reizen (2)" in page(client, "/trips")


# Destination

def test_an_unknown_destination_is_reported_first(client, app, fake_get, july):
    fake_get({places.SEARCH_URL: {}, weather.ARCHIVE_URL: daily(9, 5)})
    data = {"destination": "Xqzzvrk", **july}
    refused = client.post("/plan", data=data)
    assert refused.status_code == 400 and "is niet gevonden" in refused.get_data(as_text=True)
    assert 'name="unknown_place" value="Xqzzvrk"' in refused.get_data(as_text=True)
    assert client.post("/plan", data={**data, "destination": "Other", "unknown_place": "Xqzzvrk"}).status_code == 400
    assert client.post("/plan", data={**data, "unknown_place": "Xqzzvrk"}).status_code == 302
    assert "niet gevonden op de kaart" in page(client)
    assert client.post("/trips/1/edit", data=data).status_code == 302  # accepted before


def test_place_search_that_is_down_does_not_block_a_trip(client, july):
    assert client.post("/plan", data={"destination": "Gent", **july}).status_code == 302


# Weather

@pytest.fixture
def later(monkeypatch):
    def move(hours):
        monkeypatch.setattr(trip_weather, "now", lambda: datetime.utcnow() + timedelta(hours=hours))
    return move


def source(app):
    with app.app_context():
        return Trip.query.one().weather_source


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_weather_is_renewed_when_the_trip_is_close(client, app, fake_get, later):
    fake_get({places.SEARCH_URL: GENT, weather.ARCHIVE_URL: daily(30, 24)})
    client.post("/plan", data={"destination": "Gent", **soon()})
    assert source(app) == "typical" and '"weatherDue": false' in page(client)
    calls = fake_get({weather.FORECAST_URL: daily(4, 0)})
    assert not client.post("/api/trips/1/weather").json["changed"] and not calls  # just checked

    later(7)
    assert '"weatherDue": true' in page(client)
    assert client.post("/api/trips/1/weather").json["changed"] and source(app) == "forecast"
    assert "De lijsten zijn gewijzigd" in page(client) and "Winterjas" in page(client)
    client.post("/trips/1/changes/read")
    assert "De lijsten zijn gewijzigd" not in page(client)

    later(14)  # the forecast fails: keep the last one rather than last year's weather
    fake_get({weather.ARCHIVE_URL: daily(30, 24)})
    assert not client.post("/api/trips/1/weather").json["changed"] and source(app) == "forecast"


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_weather_is_left_alone_when_that_is_pointless(client, app, fake_get, later, july):
    fake_get({places.SEARCH_URL: GENT, weather.ARCHIVE_URL: daily(30, 24)})
    client.post("/plan", data={"destination": "Gent", **july})  # too far away for a forecast
    client.post("/plan", data={"destination": "Gent", **soon()})
    client.post("/settings/weather")  # off
    later(100)
    calls = fake_get({})
    client.post("/api/trips/2/weather")
    client.post("/settings/weather")
    client.post("/api/trips/1/weather")
    assert not calls


def test_changes_that_cancel_out_are_not_shown(client, trip):
    client.post("/trips/1/edit", data={**trip, "activities": ["hiking", "beach"]})
    assert "Strand- of zwemhanddoek" in page(client).split('class="progress"')[0]
    client.post("/trips/1/edit", data=trip)
    assert "De lijsten zijn gewijzigd" not in page(client)


# Preferences

def test_never_counts_for_one_person_on_every_trip(client, app, trip):
    client.post(f"/items/{item_id(app, 'razor', 'An')}/preference", data={"kind": "never"})
    client.post("/trips/1/regenerate")
    client.post("/plan", data=trip)
    for number in (1, 2):
        keys = {(i["traveller"], i["key"]) for i in client.get(f"/trips/{number}/export").json["items"]}
        assert ("An", "razor") not in keys and ("Bert", "razor") in keys
    assert "Scheergerief" in page(client, "/people")
    client.post("/people/preferences/1/delete")
    client.post("/plan", data=trip)
    assert "razor" in {i["key"] for i in client.get("/trips/3/export").json["items"] if i["traveller"] == "An"}


def test_never_right_after_deleting(client, app, trip):
    id_ = item_id(app, "toothpaste")
    client.post(f"/api/items/{id_}/delete")
    assert client.post(f"/api/items/{id_}/never").json["ok"]
    client.post("/plan", data=trip)
    assert "toothpaste" not in {i["key"] for i in client.get("/trips/2/export").json["items"]}


def test_always_adds_something_of_your_own(client, app, trip):
    client.post("/trips/1/items", data={"name": "Contactlenzen", "quantity": "3", "traveller_id": "1", "always": "1"})
    client.post("/people/preferences", data={"name": "Kaartspel", "category": "Misc"})  # shared
    client.post("/trips/1/regenerate")
    client.post("/plan", data=trip)
    for number in (1, 2):
        found = [(i["traveller"], i["name"], i["qty"]) for i in client.get(f"/trips/{number}/export").json["items"]]
        assert found.count(("An", "Contactlenzen", 3)) == 1 and found.count((None, "Kaartspel", 1)) == 1
        assert ("Bert", "Contactlenzen", 3) not in found


def test_always_for_something_the_rules_only_give_sometimes(client, app, trip):
    client.post("/trips/1/edit", data={**trip, "activities": ["swimming"]})
    id_ = item_id(app, "swimwear", "An")
    client.post(f"/items/{id_}/preference", data={"kind": "always"})
    client.post(f"/items/{id_}/preference", data={"kind": "always"})  # twice is once
    client.post("/trips/1/edit", data=trip)
    assert find(client, "swimwear", "An") and not find(client, "swimwear", "Bert")
    client.post(f"/items/{id_}/preference", data={"kind": ""})
    client.post("/trips/1/regenerate")
    assert not find(client, "swimwear", "An")


def test_preferences_disappear_with_the_person_and_stay_in_the_household(client, app, trip):
    client.post("/people/preferences", data={"name": "Bril", "person_id": "1"})
    client.post("/people/preferences", data={"name": "Vlag"})
    link = re.search(r"/join/[^\"]+", client.post("/account/households").get_data(as_text=True))[0]
    friend = app.test_client()
    friend.post(link, data={"name": "Zoë", "password": PASSWORD})
    assert "Vlag" not in page(friend, "/people")
    assert friend.post("/people/preferences/2/delete").status_code == 404
    assert friend.post("/people/preferences", data={"name": "x", "person_id": "1"}).status_code == 404
    assert friend.post("/account/person", data={"person_id": "1"}).status_code == 404
    client.post("/people/1/delete")
    with app.app_context():
        assert [p.name for p in Preference.query] == ["Vlag"]
    friend.post("/people/preferences", data={"name": "Z"})
    assert client.post("/account/households/2/remove").status_code == 302
    with app.app_context():
        assert Preference.query.count() == 1


# Copy

def test_copying_a_trip_takes_your_changes_along(client, app, trip, july):
    client.post("/trips/1/items", data={"name": "Kite", "traveller_id": "2"})
    client.post(f"/api/items/{item_id(app, 'socks-warm', 'An')}/qty", json={"delta": 5})
    client.post(f"/api/items/{item_id(app, 'toothpaste')}/delete")
    client.post(f"/api/items/{item_id(app, 'house-keys')}/toggle")
    form = page(client, "/plan?copy=1")
    assert 'value="Gent"' in form and 'name="copy_from" value="1"' in form and july["start_date"] not in form

    client.post("/plan", data={**trip, "copy_from": "1"})
    def summary(number):
        return sorted((str(i["traveller"]), i["name"], i["qty"]) for i in client.get(f"/trips/{number}/export").json["items"])
    assert summary(1) == summary(2)
    assert not any(i["packed"] for i in client.get("/trips/2/export").json["items"])
    client.post("/plan", data={**trip, "people": ["1"], "copy_from": "1"})
    assert not any(row[1] == "Kite" for row in summary(3))  # Bert stays home


def test_someone_elses_trip_cannot_be_copied(client, app, trip, july):
    client.post("/trips/1/items", data={"name": "Secret"})
    link = re.search(r"/join/[^\"]+", client.post("/account/households").get_data(as_text=True))[0]
    friend = app.test_client()
    friend.post(link, data={"name": "Zoë", "password": PASSWORD})
    assert friend.get("/plan?copy=1").status_code == 404
    friend.post("/plan", data={"destination": "Gent", "copy_from": "1", **july})
    assert "Secret" not in page(friend, "/trips/2")


# Teenagers

def test_teenagers_get_neither_armbands_nor_a_driving_licence(client, july):
    client.post("/people", data={"name": "Tim", "kind": "teen"})
    client.post("/plan", data={"destination": "Gent", "people": ["1"], "transport": "car", "activities": ["swimming"], **july})
    keys = {i["key"] for i in items(client) if i["traveller"]}
    assert {"underwear", "phone-and-charger", "deodorant", "swimwear"} <= keys
    assert not keys & {"swimming-armbands", "car-seat-or-booster", "driving-licence"}


def test_own_rules_without_teenagers_treat_them_as_children(client, july):
    import io, json
    rule = {"name": "Kite", "category": "Misc", "for": ["child"], "conditions": {"always": True}}
    client.post("/rules/import", data={"file": (io.BytesIO(json.dumps({"items": [rule]}).encode()), "r.json")})
    client.post("/people", data={"name": "Tim", "kind": "teen"})
    client.post("/plan", data={"destination": "Gent", "people": ["1"], **july})
    assert [(i["name"], i["traveller"]) for i in items(client)] == [("Kite", "Tim")]


# Changing rules in the app

def test_the_form_keeps_every_default_rule_as_it_is():
    for rule in default_rules()["items"]:
        values = values_of(rule)
        assert not values["advanced"], rule["key"]
        assert _conditions(values) == rule["conditions"] and _calc(values) == rule["quantity"]["calc"], rule["key"]


NEW_RULE = {
    "name_nl": "Vlieger", "name_en": "Kite", "category": "Misc", "for": ["child"], "amount": "second", "number": "1",
    "activity_in": ["beach"], "rainy": "1", "match": "any",
}


def rule_with(client, name):
    return next(r for r in client.get("/rules/export").json["items"] if name in (r["name"], *(r["name"] if isinstance(r["name"], str) else r["name"].values())))


def test_adding_changing_and_deleting_a_rule(client):
    assert client.post("/rules/new", data=NEW_RULE).status_code == 302
    rule = rule_with(client, "Kite")
    assert rule["conditions"] == {"any": [{"activity_in": ["beach"]}, {"rainy": True}]}
    assert rule["quantity"] == {"calc": "ceil(cycle / 2) + 1"} and rule["for"] == ["child"]
    assert "Vlieger" in page(client, "/rules") and "eigen regels (107)" in page(client, "/rules")

    client.post(f"/rules/edit/{rule['key']}", data={**NEW_RULE, "match": "all", "for": [], "days_ge": "4", "last_minute": "1"})
    changed = rule_with(client, "Kite")
    assert changed["key"] == rule["key"] and changed["for"] == "shared" and changed["last_minute"]
    assert changed["conditions"] == {"activity_in": ["beach"], "rainy": True, "days_ge": 4}
    client.post(f"/rules/delete/{rule['key']}")
    assert "Vlieger" not in page(client, "/rules")
    validate_rules(client.get("/rules/export").json)


@pytest.mark.parametrize("change", [
    {"name_nl": " "}, {"category": "Nope"}, {"amount": "formula", "formula": "import os"}, {"advanced": "{"},
    {"advanced": '{"unknown": 1}'}, {"amount": "formula", "formula": ""},
])
def test_a_faulty_rule_is_refused_and_nothing_changes(client, change):
    before = client.get("/rules/export").json
    assert client.post("/rules/new", data={**NEW_RULE, **change}).status_code == 400
    assert client.get("/rules/export").json == before


def test_conditions_the_form_cannot_show_are_kept(client):
    advanced = '{"not": {"activity_in": ["beach"]}}'
    client.post("/rules/new", data={**NEW_RULE, "advanced": advanced})
    rule = rule_with(client, "Kite")
    form = page(client, f"/rules/edit/{rule['key']}")
    assert "&#34;not&#34;" in form
    assert client.get("/rules/edit/nope").status_code == client.post("/rules/edit/nope").status_code == 404


# On the phone

def test_what_the_phone_needs_is_there_without_signing_in(app):
    visitor = app.test_client()
    for url in ("/sw.js", "/static/manifest.webmanifest", "/static/icons/icon-192.png", "/static/icons/icon-180.png"):
        assert visitor.get(url).status_code == 200, url
    assert "caches?.delete" in page(visitor, "/setup")
    signed_in = sign_up(app)
    assert "serviceWorker" in page(signed_in, "/trips")


# Found while checking the code

def own_rules(client, *rules):
    import io, json
    data = {"items": [{"category": "Mine", "conditions": {"always": True}, **r} for r in rules]}
    client.post("/rules/import", data={"file": (io.BytesIO(json.dumps(data).encode()), "r.json")})


def change_items(app, change):
    from whattopack.extensions import db
    with app.app_context():
        change({i.name: i for i in Item.query})
        db.session.commit()


def test_items_from_rules_without_keys_are_recognised(client, app, july):
    """Rules without a key got one later; their items were stored with a name only."""
    own_rules(client, {"name": "Ball"}, {"name": "Net"}, {"name": "Fish"})
    client.post("/plan", data={"destination": "Gent", **july})

    def as_before(found):
        for item in found.values():
            item.rule_key = None
        found["Ball"].packed = found["Net"].removed = True
    change_items(app, as_before)
    for _ in range(2):
        client.post("/trips/1/regenerate")
        assert [(i["name"], i["packed"]) for i in items(client)] == [("Ball", True), ("Fish", False)]


def test_rules_without_keys_and_the_same_name(client, july):
    own_rules(
        client, {"name": "Sock", "quantity": {"calc": "2"}},
        {"name": "Sock", "quantity": {"calc": "3"}, "conditions": {"days_ge": 2}},
        {"name": "Sock", "category": "Other"},
    )
    client.post("/plan", data={"destination": "Gent", **july})
    for _ in range(2):
        assert [(i["category"], i["qty"]) for i in items(client)] == [("Mine", 5), ("Other", 1)]
        client.post("/trips/1/regenerate")
    client.post("/trips/1/edit", data={"destination": "Gent", "start_date": july["start_date"], "end_date": july["start_date"]})
    assert [(i["category"], i["qty"]) for i in items(client)] == [("Mine", 2), ("Other", 1)]


def test_own_categories_can_be_kept_and_chosen(client):
    own_rules(client, {"name": "Ball"})
    key = client.get("/rules/export").json["items"][0]["key"]
    assert '<option value="Mine" selected>' in page(client, f"/rules/edit/{key}")


def test_always_remembers_a_quantity_you_chose(client, app, trip):
    id_ = item_id(app, "razor", "An")
    client.post(f"/api/items/{id_}/qty", json={"delta": 4})
    client.post(f"/items/{id_}/preference", data={"kind": "always"})
    client.post(f"/items/{item_id(app, 'socks-warm', 'An')}/preference", data={"kind": "always"})  # the rule's quantity
    start = trip["start_date"]
    client.post("/plan", data={**trip, "end_date": start})
    found = {(i["traveller"], i["key"]): i["qty"] for i in client.get("/trips/2/export").json["items"]}
    assert found["An", "razor"] == 5 and found["Bert", "razor"] == 1
    assert found["An", "socks-warm"] == found["Bert", "socks-warm"]


def test_no_longer_always_keeps_what_you_typed_on_this_trip(client, app, trip):
    client.post("/trips/1/items", data={"name": "Kite", "always": "1"})
    with app.app_context():
        id_ = Item.query.filter_by(name="Kite").one().id
    client.post(f"/items/{id_}/preference", data={"kind": ""})
    client.post("/trips/1/regenerate")
    assert [i["name"] for i in items(client)].count("Kite") == 1


@pytest.mark.parametrize("url", ["/trips/{}", "/items/{}", "/plan?copy={}"])
def test_absurd_numbers_are_just_not_found(client, url):
    assert client.get(url.format("9" * 25)).status_code == 404


def test_a_new_trip_is_not_mistaken_for_a_deleted_one(client, trip):
    uid = re.compile(r'"uid": "([0-9a-f]{16})"')
    first = uid.search(page(client))[1]
    client.post("/trips/1/delete")
    client.post("/plan", data=trip)
    assert uid.search(page(client))[1] != first
