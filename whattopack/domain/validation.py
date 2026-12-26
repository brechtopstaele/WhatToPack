"""Checks a rules file completely before it is accepted."""
from __future__ import annotations

from typing import Any

from flask_babel import gettext as _

from ..i18n import PERSON_KINDS, SEASONS, STAYS, TEMPERATURES, TRANSPORTS
from .engine import SHARED, SafeExprEvaluator

MAX_RULES = 2000
MAX_DEPTH = 10
MAX_FORMULA = 200


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_text_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _is_bool(v: Any) -> bool:
    return isinstance(v, bool)


def _some_of(allowed):
    return lambda v: _is_text_list(v) and bool(v) and set(v) <= set(allowed)


CONDITIONS = {
    **{name: _is_bool for name in ("always", "carry_on_only", "abroad", "other_plugs", "rainy", "snowy")},
    "season_in": _some_of(SEASONS),
    "temp_in": _some_of(TEMPERATURES),
    "stay_in": _some_of(STAYS),
    "transport_in": _some_of(TRANSPORTS),
    "activity_in": _is_text_list,
    **{
        name: _is_number
        for name in (
            "days_ge", "days_le", "cycle_ge", "cycle_le",
            "avg_temp_c_lt", "avg_temp_c_ge", "precip_mm_gt", "snowfall_mm_gt",
        )
    },
}

# A formula must work for each of these trips.
SAMPLE_TRIPS = [
    {"days": days, "cycle": cycle, "avg_temp_c": temp, "precip_mm": 12.5, "snowfall_mm": 3.0, "temp_profile": profile}
    for days, cycle in ((1, 1), (3, 3), (14, 7))
    for temp, profile in ((-5.0, "cold"), (10.0, "mild"), (20.0, "warm"), (30.0, "hot"))
]


class RulesError(ValueError):
    """The rules file cannot be used; the message is meant for the user."""


def _is_name(value: Any) -> bool:
    if isinstance(value, dict):
        return bool(value) and all(
            isinstance(k, str) and isinstance(v, str) and v.strip() and len(v) <= 180 for k, v in value.items()
        )
    return isinstance(value, str) and 0 < len(value.strip()) and len(value) <= 180


def _check_conditions(cond: Any, label: str, depth: int = 0) -> None:
    if not isinstance(cond, dict) or not cond or depth > MAX_DEPTH:
        raise RulesError(_("%(rule)s: the conditions are missing or not valid.", rule=label))
    for name, value in cond.items():
        if name in ("all", "any"):
            if not isinstance(value, list) or not value:
                raise RulesError(_("%(rule)s: '%(name)s' needs a list of conditions.", rule=label, name=name))
            for block in value:
                _check_conditions(block, label, depth + 1)
        elif name == "not":
            _check_conditions(value, label, depth + 1)
        elif name not in CONDITIONS:
            raise RulesError(_("%(rule)s: unknown condition '%(name)s'.", rule=label, name=name))
        elif not CONDITIONS[name](value):
            raise RulesError(_("%(rule)s: the value of '%(name)s' is not valid.", rule=label, name=name))


def _check_quantity(quantity: Any, label: str) -> None:
    calc = quantity.get("calc", "1") if isinstance(quantity, dict) else None
    if not isinstance(calc, (str, int, float)) or len(str(calc)) > MAX_FORMULA:
        raise RulesError(_("%(rule)s: the quantity is not valid.", rule=label))
    evaluator = SafeExprEvaluator()
    try:
        for trip in SAMPLE_TRIPS:
            evaluator.eval(calc, trip)
    except (ValueError, TypeError, ArithmeticError, SyntaxError, RecursionError, MemoryError):
        raise RulesError(_("%(rule)s: the quantity '%(calc)s' cannot be calculated.", rule=label, calc=calc)) from None


def validate_rules(data: Any) -> None:
    """Raise RulesError naming the first faulty rule."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise RulesError(_("The file has no 'items' list with rules."))
    items = data["items"]
    if not items:
        raise RulesError(_("The file contains no rules."))
    if len(items) > MAX_RULES:
        raise RulesError(_("The file contains too many rules."))

    keys = set()
    for number, rule in enumerate(items, start=1):
        label = _("Rule %(number)s", number=number)
        if not isinstance(rule, dict) or not _is_name(rule.get("name")):
            raise RulesError(_("%(rule)s: the name is missing or not valid.", rule=label))
        name = rule["name"]
        label = f"{label} ({name if isinstance(name, str) else next(iter(name.values()))})"
        category = rule.get("category")
        if not isinstance(category, str) or not category.strip() or len(category) > 80:
            raise RulesError(_("%(rule)s: the category is missing or not valid.", rule=label))
        key = rule.get("key")
        if key is not None:
            if not isinstance(key, str) or not key or len(key) > 80 or key in keys:
                raise RulesError(_("%(rule)s: the key is not valid or used twice.", rule=label))
            keys.add(key)
        audience = rule.get("for", SHARED)
        if audience != SHARED and not _some_of(PERSON_KINDS)(audience):
            raise RulesError(_("%(rule)s: 'for' must be \"shared\" or a list of adult, teen, child and baby.", rule=label))
        if not isinstance(rule.get("last_minute", False), bool):
            raise RulesError(_("%(rule)s: the value of '%(name)s' is not valid.", rule=label, name="last_minute"))
        _check_conditions(rule.get("conditions"), label)
        _check_quantity(rule.get("quantity", {}), label)

    categories = data.get("categories", {})
    if not isinstance(categories, dict) or not all(_is_name(v) for v in categories.values()):
        raise RulesError(_("The category names are not valid."))
    post = data.get("post_processing", {})
    if not isinstance(post, dict) or not isinstance(post.get("floor_min", 1), int):
        raise RulesError(_("The 'post_processing' settings are not valid."))
