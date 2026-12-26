from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..access import get_person, my_people
from ..extensions import db
from ..i18n import PERSON_KINDS
from ..models import Person, Traveller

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
    return render_template("people.html", people=my_people().all())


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
    db.session.delete(person)
    db.session.commit()
    flash(_("%(name)s was removed. Existing trips keep their lists.", name=name), "success")
    return redirect(url_for("people.people_page"))
