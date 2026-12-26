from __future__ import annotations

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..access import get_item, get_trip
from ..domain.engine import MAX_QUANTITY
from ..extensions import db
from ..i18n import localized
from ..models import Item, Trip
from ..services.packing import edit_item, progress, structure, visible_items
from ..services.preferences import ALWAYS, NEVER, always, can_have, current, forget, never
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
        "last_minute": bool(request.form.get("last_minute")),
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
        item = Item(trip=trip, packed=False, from_rules=False, **values)
        db.session.add(item)
        if request.form.get("always") and can_have(item.traveller):
            always(item)
        db.session.commit()
    return _to_list(trip, values["traveller"])


@bp.get("/items/<int:item_id>")
def edit_page(item_id):
    item = get_item(item_id)
    return render_template(
        "item.html", item=item, trip=item.trip, name=item_label(item), categories=category_choices(item.trip),
        can_prefer=can_have(item.traveller), preference=current(item),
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


@bp.post("/items/<int:item_id>/preference")
def set_preference(item_id):
    item = get_item(item_id)
    if not can_have(item.traveller):
        abort(400)
    label, trip, traveller = item_label(item), item.trip, item.traveller
    kind = request.form.get("kind")
    if kind == ALWAYS:
        always(item)
        flash(_("%(item)s is now on the list for every trip.", item=label), "success")
    elif kind == NEVER:
        never(item)
        flash(_("%(item)s will not come back on the list, on any trip.", item=label), "success")
    else:
        forget(item)
        flash(_("%(item)s follows the rules again.", item=label), "success")
    db.session.commit()
    return _to_list(trip, traveller)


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
    item.removed = True  # kept, so it can be restored and the rules do not add it again
    db.session.commit()
    return jsonify({"ok": True, "item_id": item_id, "progress": progress(trip.id), "structure": structure(trip)})


@bp.post("/api/items/<int:item_id>/restore")
def api_restore_item(item_id):
    item = get_item(item_id, removed=True)
    item.removed = False
    db.session.commit()
    return jsonify({"ok": True, "progress": progress(item.trip_id), "structure": structure(item.trip)})


@bp.post("/api/items/<int:item_id>/never")
def api_never(item_id):
    """The button that appears after deleting an item."""
    item = get_item(item_id, removed=True)
    if not can_have(item.traveller):
        abort(400)
    never(item)
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/trips/<int:trip_id>/packed")
def api_set_packed(trip_id):
    """Tick or untick several items. Answers which ones changed, so that can be undone."""
    trip = get_trip(trip_id)
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    ids, packed = data.get("ids"), data.get("packed")
    if not isinstance(ids, list) or not all(type(i) is int for i in ids) or not isinstance(packed, bool):
        return jsonify({"ok": False}), 400
    changed = [i for i in visible_items(trip.id) if i.id in set(ids) and bool(i.packed) != packed]
    for item in changed:
        item.packed = packed
    db.session.commit()
    return jsonify({"ok": True, "changed": [i.id for i in changed], "progress": progress(trip.id)})
