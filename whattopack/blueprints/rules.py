from __future__ import annotations

import json

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..domain.validation import RulesError
from ..i18n import localized
from ..services.rule_form import (
    AMOUNTS, CHOICES, FLAGS, delete_rule, describe, find_rule, new_values, read_form, save_rule, values_of,
)
from ..services.rules_storage import category_names, has_own_rules, load_rules, reset_rules, save_rules
from ..services.settings import weather_is_on

bp = Blueprint("rules", __name__)


@bp.get("/rules", endpoint="rules_page")
def rules_page():
    rules, names = load_rules(), category_names()
    groups = {}
    for rule in rules["items"]:
        groups.setdefault(localized(names.get(rule["category"], rule["category"])), []).append(
            {"key": rule["key"], "name": localized(rule["name"]), "when": describe(rule)}
        )
    return render_template(
        "rules.html", rules=rules, groups=groups.items(), own_rules=has_own_rules(), weather_on=weather_is_on(),
    )


def _rule_page(values, key=None):
    return render_template(
        "rule.html", values=values, rule_key=key, choices=CHOICES, flags=FLAGS, amounts=AMOUNTS,
        categories={name: localized(label) for name, label in category_names().items()},
    )


def _save(key=None):
    values = read_form(request.form)
    try:
        save_rule(key, values)
    except RulesError as exc:
        flash(str(exc), "error")
        return _rule_page(values, key), 400
    flash(_("Rule saved."), "success")
    return redirect(url_for("rules.rules_page"))


@bp.get("/rules/new")
def new_rule():
    return _rule_page(new_values())


@bp.post("/rules/new")
def add_rule():
    return _save()


@bp.get("/rules/edit/<path:key>")
def edit_rule(key):
    return _rule_page(values_of(find_rule(key) or abort(404)), key)


@bp.post("/rules/edit/<path:key>")
def change_rule(key):
    if not find_rule(key):
        abort(404)
    return _save(key)


@bp.post("/rules/delete/<path:key>")
def delete(key):
    try:
        delete_rule(key)
    except RulesError as exc:
        flash(str(exc), "error")
    else:
        flash(_("Rule deleted."), "success")
    return redirect(url_for("rules.rules_page"))


@bp.post("/rules/import")
def import_rules():
    file = request.files.get("file")
    if not file or not file.filename:
        flash(_("Choose a file first."), "error")
        return redirect(url_for("rules.rules_page"))
    try:
        save_rules(json.load(file))
    except RulesError as exc:
        flash(_("Rules not changed. %(problem)s", problem=exc), "error")
    except (ValueError, RecursionError):
        flash(_("Rules not changed. This is not a valid JSON file."), "error")
    else:
        flash(_("Rules updated."), "success")
    return redirect(url_for("rules.rules_page"))


@bp.post("/rules/reset")
def reset():
    reset_rules()
    flash(_("The default rules are active again."), "success")
    return redirect(url_for("rules.rules_page"))


@bp.get("/rules/export")
def export_rules():
    return Response(
        json.dumps(load_rules(), indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=rules.json"},
    )
