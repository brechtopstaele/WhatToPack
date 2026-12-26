from datetime import date, timedelta

import pytest
import requests
from flask_migrate import upgrade

from whattopack import create_app
from whattopack.services import places


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never reach the internet: every request fails unless a test replaces it."""
    def refuse(*args, **kwargs):
        raise requests.ConnectionError("no network in tests")
    monkeypatch.setattr(requests, "get", refuse)
    places._cache.clear()


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = create_app({"TESTING": True}, instance_path=str(tmp_path / "instance"))
    with app.app_context():
        upgrade()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def july():
    """An eight-day trip next July, too far away for a forecast."""
    start = date(date.today().year + 1, 7, 1)
    return {"start_date": start.isoformat(), "end_date": (start + timedelta(days=7)).isoformat()}


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        return self.data


@pytest.fixture
def fake_get(monkeypatch):
    """fake_get({url: response data, or a status code}) -> list of (url, params) calls."""
    def install(answers):
        calls = []

        def get(url, params=None, timeout=None):
            calls.append((url, params))
            answer = answers.get(url, 503)
            return FakeResponse({}, answer) if isinstance(answer, int) else FakeResponse(answer)

        monkeypatch.setattr(requests, "get", get)
        return calls
    return install
