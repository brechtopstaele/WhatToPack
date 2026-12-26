# WhatToPack

Makes a packing list for your trip from the destination, dates, activities and weather.
In Dutch and English, fully in Python.

## Run it

You need Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Open <http://127.0.0.1:5000>. Starting `app.py` also creates or updates the database.
When you start the app another way, first run `flask --app app db upgrade`.

The first visit asks you to make an account. It manages the household and can invite
others, including friends with a household of their own.

To host it for your family, follow [Install WhatToPack on Proxmox](docs/install-proxmox.md).

All data is in the `instance` folder: back up that folder.

| Environment variable | Use |
| --- | --- |
| `SECRET_KEY` | Signs the session cookie. By default a random key is kept in `instance/secret_key`. |
| `WHATTOPACK_DATA` | Another folder than `instance` for all data. |
| `BEHIND_HTTPS=1` | Set this only when a proxy on the same machine provides HTTPS, such as Tailscale Serve. Signing in then needs HTTPS. |
| `HOME_COUNTRY` | Two-letter code of your country, `BE` by default. Decides what is abroad and when a plug adapter is needed. |
| `OPEN_METEO_FORECAST_URL`, `OPEN_METEO_ARCHIVE_URL`, `OPEN_METEO_SEARCH_URL` | Addresses of the weather and place search services, for if you run [Open-Meteo](https://github.com/open-meteo/open-meteo) yourself. |
| `DATABASE_URL` | Another database than `instance/packpal.sqlite`. |
| `FLASK_DEBUG=1` | Debug mode, for development only. |

Place search and weather come from [Open-Meteo](https://open-meteo.com/) (free for
non-commercial use, no account needed). Without a connection the app keeps working and
estimates the weather from the season. The forecast is fetched again when a trip gets close.

Over HTTPS a phone keeps the trips you opened, so you can tick items without a connection. The
ticks are sent later.

## Rules

You change rules on the Rules page. You can also export them all to a file and import it again.
Each rule in that file has:

- `for`: `"shared"`, or a list of `adult`, `teen`, `child` and `baby` who each get the item
- `conditions`: `always`, `temp_in`, `season_in`, `activity_in`, `stay_in`, `transport_in`,
  `abroad`, `other_plugs`, `rainy`, `snowy`, `carry_on_only`, `days_ge`, `days_le` and more.
  Conditions side by side must all match; put them in `any` when one is enough.
- `quantity`: a formula with `days` (length of the trip) and `cycle` (days between laundry,
  or the length of the trip if that is shorter)
- `last_minute`: `true` for things you pack on the day itself

## Develop

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

Views find trips, items and people through `whattopack/access.py`, never with `Trip.query`, so a
household only reaches its own. Every form needs the `csrf_token` field.

The default rules are in `whattopack/data/default_rules.json`. Every name there needs a
Dutch (`nl`) and an English (`en`) version.

Write screen texts in English inside `_("...")`. After adding or changing one:

```bash
.venv/bin/pybabel extract -F babel.cfg -k _l -o messages.pot .
.venv/bin/pybabel update -i messages.pot -d whattopack/translations --no-fuzzy-matching --ignore-obsolete
```

Fill in the Dutch text in `whattopack/translations/nl/LC_MESSAGES/messages.po`, then:

```bash
.venv/bin/pybabel compile -d whattopack/translations
```
