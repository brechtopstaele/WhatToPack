from __future__ import annotations

from datetime import date
from typing import Any, Dict, List
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_babel import gettext as _
from werkzeug.exceptions import HTTPException

from ..access import get_trip, my_trips
from ..domain.engine import MAX_QUANTITY
from ..extensions import db
from ..i18n import ACTIVITIES, LANGUAGES, current_language, localized
from ..models import Item, Trip
from ..services.packing import progress, structure, sync_items, visible_items
from ..services.places import find_place
from ..services.rules_storage import category_names, item_names
from ..services.settings import get_weather_mode, set_weather_mode
from ..services.weather import get_trip_weather
from .items import category_choices
from .trip_form import FormError, TripValues, people_choices, to_int

bp = Blueprint("main", __name__)


def _locate(trip: Trip) -> None:
    """Look up a destination that was typed without picking a suggestion."""
    if trip.latitude is not None and trip.longitude is not None:
        return
    place = find_place(trip.destination, current_language())
    if place:
        trip.latitude, trip.longitude = place["lat"], place["lon"]
        trip.country_code = place["country"] or None


def _update_weather(trip: Trip) -> None:
    online = get_weather_mode() == "online"
    weather = get_trip_weather(trip.latitude, trip.longitude, trip.start_date, trip.end_date, online=online)
    trip.season = weather.season
    trip.temp_profile = weather.temp_profile
    trip.avg_temp_c = weather.avg_temp_c
    trip.precip_mm = weather.precip_mm
    trip.snowfall_mm = weather.snowfall_mm
    trip.weather_source = weather.source


@bp.get("/")
def home():
    return redirect(url_for("main.list_trips"))

@bp.route("/trips", methods=["GET"], endpoint="list_trips")
def list_trips():
    trips = my_trips().order_by(Trip.id.desc()).all()
    counts = {t.id: progress(t.id) for t in trips}
    return render_template("trips.html", trips=trips, counts=counts)

def _trip_form(values: TripValues, trip: Trip = None):
    return render_template(
        "trip_form.html", values=values, trip=trip, activities=ACTIVITIES, people=people_choices(trip),
        first_date=min(date.today(), trip.start_date) if trip else date.today(),
    )

@bp.get("/plan", endpoint="plan")
def plan():
    return _trip_form(TripValues.for_new_trip())

@bp.post("/plan")
def create_and_generate():
    values = TripValues.from_form(request.form)
    trip = Trip(household_id=g.user.household_id)
    try:
        values.apply_to(trip)
    except FormError as exc:
        flash(str(exc), "error")
        return _trip_form(values), 400
    _locate(trip)
    _update_weather(trip)
    sync_items(trip)
    db.session.add(trip)
    db.session.commit()  # trip and items together
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.get("/trips/<int:trip_id>/edit")
def edit_trip(trip_id):
    trip = get_trip(trip_id)
    return _trip_form(TripValues.from_trip(trip), trip)

