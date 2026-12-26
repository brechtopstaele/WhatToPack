from __future__ import annotations
import math
from datetime import datetime
from typing import Any, Dict, List, Optional
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_babel import gettext as _
from ..extensions import db
from ..i18n import ACTIVITIES, LANGUAGES, STAYS, TRANSPORTS, current_language, localized
from ..models import Item, Person, Traveller, Trip
from ..domain.engine import MAX_QUANTITY, RuleEngine
from ..services.places import find_place
from ..services.rules_storage import category_names, item_names, load_rules
from ..services.settings import get_weather_mode, set_weather_mode
from ..services.weather import get_trip_weather

bp = Blueprint("main", __name__)

DEFAULT_LAUNDRY_DAYS = 7
MAX_TRIP_DAYS = 366


def _to_int(value, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _to_coordinate(value, limit: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and abs(number) <= limit else None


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


def _add_items_from_rules(trip: Trip) -> None:
    for item in RuleEngine(load_rules(), current_app.config["HOME_COUNTRY"]).compute(trip):
        trip.items.append(Item(
            traveller=item.traveller, rule_key=item.key, name=localized(item.name), category=item.category,
            quantity=item.quantity, packed=False,
        ))


@bp.get("/")
def home():
    return redirect(url_for("main.list_trips"))

@bp.route("/trips", methods=["GET"], endpoint="list_trips")
def list_trips():
    trips = Trip.query.order_by(Trip.id.desc()).all()
    counts = {
        t.id: {
            "total": Item.query.filter_by(trip_id=t.id).count(),
            "packed": Item.query.filter_by(trip_id=t.id, packed=True).count(),
        }
        for t in trips
    }
    return render_template("trips.html", trips=trips, counts=counts)

@bp.get("/plan", endpoint="plan")
def plan():
    return render_template(
        "plan.html", activities=ACTIVITIES, laundry_days=DEFAULT_LAUNDRY_DAYS,
        people=Person.query.order_by(Person.id).all(),
    )

@bp.post("/plan")
def create_and_generate():
    name = (request.form.get("name") or "").strip()[:140]
    destination = (request.form.get("destination") or "").strip()[:140]
    start = request.form.get("start_date")
    end = request.form.get("end_date")

    if not destination or not start or not end:
        flash(_("Destination and both dates are required."), "error")
        return redirect(url_for("main.plan"))
    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        flash(_("These dates are not valid."), "error")
        return redirect(url_for("main.plan"))
    if end_date < start_date:
        flash(_("The end date must be after the start date."), "error")
        return redirect(url_for("main.plan"))
    if (end_date - start_date).days >= MAX_TRIP_DAYS:
        flash(_("A trip can be at most one year long."), "error")
        return redirect(url_for("main.plan"))

    lat = _to_coordinate(request.form.get("destination_lat"), 90)
    lon = _to_coordinate(request.form.get("destination_lon"), 180)
    country = (request.form.get("destination_country") or "").upper()
    if lat is None or lon is None:
        lat = lon = None
        country = ""

    stay, transport = request.form.get("stay"), request.form.get("transport")
    ticked = set(request.form.getlist("people"))
    everyone = Person.query.order_by(Person.id).all()
    people = [p for p in everyone if str(p.id) in ticked]
    if everyone and not people:
        flash(_("Tick at least one person."), "error")
        return redirect(url_for("main.plan"))

    trip = Trip(
        name=name or destination.split(",")[0],
        destination=destination,
        start_date=start_date, end_date=end_date,
        laundry_every_n_days=_to_int(
            request.form.get("laundry_every_n_days"), DEFAULT_LAUNDRY_DAYS, 1, MAX_TRIP_DAYS
        ),
        carry_on_only=bool(request.form.get("carry_on_only")),
        activities=",".join(a for a in request.form.getlist("activities") if a in ACTIVITIES),
        stay=stay if stay in STAYS else None,
        transport=transport if transport in TRANSPORTS else None,
        latitude=lat, longitude=lon,
        country_code=country if len(country) == 2 and country.isalpha() else None,
        travellers=[Traveller(person_id=p.id, name=p.name, kind=p.kind) for p in people],
    )
    _locate(trip)
    _update_weather(trip)
    _add_items_from_rules(trip)
    db.session.add(trip)
    db.session.commit()  # trip and items together

    return redirect(url_for("main.trip_detail", trip_id=trip.id))

@bp.get("/trips/<int:trip_id>")
def trip_detail(trip_id):
    trip = Trip.query.get_or_404(trip_id)
    items = Item.query.filter_by(trip_id=trip.id).order_by(Item.category, Item.id).all()
    names, categories = item_names(), category_names()
    order = {category: position for position, category in enumerate(categories)}
    items.sort(key=lambda i: order.get(i.category, len(order)))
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
        "trip_detail.html", trip=trip, lists=lists, total=total, packed=packed,
        item_label=lambda i: localized(names.get(i.rule_key, i.name)),
        category_label=lambda c: localized(categories.get(c, c)),
    )

@bp.post("/trips/<int:trip_id>/weather")
def refresh_weather(trip_id):
    trip = Trip.query.get_or_404(trip_id)
    had_weather = trip.avg_temp_c is not None
    _locate(trip)
    _update_weather(trip)
    if had_weather and trip.avg_temp_c is None:
        db.session.rollback()  # keep what we had rather than replace it with a guess
        flash(_("No new weather available right now. The earlier weather was kept."), "error")
    else:
        db.session.commit()
        if trip.avg_temp_c is None:
            flash(_("No weather available right now. The list uses a season estimate."), "error")
        else:
            flash(_("Weather updated. Regenerate the list to use it."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip.id))

# Item actions
@bp.post("/items/<int:item_id>/toggle")
def toggle_item(item_id):
    item = Item.query.get_or_404(item_id)
    item.packed = not item.packed
    db.session.commit()
    return redirect(url_for("main.trip_detail", trip_id=item.trip_id))

# JSON endpoint
@bp.post("/api/items/<int:item_id>/toggle")
def api_toggle_item(item_id):
    item = Item.query.get_or_404(item_id)
    item.packed = not item.packed
    db.session.commit()
    # also send category counts if you want a progress bar update
    packed_count = Item.query.filter_by(trip_id=item.trip_id, packed=True).count()
    total_count = Item.query.filter_by(trip_id=item.trip_id).count()
    return jsonify({
        "ok": True,
        "item_id": item.id,
        "packed": item.packed,
        "trip_id": item.trip_id,
        "progress": {"packed": packed_count, "total": total_count}
    })

@bp.post("/items/<int:item_id>/qty")
def set_qty(item_id):
    item = Item.query.get_or_404(item_id)
    try:
        delta = int(request.form.get("delta", "0"))
    except ValueError:
        delta = 0
    item.quantity = min(MAX_QUANTITY, max(1, item.quantity + delta))
    db.session.commit()
    return redirect(url_for("main.trip_detail", trip_id=item.trip_id))

# JSON endpoint
@bp.post("/api/items/<int:item_id>/qty")
def api_set_qty(item_id):
    item = Item.query.get_or_404(item_id)
    try:
        delta = int(request.json.get("delta", 0)) if request.is_json else int(request.form.get("delta", 0))
    except Exception:
        delta = 0
    item.quantity = min(MAX_QUANTITY, max(1, item.quantity + delta))
    db.session.commit()
    return jsonify({
        "ok": True,
        "item_id": item.id,
        "quantity": item.quantity
    })

@bp.post("/items/<int:item_id>/delete")
def delete_item(item_id):
    item = Item.query.get_or_404(item_id)
    trip_id = item.trip_id
    db.session.delete(item)
    db.session.commit()
    flash(_("Item deleted."), "success")
    return redirect(url_for("main.trip_detail", trip_id=trip_id))

# JSON endpoint
@bp.post("/api/items/<int:item_id>/delete")
def api_delete_item(item_id):
    item = Item.query.get_or_404(item_id)
    trip_id = item.trip_id
    db.session.delete(item)
    db.session.commit()
    packed = Item.query.filter_by(trip_id=trip_id, packed=True).count()
    total = Item.query.filter_by(trip_id=trip_id).count()
    return jsonify({
        "ok": True,
        "item_id": item_id,
        "deleted": True,
        "progress": {"packed": packed, "total": total}
    })

@bp.post("/trips/<int:trip_id>/category/mark_all")
def mark_category_packed(trip_id):
    Trip.query.get_or_404(trip_id)
    category = (request.form.get("category") or "").strip()
    q = Item.query.filter_by(trip_id=trip_id, traveller_id=request.form.get("traveller_id", type=int))
    if category:
        q = q.filter_by(category=category)
    q.update({Item.packed: True})
    db.session.commit()
    return redirect(url_for("main.trip_detail", trip_id=trip_id))

@bp.post("/trips/<int:trip_id>/delete")
def delete_trip(trip_id):
    trip = Trip.query.get_or_404(trip_id)
    db.session.delete(trip)
    db.session.commit()
    flash(_("Trip deleted."), "success")
    return redirect(url_for("main.list_trips"))

# Trip import/export & regenerate
@bp.get("/trips/<int:trip_id>/export")
def export_trip(trip_id):
    trip = Trip.query.get_or_404(trip_id)
    items = Item.query.filter_by(trip_id=trip.id).all()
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
    trip = Trip.query.get_or_404(trip_id)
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
            quantity=_to_int(entry.get("qty"), 1, 1, MAX_QUANTITY),
            packed=entry.get("packed") is True,
        ))
        added += 1
    db.session.commit()
    flash(_("%(count)s items imported.", count=added), "success")
    return jsonify({"ok": True, "added": added})

@bp.post("/trips/<int:trip_id>/regenerate", endpoint="regenerate_trip_items")
def regenerate_trip_items(trip_id):
    trip = Trip.query.get_or_404(trip_id)
    if bool(request.form.get("replace")):
        Item.query.filter_by(trip_id=trip.id).delete()
    _add_items_from_rules(trip)
    db.session.commit()
    flash(_("The list was regenerated from the current rules."), "success")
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
    return redirect(request.referrer or url_for("main.list_trips"))

# Debug endpoint map
@bp.get("/_site_map")
def _site_map():
    from flask import current_app
    routes = [{"endpoint": r.endpoint, "rule": r.rule} for r in current_app.url_map.iter_rules()]
    return jsonify(routes)
