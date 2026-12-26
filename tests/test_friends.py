"""Other households, and what protects the app once it is on the internet."""
import io
import json
import re
import sqlite3

import pytest
from flask_migrate import upgrade

from conftest import PASSWORD, sign_up
from whattopack import create_app
from whattopack.models import AccountLink, Household, Item, LoginAttempt, Person, Traveller, Trip, User
from whattopack.services.login_limit import MAX_ATTEMPTS, _buckets

PLAN = {"destination": "Gent", "stay": "hotel", "transport": "car"}
OWN_RULE = {"items": [{"name": "Kite", "category": "Misc", "conditions": {"always": True}, "quantity": {"calc": "1"}}]}


def link_on(response):
    return re.search(r'value="http://localhost(/join/[^"]+)"', response.get_data(as_text=True))[1]


@pytest.fixture
def friend(app, client):
    """The manager of another household, invited by `client`, the owner."""
    other = app.test_client()
    other.post(link_on(client.post("/account/households")), data={"name": "Zoë", "password": PASSWORD})
    return other


def import_rules(browser, rules):
    return browser.post("/rules/import", data={"file": (io.BytesIO(json.dumps(rules).encode()), "rules.json")})


def rule_count(browser):
    return len(browser.get("/rules/export").json["items"])


def test_rules_and_weather_are_per_household(client, friend, july):
    import_rules(friend, OWN_RULE)
    friend.post("/settings/weather")
    assert (rule_count(client), rule_count(friend)) == (106, 1)
    assert "Weer uitzetten" in client.get("/rules").get_data(as_text=True)
    assert "Weer aanzetten" in friend.get("/rules").get_data(as_text=True)
    for browser in (client, friend):
        browser.post("/plan", data={**PLAN, **july})
    assert len(client.get("/trips/1/export").json["items"]) > 20
    assert [i["name"] for i in friend.get("/trips/2/export").json["items"]] == ["Kite"]
    friend.post("/rules/reset")
    assert rule_count(friend) == 106


def test_a_friend_manages_their_own_household_only(app, client, friend):
    member = app.test_client()
    member.post(link_on(friend.post("/account/invite")), data={"name": "Yan", "password": PASSWORD})
    page = friend.get("/account").get_data(as_text=True)
    assert "Yan" in page and "Ann" not in page and "/account/households" not in page
    for browser in (friend, member):
        for url in ("/account/households", "/account/households/1/reset", "/account/households/1/remove"):
            assert browser.post(url).status_code == 403
    assert friend.post("/account/members/1/reset").status_code == 404  # the owner
    assert "Zoë, Yan" in client.get("/account").get_data(as_text=True)


def test_owner_helps_a_friend_who_forgot_the_password(app, client, friend):
    link = link_on(client.post("/account/households/2/reset"))
    visitor = app.test_client()
    visitor.post(link, data={"password": "another password"})
    assert "Zoë" in visitor.get("/account").get_data(as_text=True)
    assert "/login" in friend.get("/trips").location


def test_removing_a_household_leaves_nothing_of_it(app, client, friend, july):
    for browser in (client, friend):
        browser.post("/people", data={"name": "Cas", "kind": "child"})
        person = re.search(r"/people/(\d+)/delete", browser.get("/people").get_data(as_text=True))[1]
        browser.post("/plan", data={**PLAN, "people": [person], **july})
    friend.post("/account/invite")
    before = client.get("/trips/1/export").json
    assert client.post("/account/households/1/remove").status_code == 404  # your own
    client.post("/account/households/2/remove")
    assert "/login" in friend.get("/trips").location
    assert client.get("/trips/1/export").json == before
    with app.app_context():
        assert [m.query.count() for m in (Household, User, Trip, Person, Traveller, AccountLink)] == [1, 1, 1, 1, 1, 0]
        assert {i.trip_id for i in Item.query} == {1}


def guess(browser, name, address, password="wrong"):
    return browser.post("/login", data={"name": name, "password": password}, environ_base={"REMOTE_ADDR": address})


def test_guessing_one_name_is_limited(app, client, monkeypatch):
    visitor = app.test_client()
    for number in range(MAX_ATTEMPTS):
        assert guess(visitor, "Ann", f"203.0.113.{number}").status_code == 401
    response = guess(visitor, "ann ", "198.51.100.1", PASSWORD)
    assert response.status_code == 429 and "15 minuten" in response.get_data(as_text=True)
    assert client.get("/trips").status_code == 200  # who is signed in notices nothing
    from datetime import timedelta
    from whattopack.services import login_limit
    later = login_limit.now() + timedelta(minutes=16)
    monkeypatch.setattr(login_limit, "now", lambda: later)
    assert guess(visitor, "Ann", "198.51.100.1", PASSWORD).status_code == 302


def test_guessing_from_one_address_is_limited(app, client):
    visitor = app.test_client()
    for number in range(MAX_ATTEMPTS):
        assert guess(visitor, f"name {number}", "203.0.113.5").status_code == 401
    assert guess(visitor, "Ann", "203.0.113.5", PASSWORD).status_code == 429
    assert guess(visitor, "Ann", "203.0.113.6", PASSWORD).status_code == 302


def test_right_passwords_are_not_counted(app, client):
    for _ in range(3):
        assert guess(app.test_client(), "Ann", "203.0.113.5", PASSWORD).status_code == 302
    with app.app_context():
        assert LoginAttempt.query.count() == 0


def test_addresses_that_count_together():
    assert _buckets("a", "2001:db8::1") == _buckets("a", "2001:db8::ffff") != _buckets("a", "2001:db8:0:1::1")
    assert len(_buckets("a", "127.0.0.1")) == len(_buckets("a", None)) == 1


def test_first_account_cannot_be_made_from_the_internet(app):
    public = {"Tailscale-Funnel-Request": "?1"}
    data = {"name": "Eve", "password": PASSWORD}
    visitor = app.test_client()
    assert visitor.get("/setup", headers=public).status_code == 403
    assert visitor.post("/setup", headers=public, data=data).status_code == 403
    with app.app_context():
        assert User.query.count() == 0
    assert sign_up(app).get("/trips", headers=public).status_code == 200


@pytest.mark.parametrize("has_accounts", [True, False])
def test_shared_rules_file_moves_to_the_first_household(tmp_path, has_accounts):
    (tmp_path / "rules.json").write_text(json.dumps(OWN_RULE))
    (tmp_path / "weather_mode.txt").write_text("offline")
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False}, instance_path=str(tmp_path))
    with app.app_context():
        upgrade(revision="e8f1a64b2c97")
    if has_accounts:
        with sqlite3.connect(tmp_path / "packpal.sqlite") as db:
            db.execute("INSERT INTO household (id) VALUES (1)")
            db.executemany("INSERT INTO user VALUES (?, 1, ?, ?, 'x', 'key', 'nl', ?)",
                           [(1, "Ann", "ann", 1), (2, "Bert", "bert", 0)])
    with app.app_context():
        upgrade()
        if has_accounts:
            assert [u.is_owner for u in User.query.order_by(User.id)] == [True, False]
            assert "Kite" in Household.query.one().rules and not Household.query.one().weather_on
            return
    client = sign_up(app)
    assert rule_count(client) == 1
    assert "Weer aanzetten" in client.get("/rules").get_data(as_text=True)
