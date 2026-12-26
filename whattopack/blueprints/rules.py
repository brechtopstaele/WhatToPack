from __future__ import annotations

import json

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _

from ..domain.validation import RulesError
from ..services.rules_storage import has_own_rules, load_rules, reset_rules, save_rules
from ..services.settings import weather_is_on

bp = Blueprint("rules", __name__)


@bp.get("/rules", endpoint="rules_page")
def rules_page():
    return render_template("rules.html", rules=load_rules(), own_rules=has_own_rules(), weather_on=weather_is_on())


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
