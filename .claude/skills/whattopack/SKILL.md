---
name: whattopack
description: How to change, test, translate and release WhatToPack, the family packing list app in this repository. Use this for any work here, including small ones - fixing a bug, changing a page or text, adding or changing a packing rule, a database change, the weather or place search, accounts and households, offline ticking, the Proxmox installer, or trying the app in a browser - even when the request does not name the app or this skill.
---

# Working on WhatToPack

A Flask app with SQLite, server-made pages and a little plain JavaScript. A family runs it at home on
Proxmox and some friends get their own household. It should stay free to run, small, and easy for
people who do not program. `README.md` covers running it, settings and the rule format.

## Where things are

| To change | Look in |
| --- | --- |
| What goes on a list | `whattopack/data/default_rules.json`, evaluated by `domain/engine.py` |
| Which rules files are accepted | `domain/validation.py`; the form for one rule is `services/rule_form.py` |
| Keeping a list in step with the rules | `services/packing.py` (`sync_items`) |
| "Always" and "never" per person | `services/preferences.py` |
| Weather | `services/weather.py` fetches, `services/trip_weather.py` decides when |
| Pages | `blueprints/` and `templates/`; the trip page also uses `static/js/trip.js` |
| Working offline | `static/js/sw.js` and the pending ticks in `trip.js` |
| Accounts, invitations, sign-in limit | `blueprints/account.py`, `services/accounts.py`, `services/login_limit.py` |
| Installing and updating at home | `deploy/install.sh`, `docs/install-proxmox.md` |

## Rules that are easy to break

**Households never see each other.** Find trips, items and people through `whattopack/access.py`, not
`Trip.query`: it answers 404 for anything from another household. For other tables, filter on
`g.user.household_id`. The app can be on the public internet, so give each new route a test with a
second household (see the `friend` fixture in `tests/test_friends.py`). Routes need a signed-in user
unless they are in `PUBLIC_ENDPOINTS`.

**What people changed by hand survives an update of the list.** That is what the flags on `Item` are for:

- `from_rules`: the rules may update or remove it
- `edited`: the quantity or last-minute choice was set by hand, so leave it
- `removed`: deleted by someone; the row stays so the rules do not add it again

So show items with `visible_items()`, and delete one by setting `removed`. After any change here, check
that updating twice gives the same list as updating once.

**Rule keys are permanent.** Items, preferences and translations find a rule by its `key`. Renaming a
key looks like removing one item and adding another, and loses ticks and preferences. Change the name
instead. Keys that start with `rule-` or `own-` are made by the app.

**Unknown weather matches nothing.** `None` means unknown: neither rainy nor dry. A trip must still get
a sensible list when Open-Meteo refuses or there is no connection.

**Forms need `csrf_token`**, and requests from JavaScript need the `X-CSRFToken` header. Tests turn this
check off, so a missing token only shows in a browser.

**Database ids are used again** after a deletion. Store things in the browser under `trip.uid`, not `trip.id`.

## Texts

Write screen texts in English inside `_("...")`, or `_l("...")` outside a request, and add the Dutch
one. Dutch is the default language and uses "je". Keep texts short and plain. Follow the three
`pybabel` commands at the end of `README.md`, commit both `messages.po` and `messages.mo`, and delete
`messages.pot` afterwards. Rules and categories have their `nl` and `en` names in the JSON file.
`tests/test_languages.py` fails when anything is missing, unused or not compiled.

## Database changes

1. Change `whattopack/models.py`.
2. Add a migration by hand in `migrations/versions/` after the newest one. Use `batch_alter_table`,
   because SQLite cannot change columns, and give new required columns a `server_default`.
3. Run `tests/test_database.py`: it compares migrations with the models and upgrades old databases.

Once a migration is on `main` it can be installed at the family's home. Add a new one instead of changing it.

## Test

With the packages from `requirements-dev.txt` installed:

```bash
pytest -q
```

Tests never reach the internet. `fake_get` in `tests/conftest.py` gives answers for Open-Meteo, and
`july` is a trip too far away for a forecast. For a bug, first write a test that fails.

Tests do not run JavaScript. After a change to a page, script or style, try it in a browser:

```bash
python .claude/skills/whattopack/scripts/demo_server.py --port 5055
```

This starts the app with a demo family, two trips and made-up weather, away from real data. Sign in as
`An` with `demo password`. Look at it 390 pixels wide first, since most packing happens on a phone. For
the trip page, also check undo, a reload, a second browser, and ticking while offline.

Open-Meteo has a daily limit per address and often refuses cloud servers. That is not a bug in the app,
but do say that real weather was not tested.

## Finish

- Update `README.md` or `docs/install-proxmox.md` when something changes for the person running it.
- Work on a branch. GitHub runs the tests, and the owner merges.
- The family gets a change by running `deploy/install.sh` again, which takes `main`. So `main` must
  always work with an existing database, without manual steps.
- Explain results to the owner in plain language: what is different, what was tested and what was not.
