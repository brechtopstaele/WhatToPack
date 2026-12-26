import re
from datetime import datetime

import pytest
from flask_migrate import upgrade

from conftest import PASSWORD, sign_up
from whattopack import create_app
from whattopack.blueprints.account import PUBLIC_ENDPOINTS
from whattopack.extensions import db
from whattopack.models import AccountLink, Household, Item, Person, Trip, User
from whattopack.services.accounts import create_link

PLAN = {"destination": "Gent", "stay": "hotel", "transport": "car"}


def link_on(response):
    return re.search(r'value="http://localhost(/join/[^"]+)"', response.get_data(as_text=True))[1]


def join(app, client, name):
    """Another browser, signed in as a new member of the client's household."""
    other = app.test_client()
    assert other.post(link_on(client.post("/account/invite")), data={"name": name, "password": PASSWORD}).status_code == 302
    return other


def test_nothing_is_visible_without_signing_in(app, client, july):
    client.post("/plan", data={**PLAN, **july})
    stranger = app.test_client()
    checked = 0
    for rule in app.url_map.iter_rules():
        if rule.endpoint in PUBLIC_ENDPOINTS:
            continue
        url = re.sub(r"<[^>]+>", "1", rule.rule)
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            response = stranger.open(url, method=method)
            assert response.status_code == 401 if url.startswith("/api/") else "/login" in response.location, url
            checked += 1
    assert checked > 25
    assert client.get("/trips/1").status_code == 200


def test_households_cannot_reach_each_other(app, client, july):
    client.post("/people", data={"name": "Cas", "kind": "child"})
    client.post("/plan", data={**PLAN, "people": ["1"], **july})
    before = client.get("/trips/1/export").json
    with app.app_context():
        household = Household()
        db.session.add(household)
        db.session.commit()
        token = create_link(household.id)
    other = app.test_client()
    other.post(f"/join/{token}", data={"name": "Zoë", "password": PASSWORD})
    assert other.get("/trips").status_code == 200
    assert "Gent" not in other.get("/trips").get_data(as_text=True)
    assert "Cas" not in other.get("/people").get_data(as_text=True) + other.get("/plan").get_data(as_text=True)
    assert "Ann" not in other.get("/account").get_data(as_text=True)
    checked = 0
    for rule in app.url_map.iter_rules():
        if rule.arguments & {"trip_id", "item_id", "person_id"}:
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                assert other.open(re.sub(r"<[^>]+>", "1", rule.rule), method=method).status_code == 404, rule.rule
                checked += 1
    assert checked >= 17
    assert client.get("/trips/1/export").json == before


def test_first_account_takes_over_earlier_trips(app, july):
    with app.app_context():
        db.session.add_all([Trip(destination="Rome", start_date=datetime(2026, 5, 1), end_date=datetime(2026, 5, 2)),
                            Person(name="Cas", kind="child")])
        db.session.commit()
    assert app.test_client().get("/trips").location == "/setup"
    client = sign_up(app)
    assert "Rome" in client.get("/trips").get_data(as_text=True)
    assert "Cas" in client.get("/people").get_data(as_text=True)
    sign_up(app, "Eve")  # too late: setup is closed
    with app.app_context():
        assert [u.name for u in User.query] == ["Ann"]


def test_sign_in_and_out(app, client):
    visitor = app.test_client()
    assert visitor.post("/login", data={"name": "Ann", "password": "wrong"}).status_code == 401
    assert visitor.post("/login", data={"name": "Nobody", "password": PASSWORD}).status_code == 401
    response = visitor.post("/login", data={"name": " ANN ", "password": PASSWORD, "next": "/rules"})
    assert response.location == "/rules"
    assert visitor.get("/trips").status_code == 200
    visitor.post("/logout")
    assert visitor.get("/trips?a=1").location == "/login?next=/trips?a%3D1"


@pytest.mark.parametrize("target", ["https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example", ""])
def test_signing_in_never_leaves_the_app(app, client, target):
    response = app.test_client().post("/login", data={"name": "Ann", "password": PASSWORD, "next": target})
    assert response.location == "/trips"


def test_invited_member_shares_the_trips(app, client, july):
    client.post("/plan", data={**PLAN, **july})
    link = link_on(client.post("/account/invite"))
    bert = app.test_client()
    assert bert.post(link, data={"name": "ann", "password": PASSWORD}).status_code == 400  # taken
    assert bert.post(link, data={"name": "Bert", "password": "short"}).status_code == 400
    assert bert.post(link, data={"name": "Bert", "password": PASSWORD}).location == "/trips"
    assert bert.get("/trips/1").status_code == 200
    assert app.test_client().get(link).status_code == 404  # works once
    for url in ("/account/invite", "/account/members/1/reset", "/account/members/1/remove"):
        assert bert.post(url).status_code == 403


def test_links_expire(app, client):
    link = link_on(client.post("/account/invite"))
    with app.app_context():
        AccountLink.query.update({AccountLink.expires_at: datetime(2020, 1, 1)})
        db.session.commit()
    assert app.test_client().post(link, data={"name": "Bert", "password": PASSWORD}).status_code == 404


