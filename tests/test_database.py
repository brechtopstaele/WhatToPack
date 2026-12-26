import sqlite3

from flask_migrate import check, upgrade

from conftest import sign_up
from whattopack import create_app
from whattopack.models import Trip

OLD_ITEM = """CREATE TABLE item (id INTEGER NOT NULL PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trip(id),
    name VARCHAR(180) NOT NULL, category VARCHAR(80), quantity INTEGER, packed BOOLEAN);
    CREATE INDEX ix_item_trip_id ON item (trip_id); CREATE INDEX ix_item_packed ON item (packed);"""
FIRST_VERSION = """CREATE TABLE trip (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR(140), destination VARCHAR(140) NOT NULL,
    start_date DATE NOT NULL, end_date DATE NOT NULL, temp_profile VARCHAR(20) NOT NULL,
    laundry_every_n_days INTEGER, carry_on_only BOOLEAN, activities VARCHAR(240));""" + OLD_ITEM
CREATED_WITHOUT_MIGRATIONS = """CREATE TABLE trip (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR(140), destination VARCHAR(140) NOT NULL,
    start_date DATE NOT NULL, end_date DATE NOT NULL, season VARCHAR(20), temp_profile VARCHAR(20), avg_temp_c FLOAT,
    precip_mm FLOAT, snowfall_mm FLOAT, weather_source VARCHAR(40), laundry_every_n_days INTEGER, carry_on_only BOOLEAN,
    activities VARCHAR(240), latitude FLOAT, longitude FLOAT);""" + OLD_ITEM + "CREATE INDEX ix_item_category ON item (category);"
MIGRATED = CREATED_WITHOUT_MIGRATIONS + """CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);
    INSERT INTO alembic_version VALUES ('30eead9ac86d');"""


def test_new_database_matches_the_models(app):
    with app.app_context():
        check()  # exits with an error when a migration is missing
        upgrade()  # running it again changes nothing


def test_older_databases_keep_their_trips(tmp_path):
    for number, schema in enumerate((FIRST_VERSION, CREATED_WITHOUT_MIGRATIONS, MIGRATED)):
        folder = tmp_path / str(number)
        folder.mkdir()
        with sqlite3.connect(folder / "packpal.sqlite") as db:
            db.executescript(schema)
            db.execute("INSERT INTO trip (id, name, destination, start_date, end_date, temp_profile, activities)"
                       " VALUES (7, 'Rome', 'Rome', '2026-05-01', '2026-05-04', 'warm', 'hiking,camping')")
            db.execute("INSERT INTO item (trip_id, name, category, quantity, packed) VALUES (7, 'Hat', 'Misc', 1, 1)")
        app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False}, instance_path=str(folder))
        with app.app_context():
            upgrade()
            check()
            trip = Trip.query.one()
            assert trip.stay == "tent"
            assert (trip.id, trip.name, trip.items[0].name, trip.items[0].packed) == (7, "Rome", "Hat", True)
        page = sign_up(app).get("/trips/7").get_data(as_text=True)
        assert "Hat" in page and "Diversen" in page
