"""Changing trips and items, and what the rules may and may not touch afterwards."""
import sqlite3
from datetime import date

import pytest
from flask_migrate import upgrade

from conftest import sign_up
from whattopack import create_app
from whattopack.models import Item, Traveller, Trip


@pytest.fixture
def trip(client, july):
    """An and Bert's hiking trip. Returns the form data it was made with."""
    for name in ("An", "Bert"):
        client.post("/people", data={"name": name, "kind": "adult"})
    data = {"destination": "Gent", "people": ["1", "2"], "stay": "hotel", "transport": "car", "activities": ["hiking"], **july}
    client.post("/plan", data=data)
    return data


def items(client):
    return client.get("/trips/1/export").json["items"]


def find(client, key, traveller=None):
    return next((i for i in items(client) if i["key"] == key and i["traveller"] == traveller), None)


def item_id(app, key, traveller=None):
    with app.app_context():
        found = Item.query.filter_by(rule_key=key, removed=False).all()
        return next(i.id for i in found if (i.traveller.name if i.traveller else None) == traveller)


def save(client, id_, **data):
    return client.post(f"/items/{id_}", data={"category": "Clothing", "quantity": 1, **data})


def test_regenerating_changes_nothing_by_itself(client, trip):
    before = items(client)
    client.post("/trips/1/regenerate")
    assert items(client) == before


def test_your_changes_survive_regenerating(client, app, trip):
    client.post(f"/api/items/{item_id(app, 'house-keys')}/toggle")
    client.post(f"/api/items/{item_id(app, 'underwear', 'An')}/qty", json={"delta": 5})
    client.post(f"/api/items/{item_id(app, 'toothpaste')}/delete")
    client.post("/trips/1/items", data={"name": "Kite", "category": "Children", "quantity": 2, "traveller_id": "2"})
    changed = items(client)
    client.post("/trips/1/regenerate")
    assert items(client) == changed
    assert find(client, "house-keys")["packed"] and find(client, "toothpaste") is None
    kite = next(i for i in changed if i["name"] == "Kite")
    assert (kite["traveller"], kite["category"], kite["qty"]) == ("Bert", "Children", 2)


def test_edited_items_are_not_added_again(client, app, trip):
    save(client, item_id(app, "underwear", "An"), name="Boxershorts", traveller_id="1", quantity=3)
    save(client, item_id(app, "tissues"), name="Zakdoekjes", traveller_id="2", category="Baby")
    count = len(items(client))
    client.post("/trips/1/regenerate")
    after = items(client)
    assert len(after) == count
    assert find(client, "underwear", "An") is None and find(client, "underwear", "Bert")
    assert find(client, "tissues") is None and find(client, "tissues", "Bert")["category"] == "Baby"


def test_deleting_an_edited_item_keeps_it_away(client, app, trip):
    save(client, item_id(app, "toothpaste"), name="Tandpasta", category="Baby")
    client.post("/trips/1/regenerate")
    assert find(client, "toothpaste")["category"] == "Baby"
    client.post(f"/api/items/{item_id(app, 'toothpaste')}/delete")
    client.post("/trips/1/regenerate")
    assert find(client, "toothpaste") is None


def test_saving_an_item_unchanged_leaves_it_to_the_rules(client, app, trip):
    id_ = item_id(app, "underwear", "An")
    with app.app_context():
        quantity = Item.query.filter_by(id=id_).one().quantity
    save(client, id_, name="Ondergoed", traveller_id="1", quantity=quantity)
    with app.app_context():
        item = Item.query.filter_by(id=id_).one()
        assert item.from_rules and not item.edited and item.rule_key == "underwear"


def test_an_item_needs_a_name_and_a_list_on_this_trip(client, app, trip):
    count = len(items(client))
    client.post("/trips/1/items", data={"name": "  "})
    assert len(items(client)) == count
    client.post("/trips/1/items", data={"name": "Ball", "category": "Nonsense", "quantity": "x", "traveller_id": "99"})
    ball = next(i for i in items(client) if i["name"] == "Ball")
    assert (ball["traveller"], ball["category"], ball["qty"]) == (None, "Misc", 1)
    id_ = item_id(app, "tissues")
    assert "Zakdoekjes" in client.get(f"/items/{id_}").get_data(as_text=True)
    save(client, id_, name=" ")
    assert find(client, "tissues")["name"] == "Zakdoekjes"