def test_new_password_signs_out_other_devices(app, client):
    bert = join(app, client, "Bert")
    link = link_on(client.post("/account/members/2/reset"))
    assert app.test_client().post(link, data={"password": "a brand new password"}).status_code == 302
    assert "/login" in bert.get("/trips").location
    assert app.test_client().post("/login", data={"name": "Bert", "password": PASSWORD}).status_code == 401

    second = app.test_client()
    second.post("/login", data={"name": "Ann", "password": PASSWORD})
    assert client.post("/account/password", data={"current": "no", "password": "x" * 12}).status_code == 400
    assert client.post("/account/password", data={"current": PASSWORD, "password": "x" * 12}).status_code == 302
    assert client.get("/trips").status_code == 200
    assert "/login" in second.get("/trips").location


def test_removing_a_member(app, client, july):
    bert = join(app, client, "Bert")
    bert.post("/plan", data={**PLAN, **july})
    assert client.post("/account/members/1/remove").status_code == 400  # not yourself
    client.post("/account/members/2/remove")
    assert "/login" in bert.get("/trips").location
    assert client.get("/trips/1").status_code == 200


def test_reset_link_command(app, client):
    result = app.test_cli_runner().invoke(args=["reset-link", "ann"])
    path = result.output.strip().splitlines()[-1]
    visitor = app.test_client()
    visitor.post(path, data={"password": "recovered password"})
    assert visitor.get("/trips").status_code == 200
    assert app.test_cli_runner().invoke(args=["reset-link", "Nobody"]).exit_code == 1


def test_language_follows_the_account(app, client):
    client.post("/settings/language", data={"language": "en"})
    other = app.test_client()
    other.post("/login", data={"name": "Ann", "password": PASSWORD})
    assert "Your trips" in other.get("/trips").get_data(as_text=True)


def test_two_people_on_one_list(app, client, july):
    client.post("/plan", data={**PLAN, **july})
    bert = join(app, client, "Bert")
    before = bert.get("/api/trips/1/state").json
    client.post("/api/items/1/toggle", json={"packed": True})
    bert.post("/api/items/1/toggle", json={"packed": True})  # also ticked it: stays packed
    client.post("/api/items/2/qty", json={"delta": 2})
    state = bert.get("/api/trips/1/state").json
    assert state["items"]["1"]["packed"] and state["progress"]["packed"] == 1
    assert state["items"]["2"]["quantity"] == before["items"]["2"]["quantity"] + 2
    assert state["structure"] == before["structure"]
    deleted = client.post("/api/items/3/delete").json
    assert deleted["structure"] == bert.get("/api/trips/1/state").json["structure"] != before["structure"]


def test_forged_forms_are_refused(app, client, july):
    client.post("/plan", data={**PLAN, **july})
    join(app, client, "Bert")
    app.config["WTF_CSRF_ENABLED"] = True
    assert client.post("/trips/1/delete").status_code == 400
    assert client.post("/api/items/1/toggle", json={}).json["ok"] is False
    with app.app_context():
        assert Trip.query.count() == 1 and not Item.query.filter_by(packed=True).count()
    visitor = app.test_client()
    pages = [(client, u) for u in ("/trips", "/plan", "/trips/1", "/trips/1/edit", "/items/1", "/people", "/rules", "/account")]
    for browser, url in pages + [(visitor, "/login")]:
        html = browser.get(url).get_data(as_text=True)
        forms = re.findall(r'<form[^>]*method="post".*?</form>', html, re.S)
        assert forms and all('name="csrf_token"' in form for form in forms), url
        token = re.search(r'name="csrf-token" content="([^"]+)"', html)[1]
    client.get("/trips")
    token = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/trips/1").get_data(as_text=True))[1]
    assert client.post("/api/items/1/toggle", json={"packed": True}, headers={"X-CSRFToken": token}).json["packed"]
    assert client.post("/trips/1/delete", data={"csrf_token": token}).status_code == 302


def test_behind_https(tmp_path, monkeypatch):
    monkeypatch.setenv("BEHIND_HTTPS", "1")
    monkeypatch.setenv("WHATTOPACK_DATA", str(tmp_path / "data"))
    app = create_app({"TESTING": True})
    with app.app_context():
        upgrade()
    assert (tmp_path / "data" / "packpal.sqlite").exists()
    proxy = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "pack.tail1234.ts.net", "X-Forwarded-For": "100.64.0.1"}
    client = app.test_client()

    def post(url, page, **data):
        html = client.get(page, headers=proxy, base_url="https://localhost").get_data(as_text=True)
        data["csrf_token"] = re.search(r'name="csrf-token" content="([^"]+)"', html)[1]
        return client.post(url, data=data, base_url="https://localhost",
                           headers={**proxy, "Referer": "https://pack.tail1234.ts.net" + page})

    response = post("/setup", "/setup", name="Ann", password=PASSWORD)
    cookie = response.headers["Set-Cookie"]
    assert response.status_code == 302
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    page = post("/account/invite", "/account").get_data(as_text=True)
    assert 'value="https://pack.tail1234.ts.net/join/' in page


def test_switching_language_after_any_page(client):
    for url in ("/account/invite", "/account/password", "/account/members/1/reset"):
        client.post(url, data={})
        response = client.post("/settings/language", data={"language": "en"}, headers={"Referer": "http://localhost" + url},
                               follow_redirects=True)
        assert response.status_code == 200, url


def test_missing_pages_are_friendly(client):
    response = client.get("/trips/99")
    assert response.status_code == 404
    assert "Deze pagina bestaat niet" in response.get_data(as_text=True)
    assert client.get("/api/trips/99/state").json["ok"] is False
