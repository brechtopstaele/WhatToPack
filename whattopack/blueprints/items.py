from __future__ import annotations

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..access import get_item, get_trip
from ..domain.engine import MAX_QUANTITY
from ..extensions import db
from ..i18n import localized
from ..models import Item, Trip
from ..services.packing import edit_item, progress, remove_item, structure, visible_items
from ..services.rules_storage import category_names, item_names, load_rules
from .trip_form import to_int

bp = Blueprint("items", __name__)

DEFAULT_CATEGORY = "Misc"


def item_label(item: Item) -> str:
    """The item's name in the reader's language."""
    return localized(item_names().get(item.rule_key, item.name))


def category_choices(trip: Trip) -> dict:
    """Category -> shown name: those of the rules, those already on the trip, and 'Misc'."""
    names = category_names()
    used = {r["category"] for r in load_rules()["items"]} | {i.category for i in trip.items if i.category}
    used.add(DEFAULT_CATEGORY)
    ordered = [c for c in names if c in used] + sorted(used - set(names))
    return {c: localized(names.get(c, c)) for c in ordered}


def _read_form(trip: Trip) -> dict:
    category = request.form.get("category")
    traveller_id = request.form.get("traveller_id", type=int)
    return {
        "name": (request.form.get("name") or "").strip()[:180],
        "category": category if category in category_choices(trip) else DEFAULT_CATEGORY,
        "quantity": to_int(request.form.get("quantity"), 1, 1, MAX_QUANTITY),
        # Someone who is not on this trip: the shared list.
        "traveller": next((t for t in trip.travellers if t.id == traveller_id), None),
    }


def _to_list(trip: Trip, traveller):
    position = trip.travellers.index(traveller) + 2 if traveller else 1
    return redirect(url_for("main.trip_detail", trip_id=trip.id, _anchor=f"list-{position}"))


@bp.post("/trips/<int:trip_id>/items")
def add_item(trip_id):
    trip = get_trip(trip_id)
    values = _read_form(trip)
    if not values["name"]:
        flash(_("Fill in a name."), "error")
    else:
        db.session.add(Item(trip_id=trip.id, packed=False, from_rules=False, **values))
        db.session.commit()
    return _to_list(trip, values["traveller"])


@bp.get("/items/<int:item_id>")
def edit_page(item_id):
    item = get_item(item_id)
    return render_template(
        "item.html", item=item, trip=item.trip, name=item_label(item), categories=category_choices(item.trip),
    )


@bp.post("/items/<int:item_id>")
def save_item(item_id):
    item = get_item(item_id)
    values = _read_form(item.trip)
    if not values["name"]:
        flash(_("Fill in a name."), "error")
        return redirect(url_for("items.edit_page", item_id=item.id))
    edit_item(item, shown_name=item_label(item), **values)
    db.session.commit()
    return _to_list(item.trip, values["traveller"])


# JSON endpoints for the buttons on the trip page

@bp.post("/api/items/<int:item_id>/toggle")
def api_toggle_item(item_id):
    item = get_item(item_id)
    # The page says which state it wants, so two people ticking the same item do not undo each other.
    data = request.get_json(silent=True)
    wanted = data.get("packed") if isinstance(data, dict) else None
    item.packed = wanted if isinstance(wanted, bool) else not item.packed
    db.session.commit()
    return jsonify({"ok": True, "item_id": item.id, "packed": item.packed, "progress": progress(item.trip_id)})


@bp.post("/api/items/<int:item_id>/qty")
def api_set_qty(item_id):
    item = get_item(item_id)
    data = request.get_json(silent=True)
    delta = to_int(data.get("delta") if isinstance(data, dict) else None, 0, -MAX_QUANTITY, MAX_QUANTITY)
    quantity = min(MAX_QUANTITY, max(1, item.quantity + delta))
    if quantity != item.quantity:
        item.quantity, item.edited = quantity, True
        db.session.commit()
    return jsonify({"ok": True, "item_id": item.id, "quantity": item.quantity})


@bp.post("/api/items/<int:item_id>/delete")
def api_delete_item(item_id):
    item = get_item(item_id)
    trip = item.trip
    remove_item(item)
    db.session.commit()
    return jsonify({
        "ok": True, "item_id": item_id, "deleted": True, "progress": progress(trip.id), "structure": structure(trip),
    })


@bp.post("/trips/<int:trip_id>/category/mark_all")
def mark_category_packed(trip_id):
    trip = get_trip(trip_id)
    traveller_id = request.form.get("traveller_id", type=int)
    items = visible_items(trip.id).filter_by(traveller_id=traveller_id)
    items.filter_by(category=request.form.get("category")).update({Item.packed: True})
    db.session.commit()
    return _to_list(trip, next((t for t in trip.travellers if t.id == traveller_id), None))