def test_editing_a_trip_updates_its_lists(client, app, trip):
    client.post(f"/api/items/{item_id(app, 'hiking-shoes', 'An')}/toggle")
    page = client.get("/trips/1/edit").get_data(as_text=True)
    assert 'value="hiking" checked' in page and 'value="Gent"' in page
    longer = {**trip, "activities": ["beach"], "end_date": trip["end_date"][:8] + "28", "name": "Zee"}
    assert client.post("/trips/1/edit", data=longer).status_code == 302
    assert find(client, "beach-toys-and-parasol")
    assert find(client, "hiking-shoes", "Bert") is None
    assert find(client, "hiking-shoes", "An")["packed"]  # already in the bag
    assert client.get("/trips/1/export").json["trip"]["name"] == "Zee"


def test_a_trip_can_move_to_earlier_dates(client, trip):
    today = date.today().isoformat()
    assert f'minDate: "{today}"' in client.get("/trips/1/edit").get_data(as_text=True)
    started = {**trip, "start_date": "2026-01-05", "end_date": "2026-01-08"}
    client.post("/trips/1/edit", data=started)
    assert 'minDate: "2026-01-05"' in client.get("/trips/1/edit").get_data(as_text=True)


def test_hand_luggage_only_counts_when_flying(client, trip):
    for transport, expected in (("plane", True), ("car", False)):
        client.post("/trips/1/edit", data={**trip, "transport": transport, "carry_on_only": "on"})
        assert client.get("/trips/1/export").json["trip"]["carry_on_only"] is expected


def test_travellers_can_join_and_leave(client, app, trip):
    client.post("/people", data={"name": "Cas", "kind": "child"})
    client.post("/trips/1/edit", data={**trip, "people": ["1", "3"]})
    assert {i["traveller"] for i in items(client)} == {None, "An", "Cas"}
    with app.app_context():
        assert Traveller.query.count() == 2
        assert Item.query.filter(Item.traveller_id.isnot(None)).join(Traveller).count() == \
            Item.query.filter(Item.traveller_id.isnot(None)).count()


def test_people_removed_since_can_stay_on_the_trip(client, trip):
    client.post("/people/2/delete")
    before = items(client)
    assert 'value="t2" checked' in client.get("/trips/1/edit").get_data(as_text=True)
    client.post("/trips/1/edit", data={**trip, "people": ["1", "t2"]})
    assert items(client) == before


def test_a_refused_form_keeps_what_was_typed(client, trip):
    before = client.get("/trips/1/export").json
    bad = {**trip, "destination": "Brugge", "end_date": "2001-01-01"}
    for url in ("/plan", "/trips/1/edit"):
        response = client.post(url, data=bad)
        assert response.status_code == 400
        assert 'value="Brugge"' in response.get_data(as_text=True)
    assert client.get("/trips/1/export").json == before


def test_the_automatic_name_follows_the_destination(client, trip):
    client.post("/trips/1/edit", data={**trip, "name": "Gent", "destination": "Brugge, België"})
    assert client.get("/trips/1/export").json["trip"]["name"] == "Brugge"


def test_deleting_a_trip_removes_everything_of_it(client, app, trip):
    client.post(f"/api/items/{item_id(app, 'toothpaste')}/delete")
    client.post("/trips/1/delete")
    with app.app_context():
        assert (Trip.query.count(), Item.query.count(), Traveller.query.count()) == (0, 0, 0)


def test_items_from_before_this_version(tmp_path):
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False}, instance_path=str(tmp_path))
    with app.app_context():
        upgrade(revision="a4e2d95c6b18")
    with sqlite3.connect(tmp_path / "packpal.sqlite") as db:
        db.execute("INSERT INTO trip (id, destination, start_date, end_date) VALUES (1, 'Rome', '2026-05-01', '2026-05-04')")
        db.executemany("INSERT INTO item (trip_id, name, rule_key, quantity, packed) VALUES (1, ?, ?, 1, 0)",
                       [("T-shirts (quick-dry)", None), ("Sokken", "socks"), ("Kite", None)])
    with app.app_context():
        upgrade()
        assert [i.from_rules for i in Item.query.order_by(Item.id)] == [True, True, False]
    client = sign_up(app)
    client.post("/trips/1/regenerate")
    names = [i["name"] for i in items(client)]
    assert "Kite" in names and "T-shirts (quick-dry)" not in names and names.count("Sokken") <= 1
