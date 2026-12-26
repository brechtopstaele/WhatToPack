from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_babel import gettext as _
from flask_wtf.csrf import generate_csrf
from werkzeug.exceptions import HTTPException

from ..access import get_trip, my_trips, own_person
from ..domain.engine import MAX_QUANTITY
from ..extensions import db
from ..i18n import ACTIVITIES, LANGUAGES, localized
from ..models import Item, Trip
from ..services.packing import copy_changes, progress, record_changes, structure, sync_items, visible_items
from ..services.preferences import can_have
from ..services.rules_storage import category_names, item_names
from ..services.settings import set_weather_on, weather_is_on
from ..services.trip_weather import is_due, renew, renew_if_due, set_weather
from .items import category_choices
from .trip_form import FormError, TripValues, people_choices, to_int

bp = Blueprint("main", __name__)


@bp.get("/")
def home():
    return redirect(url_for("main.list_trips"))

@bp.get("/sw.js")
def service_worker():
    response = current_app.send_static_file("js/sw.js")  # at the top, so it may handle every page
    response.headers["Cache-Control"] = "no-cache"
    return response

@bp.route("/trips", methods=["GET"], endpoint="list_trips")
def list_trips():
    trips = my_trips().all()
    today = date.today()
    return render_template(
        "trips.html",
        upcoming=sorted((t for t in trips if t.end_date >= today), key=lambda t: (t.start_date, t.id)),
        past=sorted((t for t in trips if t.end_date < today), key=lambda t: (t.start_date, t.id), reverse=True),
        counts={t.id: progress(t.id) for t in trips},
    )

def _trip_form(values: TripValues, trip: Trip = None):
    return render_template(
        "trip_form.html", values=values, trip=trip, activities=ACTIVITIES, people=people_choices(trip),
        first_date=min(date.today(), trip.start_date) if trip else date.today(),
    )

@bp.get("/plan", endpoint="plan")
def plan():
    source_id = request.args.get("copy", type=int)
    if source_id is not None:
        return _trip_form(TripValues.copy_of(get_trip(source_id)))
    return _trip_form(TripValues.for_new_trip())

@bp.post("/plan")
def create_and_generate():
    values = TripValues.from_form(request.form)
    trip = Trip(household_id=g.user.household_id)
    try:
        values.find_place()
        values.apply_to(trip)
    except FormError as exc:
        flash(str(exc), "error")
        return _trip_form(values), 400
    source = my_trips().filter_by(id=to_int(values.copy_from, 0, 0, 2**62)).first()
    if source:
        copy_changes(source, trip)
    set_weather(trip)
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
        values.find_place(trip)
        values.apply_to(trip)
    except FormError as exc:
        flash(str(exc), "error")
        return _trip_form(values, trip), 400
    if before != (trip.destination, trip.latitude, trip.longitude, trip.start_date, trip.end_date):
        set_weather(trip)
    record_changes(trip, sync_items(trip))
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
    me = own_person()
    for traveller in [None, *trip.travellers]:
        own = [i for i in items if i.traveller_id == (traveller.id if traveller else None)]
        groups: Dict[Any, List[Item]] = {}
        for i in own:
            if not i.last_minute:
                groups.setdefault(i.category or "Misc", []).append(i)
        last_minute = [i for i in own if i.last_minute]
        lists.append({
            "traveller": traveller, "groups": groups, "last_minute": last_minute,
            "packed": sum(1 for i in own if i.packed), "total": len(own),
            "is_mine": bool(me and traveller and traveller.person_id == me.id),
            "can_prefer": can_have(traveller),
        })
    changes = [
        {**c, "name": localized(names.get(c["key"], c["name"]))} for c in json.loads(trip.changes or "[]")
    ]
    return render_template(
        "trip_detail.html", trip=trip, structure=structure(trip), lists=lists, changes=changes,
        total=len(items), packed=sum(1 for i in items if i.packed), categories=category_choices(trip),
        started=trip.start_date <= date.today(), weather_due=is_due(trip),
        place_unknown=trip.latitude is None and trip.end_date >= date.today(),
        item_label=lambda i: localized(names.get(i.rule_key, i.name)),
        category_label=lambda c: localized(categories.get(c, c)),
    )

@bp.get("/api/trips/<int:trip_id>/state")
def trip_state(trip_id):
    """What someone else may have changed since the page was loaded."""
    trip = get_trip(trip_id)
    return jsonify({
        "structure": structure(trip), "progress": progress(trip.id), "csrf": generate_csrf(),
        "items": {i.id: {"packed": bool(i.packed), "quantity": i.quantity} for i in visible_items(trip.id)},
    })

@bp.post("/trips/<int:trip_id>/weather")
def refresh_weather(trip_id):
    trip = get_trip(trip_id)
    if renew(trip):
        flash(_("Weather and lists updated."), "success")
    elif trip.avg_temp_c is not None:
        flash(_("No new weather available right now. The earlier weather was kept."), "error")
    else:
        flash(_("No weather available right now. The list uses a season estimate."), "error")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.post("/api/trips/<int:trip_id>/weather")
def api_renew_weather(trip_id):
    """Called by the trip page itself, so waiting for the weather does not slow down the page."""
    trip = get_trip(trip_id)
    before = structure(trip)
    renew_if_due(trip)
    return jsonify({"ok": True, "changed": structure(trip) != before})

@bp.post("/trips/<int:trip_id>/changes/read")
def read_changes(trip_id):
    get_trip(trip_id).changes = None
    db.session.commit()
    return redirect(url_for("main.trip_detail", trip_id=trip_id))

@bp.post("/trips/<int:trip_id>/homeward")
def pack_for_home(trip_id):
    """Start again with nothing packed, for the way back."""
    trip = get_trip(trip_id)
    Item.query.filter_by(trip_id=trip.id).update({Item.packed: False})
    trip.homeward = True
    db.session.commit()
    flash(_("All ticks were cleared. Have a good trip home!"), "success")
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
        "items": [{"traveller": i.traveller.name if i.traveller else None, "key": i.rule_key, "name": i.name, "category": i.category, "qty": i.quantity, "packed": i.packed, "last_minute": i.last_minute} for i in items]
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
            last_minute=entry.get("last_minute") is True,
        ))
        added += 1
    db.session.commit()
    flash(_("%(count)s items imported.", count=added), "success")
    return jsonify({"ok": True, "added": added})

@bp.post("/trips/<int:trip_id>/regenerate", endpoint="regenerate_trip_items")
def regenerate_trip_items(trip_id):
    trip = get_trip(trip_id)
    record_changes(trip, sync_items(trip))
    db.session.commit()
    flash(_("Lists updated with the current rules. Your own changes were kept."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.post("/settings/weather")
def toggle_weather():
    set_weather_on(not weather_is_on())
    if not weather_is_on():
        flash(_("Weather is off. New lists use a season estimate."), "success")
    else:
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
