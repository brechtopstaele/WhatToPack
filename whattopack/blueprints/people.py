from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..access import get_person, my_people
from ..extensions import db
from ..i18n import PERSON_KINDS, localized
from ..models import Person, Preference, Traveller, User
from ..services.preferences import add_always, preference_name, preferences_of
from ..services.rules_storage import category_names
from .trip_form import to_int

bp = Blueprint("people", __name__, url_prefix="/people")


def _fill_from_form(person: Person) -> bool:
    name = (request.form.get("name") or "").strip()[:60]
    kind = request.form.get("kind")
    if not name or kind not in PERSON_KINDS:
        flash(_("Fill in a name."), "error")
        return False
    person.name, person.kind = name, kind
    return True


@bp.get("")
def people_page():
    people = my_people().all()
    return render_template(
        "people.html", people=people, preference_name=preference_name,
        lists=[(p, preferences_of(g.user.household_id, p)) for p in [*people, None]],
        categories={key: localized(name) for key, name in category_names().items()},
    )


@bp.post("")
def add_person():
    person = Person(household_id=g.user.household_id)
    if _fill_from_form(person):
        db.session.add(person)
        db.session.commit()
    return redirect(url_for("people.people_page"))


@bp.post("/<int:person_id>")
def change_person(person_id):
    person = get_person(person_id)
    if _fill_from_form(person):
        db.session.commit()
        flash(_("Saved. Existing trips keep their lists."), "success")
    return redirect(url_for("people.people_page"))


@bp.post("/<int:person_id>/delete")
def delete_person(person_id):
    person = get_person(person_id)
    name = person.name
    Traveller.query.filter_by(person_id=person.id).update({Traveller.person_id: None})
    User.query.filter_by(person_id=person.id).update({User.person_id: None})
    Preference.query.filter_by(person_id=person.id).delete()
    db.session.delete(person)
    db.session.commit()
    flash(_("%(name)s was removed. Existing trips keep their lists.", name=name), "success")
    return redirect(url_for("people.people_page"))


@bp.post("/preferences")
def add_preference():
    """Something to take on every trip."""
    person_id = request.form.get("person_id", type=int)
    person = get_person(person_id) if person_id else None
    name = (request.form.get("name") or "").strip()[:180]
    category = request.form.get("category")
    if not name:
        flash(_("Fill in a name."), "error")
    else:
        add_always(
            g.user.household_id, person.id if person else None, name,
            category if category in category_names() else "Misc", to_int(request.form.get("quantity"), 1, 1, 999),
        )
        db.session.commit()
        flash(_("%(item)s is now on the list for every trip.", item=name), "success")
    return redirect(url_for("people.people_page", _anchor="preferences"))


@bp.post("/preferences/<int:preference_id>/delete")
def delete_preference(preference_id):
    preference = Preference.query.filter_by(id=preference_id, household_id=g.user.household_id).first_or_404()
    db.session.delete(preference)
    db.session.commit()
    flash(_("Removed. New lists follow the rules again."), "success")
    return redirect(url_for("people.people_page", _anchor="preferences"))
