"""Changing one packing rule with a form instead of in the rules file."""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional

from flask_babel import gettext as _, lazy_gettext as _l

from ..domain.engine import SHARED
from ..domain.validation import RulesError
from ..i18n import ACTIVITIES, PERSON_KINDS, SEASONS, STAYS, TEMPERATURES, TRANSPORTS
from .rules_storage import category_names, load_rules, save_rules

# Condition -> title and choices
CHOICES = {
    "activity_in": (_l("Activities"), ACTIVITIES),
    "temp_in": (_l("Temperature"), TEMPERATURES),
    "stay_in": (_l("Where you stay"), STAYS),
    "transport_in": (_l("How you travel"), TRANSPORTS),
    "season_in": (_l("Season"), SEASONS),
}
FLAGS = {
    "abroad": _l("Abroad"),
    "other_plugs": _l("Country with other plugs"),
    "rainy": _l("Rainy"),
    "snowy": _l("Snowy"),
    "carry_on_only": _l("Only hand luggage"),
}
AMOUNTS = {
    "fixed": _l("Fixed number"),
    "daily": _l("One per day, plus"),
    "second": _l("One per two days, plus"),
    "third": _l("One per three days, plus"),
    "formula": _l("Own formula"),
}
_PER_DAYS = {"daily": "cycle", "second": "ceil(cycle / 2)", "third": "ceil(cycle / 3)"}


def _is_simple(name: str, value: Any) -> bool:
    if name in CHOICES:
        return set(value) <= set(CHOICES[name][1])
    return name in FLAGS and value is True or name == "days_ge" and isinstance(value, int)


def _read_conditions(cond: Dict[str, Any]) -> Dict[str, Any]:
    """What the form shows. 'advanced' holds conditions it cannot show; they are kept as text."""
    if cond.get("always"):
        return {"match": "any", "values": {}, "advanced": ""}
    match, blocks = "all", [{name: value} for name, value in cond.items()]
    if set(cond) == {"any"}:
        match, blocks = "any", cond["any"]
    values: Dict[str, Any] = {}
    for block in blocks:
        name, value = next(iter(block.items()))
        if len(block) != 1 or name in values or not _is_simple(name, value):
            return {"match": "any", "values": {}, "advanced": json.dumps(cond, ensure_ascii=False, indent=2)}
        values[name] = value
    return {"match": match, "values": values, "advanced": ""}


def _read_amount(calc: str) -> Dict[str, Any]:
    calc = str(calc).strip()
    if re.fullmatch(r"\d{1,3}", calc):
        return {"amount": "fixed", "number": int(calc), "formula": ""}
    for amount, per_days in _PER_DAYS.items():
        found = re.fullmatch(re.escape(per_days) + r"(?: \+ (\d{1,3}))?", calc)
        if found:
            return {"amount": amount, "number": int(found[1] or 0), "formula": ""}
    return {"amount": "formula", "number": 1, "formula": calc}


def values_of(rule: Dict[str, Any]) -> Dict[str, Any]:
    name = rule["name"] if isinstance(rule["name"], dict) else {"nl": rule["name"]}
    audience = rule.get("for", SHARED)
    return {
        "name_nl": name.get("nl") or name.get("en") or next(iter(name.values())), "name_en": name.get("en", ""),
        "category": rule["category"],
        "for": [] if audience == SHARED else audience,
        "last_minute": rule.get("last_minute") is True,
        **_read_conditions(rule.get("conditions", {})),
        **_read_amount((rule.get("quantity") or {}).get("calc", "1")),
    }


def new_values() -> Dict[str, Any]:
    return values_of({"name": {"nl": "", "en": ""}, "category": "Misc", "conditions": {"always": True}}) | {"name_nl": ""}


def read_form(form) -> Dict[str, Any]:
    """The same values, from a form that was sent."""
    values: Dict[str, Any] = {name: form.getlist(name) for name in CHOICES if form.getlist(name)}
    values.update({name: True for name in FLAGS if form.get(name)})
    days = form.get("days_ge", type=int)
    if days and days > 1:
        values["days_ge"] = days
    return {
        "name_nl": form.get("name_nl", "").strip(), "name_en": form.get("name_en", "").strip(),
        "category": form.get("category", ""), "for": [k for k in PERSON_KINDS if k in form.getlist("for")],
        "last_minute": bool(form.get("last_minute")),
        "match": "all" if form.get("match") == "all" else "any", "values": values,
        "advanced": form.get("advanced", "").strip(),
        "amount": form.get("amount") if form.get("amount") in AMOUNTS else "fixed",
        "number": min(999, max(0, form.get("number", 1, type=int))), "formula": form.get("formula", "").strip(),
    }


def _conditions(values: Dict[str, Any]) -> Any:
    if values["advanced"]:
        try:
            return json.loads(values["advanced"])
        except (ValueError, RecursionError):
            raise RulesError(_("The conditions are not valid JSON.")) from None
    chosen = values["values"]
    if not chosen:
        return {"always": True}
    if values["match"] == "any" and len(chosen) > 1:
        return {"any": [{name: value} for name, value in chosen.items()]}
    return chosen


def _calc(values: Dict[str, Any]) -> str:
    amount, number = values["amount"], values["number"]
    if amount == "formula":
        return values["formula"]
    if amount == "fixed":
        return str(max(1, number))
    return _PER_DAYS[amount] + (f" + {number}" if number else "")


def find_rule(key: str) -> Optional[Dict[str, Any]]:
    return next((r for r in load_rules()["items"] if r.get("key") == key), None)


def save_rule(key: Optional[str], values: Dict[str, Any]) -> None:
    """Change the rule, or add one. Raises RulesError when something is not right."""
    if not values["name_nl"]:
        raise RulesError(_("Fill in a name."))
    if values["category"] not in category_names():
        raise RulesError(_("Choose a category."))
    rules = copy.deepcopy(load_rules())
    old = next((r for r in rules["items"] if key and r.get("key") == key), None)
    rule = old if old is not None else {}
    rule["name"] = {"nl": values["name_nl"], "en": values["name_en"]} if values["name_en"] else values["name_nl"]
    rule["category"] = values["category"]
    rule["for"] = values["for"] or SHARED
    rule["conditions"] = _conditions(values)
    rule["quantity"] = {"calc": _calc(values)}
    rule.pop("last_minute", None)
    if values["last_minute"]:
        rule["last_minute"] = True
    if old is None:
        rules["items"].append(rule)
    save_rules(rules)


def delete_rule(key: str) -> None:
    rules = copy.deepcopy(load_rules())
    rules["items"] = [r for r in rules["items"] if r.get("key") != key]
    save_rules(rules)


def describe(rule: Dict[str, Any]) -> str:
    """When the rule applies and for whom, in a few words."""
    values = values_of(rule)
    people = ", ".join(str(PERSON_KINDS[k]) for k in values["for"]) or _("Shared")
    if values["advanced"]:
        return f"{people} · " + _("own conditions")
    parts: List[str] = []
    for name, value in values["values"].items():
        if name in CHOICES:
            parts.append(" / ".join(str(CHOICES[name][1][v]) for v in value))
        elif name in FLAGS:
            parts.append(str(FLAGS[name]))
        else:
            parts.append(_("from %(days)s days", days=value))
    joiner = " + " if values["match"] == "all" else " / "
    return f"{people} · " + (joiner.join(parts) if parts else _("always"))
