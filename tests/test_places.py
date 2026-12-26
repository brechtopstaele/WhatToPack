import pytest
import requests

from whattopack.models import Trip
from whattopack.services import places

from conftest import FakeResponse


def place(name="Leuze", country="België", code="BE", **admin):
    return {"name": name, "latitude": 50.6, "longitude": 3.6, "country": country, "country_code": code, **admin}


WALLONIA = "Waals Gewest"
EGHEZEE = place(admin1=WALLONIA, admin2="Namen", admin3="Namen", admin4="Eghezee")
SOMME = place(admin1=WALLONIA, admin2="Namen", admin3="Dinant", admin4="Somme-Leuze")
HAINAUT = place(admin1=WALLONIA, admin2="Henegouwen", admin3="Doornik-Moeskroen", admin4="Leuze-En-Hainaut")
AISNE = place(country="Frankrijk", code="FR", admin1="Hauts-de-France", admin2="Aisne")


@pytest.fixture
def known(monkeypatch):
    """known({name: results}) -> list of the names that are searched. Other names give nothing."""
    def install(answers):
        asked = []

        def get(url, params=None, timeout=None):
            asked.append(params["name"])
            answer = answers.get(params["name"], [])
            return FakeResponse({}, answer) if isinstance(answer, int) else FakeResponse({"results": answer})

        monkeypatch.setattr(requests, "get", get)
        return asked
    return install


def labels(client, query):
    return [p["label"] for p in client.get("/api/places", query_string={"q": query}).json["places"]]


@pytest.mark.parametrize("query", ["Leuze-en-Hainaut", "Leuze en Hainaut", "leuze-EN-hainaut"])
def test_full_municipality_name_offers_the_fitting_town_first(client, known, query):
    asked = known({"Leuze": [EGHEZEE, AISNE, HAINAUT, SOMME], "leuze": [EGHEZEE, AISNE, HAINAUT, SOMME]})
    assert labels(client, query) == [
        "Leuze, Henegouwen, Waals Gewest, België",
        "Leuze, Eghezee, Namen, Waals Gewest, België",
        "Leuze, Hauts-de-France, Frankrijk",
        "Leuze, Somme-Leuze, Namen, Waals Gewest, België",
    ]
    assert len(asked) == 2
    labels(client, query)
    assert len(asked) == 2  # both answers are remembered


def test_a_name_that_is_found_is_not_shortened(client, known):
    asked = known({"Aix-en-Provence": [place("Aix-en-Provence", "Frankrijk", "FR", admin1="PACA", admin2="Bouches-du-Rhône")]})
    assert labels(client, "Aix-en-Provence") == ["Aix-en-Provence, PACA, Frankrijk"]
    assert asked == ["Aix-en-Provence"]


def test_a_fitting_place_far_down_the_list_is_still_offered(client, known):
    known({"Leuze": [AISNE] * 10 + [HAINAUT]})
    found = labels(client, "Leuze-en-Hainaut")
    assert found[0] == "Leuze, Waals Gewest, België" and len(found) == places.MAX_PLACES


@pytest.mark.parametrize("query, shorter", [
    ("Leuze-en", "Leuze"), ("Leuze-", "Leuze"), ("Leuze Henegouwen", "Leuze"), ("Gent, België", "Gent"),
    ("Leuze (Henegouwen)", "Leuze"), ("Chapelle-lez-Herlaimont", "Chapelle"),
    ("Saint-Jean-sur-Mer", "Saint-Jean"), ("Saint-Ghislain Mons", "Saint-Ghislain"), ("La Louvière Centre", "La Louvière"),
    ("Engis-Haut", "Engis"), ("Saint-Ghislain", ""), ("Saint-", ""), ("Les-en-X", ""), ("Leuze", ""), ("-en-X", ""), (", ", ""),
])
def test_what_is_left_of_a_name(query, shorter):
    assert places._shorten(query) == shorter


def test_a_guess_is_never_used_without_choosing_it(client, app, known, july):
    known({"Leuze": [HAINAUT]})
    refused = client.post("/plan", data={"destination": "Leuze-en-Hainaut", **july})
    assert refused.status_code == 400 and "is niet gevonden" in refused.get_data(as_text=True)
    client.post("/plan", data={"destination": "Leuze-en-Hainaut", "unknown_place": "Leuze-en-Hainaut", **july})
    with app.app_context():
        trip = Trip.query.one()
        assert (trip.destination, trip.latitude) == ("Leuze-en-Hainaut", None)


def test_second_search_that_fails_is_reported(client, known):
    known({"Leuze": 503})
    assert client.get("/api/places?q=Leuze-en-Hainaut").status_code == 503


def test_incomplete_answers_are_an_error(client, known):
    known({"Leuze": [{"name": "Leuze"}]})
    assert client.get("/api/places?q=Leuze").status_code == 503