@bp.post("/trips/<int:trip_id>/edit")
def save_trip(trip_id):
    trip = get_trip(trip_id)
    values = TripValues.from_form(request.form)
    before = (trip.destination, trip.latitude, trip.longitude, trip.start_date, trip.end_date)
    try:
        values.apply_to(trip)
    except FormError as exc:
        flash(str(exc), "error")
        return _trip_form(values, trip), 400
    if before != (trip.destination, trip.latitude, trip.longitude, trip.start_date, trip.end_date):
        _locate(trip)
        _update_weather(trip)
    sync_items(trip)
    db.session.commit()
    flash(_("Trip and lists updated."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.get("/trips/<int:trip_id>")
def trip_detail(trip_id):
    trip = get_trip(trip_id)
    items = visible_items(trip.id).order_by(Item.id).all()
    names, categories = item_names(), category_names()
    order = {category: position for position, category in enumerate(categories)}
    items.sort(key=lambda i: (order.get(i.category, len(order)), i.category or ""))
    # The shared list first, then one per traveller.
    lists: List[Dict[str, Any]] = []
    for traveller in [None, *trip.travellers]:
        own = [i for i in items if i.traveller_id == (traveller.id if traveller else None)]
        grouped: Dict[str, List[Item]] = {}
        for i in own:
            grouped.setdefault(i.category or "Misc", []).append(i)
        lists.append({
            "traveller": traveller, "grouped": grouped,
            "packed": sum(1 for i in own if i.packed), "total": len(own),
        })
    packed = sum(1 for i in items if i.packed)
    total = len(items)
    return render_template(
        "trip_detail.html", trip=trip, structure=structure(trip), lists=lists, total=total, packed=packed, categories=category_choices(trip),
        item_label=lambda i: localized(names.get(i.rule_key, i.name)),
        category_label=lambda c: localized(categories.get(c, c)),
    )

@bp.get("/api/trips/<int:trip_id>/state")
def trip_state(trip_id):
    """What someone else may have changed since the page was loaded."""
    trip = get_trip(trip_id)
    return jsonify({
        "structure": structure(trip), "progress": progress(trip.id),
        "items": {i.id: {"packed": bool(i.packed), "quantity": i.quantity} for i in visible_items(trip.id)},
    })

@bp.post("/trips/<int:trip_id>/weather")
def refresh_weather(trip_id):
    trip = get_trip(trip_id)
    had_weather = trip.avg_temp_c is not None
    _locate(trip)
    _update_weather(trip)
    if had_weather and trip.avg_temp_c is None:
        db.session.rollback()  # keep what we had rather than replace it with a guess
        flash(_("No new weather available right now. The earlier weather was kept."), "error")
    else:
        sync_items(trip)
        db.session.commit()
        if trip.avg_temp_c is None:
            flash(_("No weather available right now. The list uses a season estimate."), "error")
        else:
            flash(_("Weather and lists updated."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.post("/trips/<int:trip_id>/delete")
def delete_trip(trip_id):
    trip = get_trip(trip_id)
    db.session.delete(trip)
    db.session.commit()
    flash(_("Trip deleted."), "success")
    return redirect(url_for("main.list_trips"))

# Trip import/export & regenerate
@bp.get("/trips/<int:trip_id>/export")
def export_trip(trip_id):
    trip = get_trip(trip_id)
    items = visible_items(trip.id).all()
    return jsonify({
        "trip": {
            "name": trip.name, "destination": trip.destination,
            "start_date": trip.start_date.isoformat(), "end_date": trip.end_date.isoformat(),
            "season": trip.season, "temp_profile": trip.temp_profile,
            "avg_temp_c": trip.avg_temp_c, "precip_mm": trip.precip_mm, "snowfall_mm": trip.snowfall_mm,
            "weather_source": trip.weather_source, "activities": [a for a in (trip.activities or "").split(",") if a],
            "laundry_every_n_days": trip.laundry_every_n_days, "carry_on_only": trip.carry_on_only,
            "latitude": trip.latitude, "longitude": trip.longitude,
            "country_code": trip.country_code, "stay": trip.stay, "transport": trip.transport,
            "travellers": [{"name": t.name, "kind": t.kind} for t in trip.travellers],
        },
        "items": [{"traveller": i.traveller.name if i.traveller else None, "key": i.rule_key, "name": i.name, "category": i.category, "qty": i.quantity, "packed": i.packed} for i in items]
    })

@bp.post("/trips/<int:trip_id>/import")
def import_trip(trip_id):
    trip = get_trip(trip_id)
    data = request.get_json(silent=True)
    entries = data.get("items") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return jsonify({"ok": False, "error": _("The file has no 'items' list.")}), 400
    known_keys = item_names()
    travellers = {t.name: t for t in trip.travellers}
    added = 0
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name.strip():
            continue
        category = entry.get("category")
        key = entry.get("key")
        owner = entry.get("traveller")
        trip.items.append(Item(
            # A name that is not on this trip goes to the shared list.
            traveller=travellers.get(owner) if isinstance(owner, str) else None,
            rule_key=key if isinstance(key, str) and key in known_keys else None,
            name=name.strip()[:180],
            category=category.strip()[:80] if isinstance(category, str) and category.strip() else "Misc",
            quantity=to_int(entry.get("qty"), 1, 1, MAX_QUANTITY),
            packed=entry.get("packed") is True,
        ))
        added += 1
    db.session.commit()
    flash(_("%(count)s items imported.", count=added), "success")
    return jsonify({"ok": True, "added": added})

@bp.post("/trips/<int:trip_id>/regenerate", endpoint="regenerate_trip_items")
def regenerate_trip_items(trip_id):
    trip = get_trip(trip_id)
    sync_items(trip)
    db.session.commit()
    flash(_("Lists updated with the current rules. Your own changes were kept."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.post("/settings/weather")
def toggle_weather():
    if get_weather_mode() == "online":
        set_weather_mode("offline")
        flash(_("Weather is off. New lists use a season estimate."), "success")
    else:
        set_weather_mode("online")
        flash(_("Weather is on."), "success")
    return redirect(url_for("rules.rules_page"))

@bp.post("/settings/language")
def set_language():
    language = request.form.get("language")
    if language not in LANGUAGES:
        abort(400)
    session.permanent = True
    session["language"] = language
    if g.user:
        g.user.language = language
        db.session.commit()
    # Back to the same page, unless that only exists as the answer to a form.
    came_from = urlsplit(request.referrer or "")
    try:
        current_app.create_url_adapter(request).match(came_from.path, method="GET")
    except HTTPException:
        in_account = came_from.path.startswith("/account/")
        return redirect(url_for("account.account_page" if in_account else "main.list_trips"))
    return redirect(came_from.path + (f"?{came_from.query}" if came_from.query else ""))
